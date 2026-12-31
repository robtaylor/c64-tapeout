#!/usr/bin/env python3
"""Run the bring-up ROM in Jacquard cosim and check the video frames it draws.

Cosim itself passes whatever the chip draws. This derives a config from the
cosim config, with the bring-up ROM (``scripts/build_bringup_rom.py``) as the
flash image, and starts the given cosim command on it. It then checks each frame
from the config's raster sink against ``cocotb/fixtures/c64_bringup_expected.json``.
Every frame has to match. Stdlib only.

Normally run through ``make jacquard-test``:

    python3 scripts/check_bringup_frames.py --out-dir build/jacquard/bringup -- \\
        jacquard cosim NETLIST --backend cpu --max-clock-edges 8000000 ...

``--out-dir`` receives config.json, cosim.log and a PNG of each frame. The frame
format is in Jacquard's ``docs/raster-sinks.md``.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

from cosim_video import ROOT, arg_parser, capture, write_png

EXPECTED = ROOT / "cocotb" / "fixtures" / "c64_bringup_expected.json"
BRINGUP_ROM = ROOT / "cocotb" / "fixtures" / "c64_bringup_rom.bin"
MIN_LINE_SAMPLES = 400      # a PAL line is 504 pixels (63 cycles x 8)


def display_row(exp: dict) -> bytes:
    """Expected display row: cell c is colour ``c % colour_ram_mod`` where
    g_byte has a 1 bit (MSB = leftmost pixel) and bg_colour where it has a 0."""
    g, bg, mod = exp["g_byte"], exp["bg_colour"], exp["colour_ram_mod"]
    return bytes(
        (c % mod) if (g >> (7 - p)) & 1 else bg
        for c in range(exp["display_columns"]) for p in range(8)
    )


def check_frame(lines: list[bytes], exp: dict, row: bytes) -> dict:
    """Compare one frame with the expected bands and display window."""
    full = abs(len(lines) - exp["raster_lines"]) <= 1 and all(
        len(ln) >= MIN_LINE_SAMPLES for ln in lines[1:-1])
    res: dict = {"lines": len(lines), "full": full, "ok": False}
    if not full:
        return res
    # Display window: first row (top-down) containing the whole expected row.
    win = next(((y, x) for y, ln in enumerate(lines) if (x := ln.find(row)) >= 0), None)
    res["window"] = win
    if win is None:
        return res
    y0, x0 = win
    top, bottom = exp["display_lines"]
    n_disp = bottom - top + 1
    disp_ok = sum(1 for ln in lines[y0:y0 + n_disp] if ln[x0:x0 + len(row)] == row)
    res["display_rows_ok"] = f"{disp_ok}/{n_disp}"

    # Border bands: raster r = y - y0 + top. Use the pixels just right of the
    # display window (right border), where a band colour shows on every line.
    band_lines, counter_from = exp["band_lines"], exp["frame_counter_from_line"]
    band_ok = band_n = 0
    counter_colours: dict[int, int] = {}
    mismatches = []
    a = x0 + len(row) + 4
    for y, ln in enumerate(lines):
        seg = ln[a:a + 24]
        if not seg:
            continue
        mode = max(set(seg), key=seg.count)
        r = (y - y0 + top) % exp["raster_lines"]
        if r >= counter_from:
            counter_colours[mode] = counter_colours.get(mode, 0) + 1
            continue
        if r % band_lines == 0:
            continue                    # band boundary: loop latency
        band_n += 1
        want = (r // band_lines) & 15
        if mode == want:
            band_ok += 1
        else:
            mismatches.append((y, r, want, mode))
    res["band_rows_ok"] = f"{band_ok}/{band_n}"
    res["band_mismatches"] = mismatches[:10]
    res["frame_counter_colours"] = counter_colours
    res["ok"] = disp_ok == n_disp and band_ok == band_n
    return res


def main() -> int:
    ap = arg_parser(__doc__)
    ap.add_argument("--expected", type=Path, default=EXPECTED)
    args = ap.parse_args()
    out, _, frames = capture(args, BRINGUP_ROM)

    exp = json.loads(args.expected.read_text())
    row = display_row(exp)
    n_ok = 0
    for i, (edge, lines) in enumerate(frames):
        res = check_frame(lines, exp, row)
        n_ok += res["ok"]
        print(f"frame {i}: edge {edge} {json.dumps(res)}")
        write_png(out / f"frame_{i:02d}.png", lines)
    print(f"{n_ok} of {len(frames)} frames match the expected pattern")
    return 0 if n_ok == len(frames) else 1


if __name__ == "__main__":
    sys.exit(main())
