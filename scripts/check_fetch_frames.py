#!/usr/bin/env python3
"""Run the VIC fetch ROM in Jacquard cosim and check every graphics mode it shows.

Works out what each mode of ``scripts/build_fetch_rom.py`` should look like, and
compares the 320x200 window of every frame with it, pixel by pixel. Each mode has to
be shown at least once, and every frame has to match. Stdlib only.

Normally run through ``make jacquard-test-fetches``:

    python3 scripts/check_fetch_frames.py --out-dir build/jacquard/fetches -- \\
        jacquard cosim NETLIST --backend cpu --max-clock-edges 29000000 ...

``--out-dir`` receives the flash image, config.json, cosim.log and a PNG of each mode's last frame.
"""

from __future__ import annotations

import sys
from pathlib import Path

from build_fetch_rom import BACKGROUNDS, MODES, SETUP_BORDER, SPRITES, Mode, build, pattern
from cosim_video import COLUMNS, ROWS, WINDOW, arg_parser, capture, char_rom, pixels, write_png

WIDTH, HEIGHT = COLUMNS * 8, ROWS * 8
SCREEN, COLOUR_RAM = 0x0400, 0xD800
SPRITE_ORIGIN = (24, 50)        # sprite coordinates of the window's top left pixel


def expected(mode: Mode, chars: bytes) -> list[bytes]:
    """The window of ``mode``, as lines of colour indexes."""
    extended, bitmap = mode.d011 & 0x40, mode.d011 & 0x20
    base = (mode.d018 >> 1 & 7) << 11

    def fetch(addr: int) -> int:
        return chars[addr - 0x1000] if 0x1000 <= addr < 0x2000 else pattern(addr)

    lines = []
    for y in range(HEIGHT):
        line = bytearray()
        for col in range(COLUMNS):
            cell = y // 8 * COLUMNS + col
            code = pattern(SCREEN + cell)
            if bitmap:
                byte = fetch((base & 0x2000) + cell * 8 + y % 8)
                ink, paper = code >> 4, code & 15
            else:
                glyph = code & 0x3F if extended else code
                byte = fetch(base + glyph * 8 + y % 8)
                ink = pattern(COLOUR_RAM + cell) & 15
                paper = BACKGROUNDS[code >> 6 if extended else 0]
            line += pixels(byte, ink, paper)
        lines.append(line)

    for i, (x, y, colour) in enumerate(SPRITES):
        if not mode.sprites >> i & 1:
            continue
        left, top = x - SPRITE_ORIGIN[0], y - SPRITE_ORIGIN[1]
        data = pattern(SCREEN + 0x3F8 + i) * 64
        for row in range(21):
            bits = int.from_bytes(bytes(fetch(data + row * 3 + n) for n in range(3)), "big")
            for p in range(24):
                if bits >> (23 - p) & 1:
                    lines[top + row][left + p] = colour
    return [bytes(line) for line in lines]


def main() -> int:
    args = arg_parser(__doc__).parse_args()
    args.out_dir.mkdir(parents=True, exist_ok=True)
    image = args.out_dir.resolve() / "fetch_rom.bin"
    build(image)
    return check(*capture(args, image))


def check(out: Path, flash_image: Path, frames: list[tuple[int, list[bytes]]]) -> int:
    want = [expected(mode, char_rom(flash_image)) for mode in MODES]
    y0, x0 = WINDOW
    shown: set[int] = set()
    bad = 0
    for edge, lines in frames:
        if len(lines) < y0 + HEIGHT:
            continue                            # the first frame starts partway
        border = lines[y0 + HEIGHT // 2][x0 - 8]
        if border == SETUP_BORDER:
            continue
        if border >= len(MODES):
            print(f"edge {edge}: border colour {border} belongs to no mode")
            bad += 1
            continue
        got = [ln[x0:x0 + WIDTH] for ln in lines[y0:y0 + HEIGHT]]
        wrong = [(y, x // 8) for y in range(HEIGHT) for x in range(0, WIDTH, 8)
                 if got[y][x:x + 8] != want[border][y][x:x + 8]]
        shown.add(border)
        bad += bool(wrong)
        where = f"{len(wrong)} of {HEIGHT * COLUMNS} cell lines wrong, first at line " \
                f"{wrong[0][0]}, column {wrong[0][1]}" if wrong else "ok"
        print(f"edge {edge}: {MODES[border].name}: {where}")
        write_png(out / f"mode_{border}.png", lines)
    missing = [mode.name for i, mode in enumerate(MODES) if i not in shown]
    if missing:
        print(f"never shown: {', '.join(missing)}", file=sys.stderr)
    return 1 if bad or missing else 0


if __name__ == "__main__":
    sys.exit(main())
