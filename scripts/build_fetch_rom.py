"""Build the flash image that tests the VIC's memory fetches in Jacquard cosim.

``scripts/check_fetch_frames.py`` builds and runs it. Its program fills the VIC's memory
with a pattern in which every byte depends on its address, then shows one graphics
mode per frame, in turn: see ``MODES``. The checker works out the same pictures from ``pattern``
and compares every pixel.

While a frame is drawn, the CPU runs from PSRAM and keeps rewriting a byte there,
so the VIC competes for the bus with reads, and with writes as BA falls.
"""

from __future__ import annotations

from pathlib import Path
from typing import NamedTuple

from build_bringup_rom import KERNAL_BASE, Asm, write_image

RAM_LOOP_ADDR = 0x4000      # in PSRAM, outside everything the VIC reads
BUSY_ADDR = 0x5000          # PSRAM byte that the CPU keeps rewriting
SETUP_BORDER = 15           # border until the first mode is shown


class Mode(NamedTuple):
    """One graphics mode. Its index in MODES is its border colour."""

    name: str
    d011: int
    d018: int
    sprites: int = 0        # $D015


MODES = [
    Mode("text, character ROM", 0x1B, 0x14),
    Mode("text, characters in RAM", 0x1B, 0x12),
    Mode("bitmap", 0x3B, 0x18),
    Mode("extended-colour text", 0x5B, 0x14),
    Mode("text and eight sprites", 0x1B, 0x14, 0xFF),
]
BACKGROUNDS = [6, 2, 5, 11]                             # $D021-$D024
SPRITES = [(24 + 28 * i, 100 + i, i + 1) for i in range(8)]     # x, y, colour

# Screen $0400, characters $0800, bitmap $2000, colour RAM. The sprite pointers at
# the end of the screen come out as $FF to $F8, so sprite data is in the bitmap.
PAGES = [*range(0x04, 0x10), *range(0x20, 0x40), *range(0xD8, 0xDC)]


def pattern(addr: int) -> int:
    """The byte that the program writes at ``addr``."""
    return (addr ^ addr >> 8) & 0xFF


def ram_loop() -> bytes:
    """The loop that shows each mode for a frame, and its tables of register values."""
    a = Asm(RAM_LOOP_ADDR)

    def keep_busy_while(branch: str, label: str) -> None:
        a.label(label)
        a.op("INC", "abs", BUSY_ADDR)
        a.op("BIT", "abs", 0xD011)      # N = raster bit 8, set from line 256
        a.op(branch, "rel", label)

    registers = {"d011": 0xD011, "d018": 0xD018, "sprites": 0xD015}
    a.op("LDX", "imm", 0)               # X = mode
    a.label("frame")
    keep_busy_while("BPL", "display")
    for field, register in registers.items():
        a.op("LDA", "absx", field)
        a.op("STA", "abs", register)
    a.op("STX", "abs", 0xD020)
    a.op("INX")
    a.op("CPX", "imm", len(MODES))
    a.op("BNE", "rel", "lower_border")
    a.op("LDX", "imm", 0)
    keep_busy_while("BMI", "lower_border")
    a.op("JMP", "abs", "frame")
    for field in registers:
        a.label(field)
        a.data(bytes(getattr(mode, field) for mode in MODES))
    return a.assemble()[0]


def kernal_program(loop: bytes) -> tuple[bytes, dict[str, int]]:
    a = Asm(KERNAL_BASE)
    a.label("reset")
    a.op("SEI")
    a.op("CLD")
    registers = {0xD011: 0, 0xD015: 0, 0xD016: 0x08, 0xD020: SETUP_BORDER, 0xD010: 0,
                 0xD017: 0, 0xD01B: 0, 0xD01C: 0, 0xD01D: 0}
    registers |= {0xD021 + i: colour for i, colour in enumerate(BACKGROUNDS)}
    for i, (x, y, colour) in enumerate(SPRITES):
        registers |= {0xD000 + 2 * i: x, 0xD001 + 2 * i: y, 0xD027 + i: colour}
    for register, value in registers.items():
        a.op("LDA", "imm", value)
        a.op("STA", "abs", register)
    a.op("LDY", "imm", 0)
    a.label("fill")                     # unrolled, because it takes 6 frames as it is
    for page in PAGES:
        a.op("TYA")
        a.op("EOR", "imm", page)
        a.op("STA", "absy", page << 8)
    a.op("INY")
    a.op("BEQ", "rel", "filled")
    a.op("JMP", "abs", "fill")
    a.label("filled")
    a.copy_and_jump(loop, RAM_LOOP_ADDR)
    return a.assemble()


def build(out: Path) -> None:
    write_image(out, *kernal_program(ram_loop()))
