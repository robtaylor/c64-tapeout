#!/usr/bin/env python3
"""Boot the real ROMs in Jacquard cosim and read the BASIC prompt off the video.

Takes the last video frame, matches each 8x8 cell of the text window against the
character ROM, and requires the start-up message and ``READY.``. It reads only
pixels, so it passes only if the VIC fetched both the screen codes and the glyphs.
Stdlib only.

Normally run through ``make jacquard-test-ready``:

    python3 scripts/check_ready_screen.py --out-dir build/jacquard/ready -- \\
        jacquard cosim NETLIST --backend cpu --max-clock-edges 281800000 ...

``--out-dir`` receives config.json, cosim.log and ready.png, the last frame.
"""

from __future__ import annotations

import sys
from pathlib import Path

from cosim_video import Frame, arg_parser, capture, read_screen, write_png

TEXT, BACKGROUND = 14, 6        # light blue on blue, set by the KERNAL
EXPECTED = {
    1: "    **** COMMODORE 64 BASIC V2 ****",
    3: " 64K RAM SYSTEM  38911 BASIC BYTES FREE",
    5: "READY.",
}


def main() -> int:
    return check(*capture(arg_parser(__doc__).parse_args()))


def check(out: Path, flash_image: Path, frames: list[Frame]) -> int:
    edge, lines = frames[-1]
    write_png(out / "ready.png", lines)
    screen = read_screen(lines, flash_image, TEXT, BACKGROUND)
    print("\n".join(screen).rstrip())
    wrong = [row for row, text in EXPECTED.items() if screen[row] != text]
    if wrong:
        print(f"frame at edge {edge}: rows {wrong} don't show the BASIC prompt, "
              f"see {out / 'ready.png'}", file=sys.stderr)
        return 1
    print(f"READY. is readable in the frame at edge {edge}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
