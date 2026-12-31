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

import argparse
import json
import socket
import struct
import subprocess
import sys
import time
import zlib
from collections.abc import Iterator
from pathlib import Path
from typing import BinaryIO

ROOT = Path(__file__).resolve().parent.parent
EXPECTED = ROOT / "cocotb" / "fixtures" / "c64_bringup_expected.json"
CONFIG = ROOT / "cocotb" / "sim_config.json"
BRINGUP_ROM = ROOT / "cocotb" / "fixtures" / "c64_bringup_rom.bin"
# magic, frame, end edge, width, height, bits per pixel, dropped, crc32, bytes
HEADER = struct.Struct("<4sIQ6I")
MIN_LINE_SAMPLES = 400      # a PAL line is 504 pixels (63 cycles x 8)

# C64 palette (Pepto), indexed by colorIndex; same table as the Jacquard renderer.
PALETTE = [
    (0x00, 0x00, 0x00), (0xFF, 0xFF, 0xFF), (0x68, 0x37, 0x2B), (0x70, 0xA4, 0xB2),
    (0x6F, 0x3D, 0x86), (0x58, 0x8D, 0x43), (0x35, 0x28, 0x79), (0xB8, 0xC7, 0x6F),
    (0x6F, 0x4F, 0x25), (0x43, 0x39, 0x00), (0x9A, 0x67, 0x59), (0x44, 0x44, 0x44),
    (0x6C, 0x6C, 0x6C), (0x9A, 0xD2, 0x84), (0x6C, 0x5E, 0xB5), (0x95, 0x95, 0x95),
]


def bringup_config(config: Path, out: Path, sock: Path) -> None:
    """Write ``config`` to ``out`` with the bring-up ROM and our socket."""
    cfg = json.loads(config.read_text())
    [rom] = [m for m in cfg["qspi_memory"] if m["name"] == "rom"]
    rom["firmware"] = str(BRINGUP_ROM)
    [sink] = cfg["raster_sinks"]
    sink["socket"] = str(sock)
    out.write_text(json.dumps(cfg, indent=2))


def read_frames(stream: BinaryIO) -> Iterator[tuple[int, list[bytes]]]:
    """Yield ``(end_edge, lines)`` until cosim closes the socket."""
    while len(header := stream.read(HEADER.size)) == HEADER.size:
        magic, _, edge, width, height, _, dropped, crc, size = HEADER.unpack(header)
        assert magic == b"JQRF", f"not a raster frame: {magic!r}"
        pixels = stream.read(size)
        if len(pixels) < size:
            return                      # cosim ended partway through a frame
        assert zlib.crc32(pixels) == crc, f"frame at edge {edge}: bad checksum"
        assert not dropped, f"frame at edge {edge}: {dropped} pixels outside the sink"
        yield edge, [pixels[y * width:(y + 1) * width] for y in range(height)]


def run_cosim(cmd: list[str], sock: Path, log: Path) -> tuple[int, list[tuple[int, list[bytes]]]]:
    """Run cosim to its end. Return its exit status and the frames it sent."""
    frames: list[tuple[int, list[bytes]]] = []
    with log.open("wb") as f, subprocess.Popen(
            cmd, cwd=ROOT, stdout=f, stderr=subprocess.STDOUT) as proc:
        try:
            while proc.poll() is None:
                with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
                    try:
                        s.connect(str(sock))
                    except (FileNotFoundError, ConnectionRefusedError):
                        time.sleep(0.1)
                        continue
                    with s.makefile("rb") as stream:
                        frames.extend(read_frames(stream))
        except BaseException:
            proc.kill()
            raise
    return proc.returncode, frames


def write_png(path: Path, lines: list[bytes], scale: int = 2) -> None:
    width = max(len(ln) for ln in lines)
    scaled = [bytes(c) * scale for c in PALETTE]
    blank = b"\x00\x00\x00" * scale
    rows = []
    for ln in lines:
        px = b"".join(map(scaled.__getitem__, ln)) + blank * (width - len(ln))
        rows.extend([b"\x00" + px] * scale)
    w, h = width * scale, len(lines) * scale

    def chunk(tag: bytes, body: bytes) -> bytes:
        return (struct.pack(">I", len(body)) + tag + body
                + struct.pack(">I", zlib.crc32(tag + body) & 0xFFFFFFFF))

    png = (b"\x89PNG\r\n\x1a\n"
           + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
           + chunk(b"IDAT", zlib.compress(b"".join(rows), 6))
           + chunk(b"IEND", b""))
    path.write_bytes(png)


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
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out-dir", type=Path, required=True)
    ap.add_argument("--config", type=Path, default=CONFIG, help="cosim config to start from")
    ap.add_argument("--expected", type=Path, default=EXPECTED)
    ap.add_argument("cosim", nargs="+", help="cosim command, without --config")
    args = ap.parse_args()

    out = args.out_dir.resolve()
    out.mkdir(parents=True, exist_ok=True)
    config, sock, log = out / "config.json", out / "video.sock", out / "cosim.log"
    bringup_config(args.config, config, sock)
    status, frames = run_cosim([*args.cosim, "--config", str(config)], sock, log)
    if status:
        print("\n".join(log.read_text(errors="replace").splitlines()[-20:]), file=sys.stderr)
        print(f"cosim failed with status {status}, see {log}", file=sys.stderr)
        return 1

    exp = json.loads(args.expected.read_text())
    row = display_row(exp)
    n_ok = 0
    for i, (edge, lines) in enumerate(frames):
        res = check_frame(lines, exp, row)
        n_ok += res["ok"]
        print(f"frame {i}: edge {edge} {json.dumps(res)}")
        write_png(out / f"frame_{i:02d}.png", lines)
    print(f"{n_ok} of {len(frames)} frames match the expected pattern")
    return 0 if frames and n_ok == len(frames) else 1


if __name__ == "__main__":
    sys.exit(main())
