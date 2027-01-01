#!/usr/bin/env python3
"""Build the fast-boot "bring-up" flash image for Jacquard cosim video checks.

Produces ``cocotb/fixtures/c64_bringup_rom.bin``: the ADR 0005 flash layout
(KERNAL@0x0000, BASIC@0x2000, CHARGEN@0x4000) with the KERNAL region replaced
by a tiny 6502 program. BASIC and CHARGEN are copied unchanged from the
checked-in ``c64_flash_rom.bin``. A real cold boot needs ~1.5M CPU cycles
(~3 h of cosim); this program puts a known colour on the VIC output within
a few dozen CPU cycles and a fully deterministic test frame within ~20k.

The program is written for what this core's VIC can actually fetch today.
VIC phi1 fetches never trigger an external memory read: c-accesses ($0400
screen RAM) read the PSRAM controller's held read-data register, and
g-accesses into the $1000-$1FFF character-ROM window read the flash
controller's held ``romdata_q`` (docs/plans/vic-memory-fetches.md).
Only colour RAM (on-die flops) is fetched correctly. So instead of painting
screen RAM, the program pins ``romdata_q`` to a known byte (G_BYTE) and then
never reads ROM again. Every g-access then returns G_BYTE, which makes the
display window deterministic: each character cell shows the colour-RAM
colour on the pixels where G_BYTE has a 1 bit and $D021 where it has a 0.

Program (after reset at $E000):
  1. $D020 = 1 (white), $D021 = BG_COLOUR: first colour on the tap.
  2. $D011=$1B, $D016=$08, $D018=$14: text mode, DEN, 25 rows, 40 columns,
     YSCROLL=3, screen $0400, characters at $1000 (the ROM window).
  3. Colour RAM: column c of every row gets colour c & 15.
  4. Copy the raster loop to $0100 (on-die stack SRAM) and jump there.
  5. The RAM loop first does LDA G_BYTE_ADDR (a ROM data read, the last ROM
     access ever made), then forever: for raster lines 0..255 write
     ($D012 >> 4) to $D020, giving 16 horizontal bands of colours 0..15 in
     the border; for lines 256..311 write a frame counter instead, which
     increments once per frame so frames are distinguishable.

Run:  python3 scripts/build_bringup_rom.py
"""

from __future__ import annotations

import json
from pathlib import Path

from build_flash_image import IMAGE_SIZE, REGIONS  # ADR 0005 flash offset map

ROOT = Path(__file__).resolve().parent.parent
BASE_IMAGE = ROOT / "cocotb" / "fixtures" / "c64_flash_rom.bin"
OUT = ROOT / "cocotb" / "fixtures" / "c64_bringup_rom.bin"
EXPECT_OUT = ROOT / "cocotb" / "fixtures" / "c64_bringup_expected.json"

KERNAL_BASE = 0xE000        # CPU address of the KERNAL region's first byte
_, KERNAL_SIZE, KERNAL_OFF = next(r for r in REGIONS if r[0] == "rom_kernal.sv")
RAM_LOOP_ADDR = 0x0100      # on-die stack SRAM ($0000-$01FF, ADR 0004 §9)
FIRST_BORDER = 0x01         # white: first colour the CPU writes
BG_COLOUR = 0x02            # red: $D021, shown where G_BYTE bits are 0
G_BYTE = 0xF0               # held g-access byte: 4 px colour RAM, 4 px $D021
G_BYTE_ADDR = 0xE0F0        # ROM address holding G_BYTE (in the KERNAL region)
ZP_PTR = 0x02               # colour RAM row pointer (on-die ZP SRAM)
BAND_SHIFT = 4              # border band = raster >> BAND_SHIFT (16-line bands)
COLOUR_RAM_MOD = 16         # colour RAM column c holds c % COLOUR_RAM_MOD
FRAME_COUNTER_FROM = 256    # raster bit 8 set: border shows the frame counter


# ---------------------------------------------------------------------------
# Minimal two-pass 6502 assembler (only the opcodes that our test ROMs need).
# ---------------------------------------------------------------------------
OPCODES = {
    ("SEI", "imp"): 0x78, ("CLD", "imp"): 0xD8, ("CLC", "imp"): 0x18,
    ("TXS", "imp"): 0x9A, ("TYA", "imp"): 0x98, ("INX", "imp"): 0xE8,
    ("INY", "imp"): 0xC8, ("DEX", "imp"): 0xCA, ("DEY", "imp"): 0x88, ("LSR", "acc"): 0x4A,
    ("RTI", "imp"): 0x40,
    ("LDA", "imm"): 0xA9, ("LDX", "imm"): 0xA2, ("LDY", "imm"): 0xA0,
    ("AND", "imm"): 0x29, ("ADC", "imm"): 0x69, ("CPY", "imm"): 0xC0,
    ("CPX", "imm"): 0xE0, ("EOR", "imm"): 0x49,
    ("LDA", "zp"): 0xA5, ("STA", "zp"): 0x85, ("INC", "zp"): 0xE6,
    ("LDA", "abs"): 0xAD, ("STA", "abs"): 0x8D, ("STX", "abs"): 0x8E,
    ("BIT", "abs"): 0x2C, ("JMP", "abs"): 0x4C,
    ("INC", "abs"): 0xEE,
    ("LDA", "absx"): 0xBD, ("STA", "absx"): 0x9D, ("STA", "absy"): 0x99,
    ("STA", "indy"): 0x91,
    ("BPL", "rel"): 0x10, ("BMI", "rel"): 0x30, ("BNE", "rel"): 0xD0,
    ("BEQ", "rel"): 0xF0, ("BCC", "rel"): 0x90,
}
OPERAND_BYTES = {"imp": 0, "acc": 0, "imm": 1, "zp": 1, "indy": 1, "rel": 1,
                 "abs": 2, "absx": 2, "absy": 2}


class Asm:
    """Collects (mnemonic, mode, operand) tuples and labels, then assembles."""

    def __init__(self, origin: int) -> None:
        self.origin = origin
        self.items: list[tuple] = []

    def label(self, name: str) -> None:
        self.items.append(("label", name))

    def op(self, mnem: str, mode: str = "imp", arg: int | str | None = None) -> None:
        assert (mnem, mode) in OPCODES, f"unsupported {mnem} {mode}"
        self.items.append(("op", mnem, mode, arg))

    def data(self, data: bytes) -> None:
        self.items.append(("data", data))

    def copy_and_jump(self, block: bytes, dest: int) -> None:
        """Copy ``block`` to ``dest`` and run it there. Ends the program, because the
        block's bytes follow. Also defines ``nmi_irq``, which does nothing."""
        assert len(block) <= 0x80, "the copy loop counts down through positive values"
        self.op("LDX", "imm", len(block) - 1)
        self.label("copy")
        self.op("LDA", "absx", "block")
        self.op("STA", "absx", dest)
        self.op("DEX")
        self.op("BPL", "rel", "copy")
        self.op("JMP", "abs", dest)
        self.label("nmi_irq")
        self.op("RTI")
        self.label("block")
        self.data(block)

    def assemble(self) -> tuple[bytes, dict[str, int]]:
        labels: dict[str, int] = {}
        pc = self.origin
        for it in self.items:
            if it[0] == "label":
                assert it[1] not in labels, f"duplicate label {it[1]}"
                labels[it[1]] = pc
            elif it[0] == "data":
                pc += len(it[1])
            else:
                pc += 1 + OPERAND_BYTES[it[2]]
        out = bytearray()
        pc = self.origin
        for it in self.items:
            if it[0] == "label":
                continue
            if it[0] == "data":
                out += it[1]
                pc += len(it[1])
                continue
            _, mnem, mode, arg = it
            val = labels[arg] if isinstance(arg, str) else arg
            out.append(OPCODES[(mnem, mode)])
            pc += 1 + OPERAND_BYTES[mode]
            if mode == "rel":
                off = val - pc
                assert -128 <= off <= 127, f"branch to {arg} out of range"
                out.append(off & 0xFF)
            elif OPERAND_BYTES[mode] == 1:
                assert 0 <= val <= 0xFF, f"{mnem} operand {val:#x} not a byte"
                out.append(val)
            elif OPERAND_BYTES[mode] == 2:
                assert 0 <= val <= 0xFFFF
                out += bytes((val & 0xFF, val >> 8))
        return bytes(out), labels


def ram_loop() -> bytes:
    """Raster-bar loop, run from on-die stack SRAM so it never reads ROM."""
    a = Asm(RAM_LOOP_ADDR)
    a.op("LDA", "abs", G_BYTE_ADDR)   # last ROM access: pins romdata_q = G_BYTE
    a.op("LDX", "imm", 0)             # X = frame counter
    a.op("LDY", "imm", 0)             # Y = 1 once raster has passed line 255
    a.label("loop")
    a.op("BIT", "abs", 0xD011)        # N = raster bit 8
    a.op("BMI", "rel", "low")
    a.op("CPY", "imm", 0)
    a.op("BEQ", "rel", "top")
    a.op("INX")                       # first line < 256 after a wrap: new frame
    a.op("LDY", "imm", 0)
    a.label("top")
    a.op("LDA", "abs", 0xD012)        # raster line 0..255
    for _ in range(BAND_SHIFT):
        a.op("LSR", "acc")
    a.op("STA", "abs", 0xD020)        # border = raster >> 4
    a.op("JMP", "abs", "loop")
    a.label("low")
    a.op("STX", "abs", 0xD020)        # lines 256..311: border = frame counter
    a.op("LDY", "imm", 1)
    a.op("JMP", "abs", "loop")
    return a.assemble()[0]


def kernal_program(loop_bytes: bytes) -> tuple[bytes, dict[str, int]]:
    a = Asm(KERNAL_BASE)
    a.label("reset")
    a.op("SEI")
    a.op("CLD")
    a.op("LDA", "imm", FIRST_BORDER)
    a.op("STA", "abs", 0xD020)
    a.op("LDA", "imm", BG_COLOUR)
    a.op("STA", "abs", 0xD021)
    a.op("LDX", "imm", 0xFF)
    a.op("TXS")
    a.op("LDA", "imm", 0x1B)          # DEN=1, RSEL=1 (25 rows), YSCROLL=3
    a.op("STA", "abs", 0xD011)
    a.op("LDA", "imm", 0x08)          # CSEL=1 (40 cols), XSCROLL=0, MCM=0
    a.op("STA", "abs", 0xD016)
    a.op("LDA", "imm", 0x14)          # VM=$0400, CB=$1000 (CHARGEN window)
    a.op("STA", "abs", 0xD018)
    # Colour RAM: 25 rows x 40 columns, column c gets colour c & 15.
    a.op("LDA", "imm", 0x00)
    a.op("STA", "zp", ZP_PTR)
    a.op("LDA", "imm", 0xD8)
    a.op("STA", "zp", ZP_PTR + 1)
    a.op("LDX", "imm", 25)
    a.label("row")
    a.op("LDY", "imm", 39)
    a.label("col")
    a.op("TYA")
    assert COLOUR_RAM_MOD & (COLOUR_RAM_MOD - 1) == 0
    a.op("AND", "imm", COLOUR_RAM_MOD - 1)
    a.op("STA", "indy", ZP_PTR)
    a.op("DEY")
    a.op("BPL", "rel", "col")
    a.op("CLC")
    a.op("LDA", "zp", ZP_PTR)
    a.op("ADC", "imm", 40)
    a.op("STA", "zp", ZP_PTR)
    a.op("BCC", "rel", "nocarry")
    a.op("INC", "zp", ZP_PTR + 1)
    a.label("nocarry")
    a.op("DEX")
    a.op("BNE", "rel", "row")
    # Copy the raster loop into on-die SRAM and run it from there.
    a.copy_and_jump(loop_bytes, RAM_LOOP_ADDR)
    return a.assemble()


def expected_frame() -> dict:
    """Steady-state frame description read by scripts/check_bringup_frames.py.

    VIC timing values (display lines, raster count, sync positions) come from
    the 6569 model in rtl/video_vicII_656x.vhd: border compare rasterY 51/251
    for RSEL=1, vBlanking on rasterY 300, hBlanking rasterX 396..495.
    """
    return {
        "_comment": "Expected steady-state VIC output for c64_bringup_rom.bin. "
        "Raster line r: border colour (r // band_lines) & 15 for "
        "r < frame_counter_from_line, else a frame counter that increments once "
        "per frame. The first line of each band may carry the previous band's "
        "colour for up to ~30 CPU cycles (loop latency). Display window: "
        "display_lines, 8 px per column; column c shows colour "
        "c % colour_ram_mod where g_byte has a 1 bit (MSB = leftmost pixel) and "
        "bg_colour where it has a 0. hsync and vsync are active high. "
        "first_border is the colour written by the first instructions after reset.",
        "first_border": FIRST_BORDER,
        "bg_colour": BG_COLOUR,
        "g_byte": G_BYTE,
        "band_lines": 1 << BAND_SHIFT,
        "frame_counter_from_line": FRAME_COUNTER_FROM,
        "colour_ram_mod": COLOUR_RAM_MOD,
        "display_lines": [51, 250],
        "display_columns": 40,
        "raster_lines": 312,
    }


def write_image(out: Path, prog: bytes, labels: dict[str, int],
                patches: dict[int, int] | None = None) -> None:
    """Write a flash image that boots ``prog`` in place of the KERNAL.

    ``patches`` sets single bytes of the KERNAL region, by CPU address. BASIC and
    CHARGEN are copied from the checked-in image, unchanged.
    """
    assert KERNAL_OFF == 0, "KERNAL must sit at flash offset 0 (ADR 0005)"
    base = BASE_IMAGE.read_bytes()
    assert len(base) == IMAGE_SIZE, f"{BASE_IMAGE} is {len(base)} B, want {IMAGE_SIZE}"
    kernal = bytearray(KERNAL_SIZE)       # unused KERNAL bytes read as $00 (BRK)
    kernal[: len(prog)] = prog
    patches = dict(patches or {})
    for vector, label in ((0xFFFA, "nmi_irq"), (0xFFFC, "reset"), (0xFFFE, "nmi_irq")):
        patches[vector], patches[vector + 1] = labels[label] & 0xFF, labels[label] >> 8
    for addr, value in patches.items():
        assert addr - KERNAL_BASE >= len(prog), f"program would overlap ${addr:04X}"
        kernal[addr - KERNAL_BASE] = value
    out.write_bytes(bytes(kernal) + base[KERNAL_SIZE:])


def main() -> None:
    loop_bytes = ram_loop()
    prog, labels = kernal_program(loop_bytes)
    write_image(OUT, prog, labels, {G_BYTE_ADDR: G_BYTE})
    EXPECT_OUT.write_text(json.dumps(expected_frame(), indent=2) + "\n")
    print(f"wrote {OUT} ({IMAGE_SIZE} bytes): program {len(prog)} B at "
          f"${KERNAL_BASE:04X}, RAM loop {len(loop_bytes)} B at ${RAM_LOOP_ADDR:04X}")
    print(f"wrote {EXPECT_OUT}")


if __name__ == "__main__":
    main()
