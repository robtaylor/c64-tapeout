#!/usr/bin/env python3
"""Capture and check video-tap frames from the bring-up ROM cosim run.

Reads the Jacquard ``signal_streams`` video tap (UNIX socket, or a raw dump of
it), assembles frames on vsync, writes each complete frame as a PNG and checks
the steady-state frames against ``cocotb/fixtures/c64_bringup_expected.json``
(written by ``scripts/build_bringup_rom.py``). Stdlib only.

Tap wire format (Jacquard ``src/sim/cosim/signal_stream.rs``; the live viewer is
Jacquard's ``docs/architecture/decisions/spikes/video-streaming-tap/
c64_video_renderer.py``): repeated ``[u64 first_tick LE][u32 n LE][n sample
bytes]``, each sample packing the configured signals LSB-first in config order.
The bit-to-pad map is read from the ``video`` stream's ``signals`` list in the
cosim config, so reordering the config needs no change here. chip_core.sv
drives ``bidir[1+i]`` with ``colorIndex[i]``, ``bidir[5]`` with hsync and
``bidir[6]`` with vsync.

    # live: drain the socket while cosim runs, then analyse
    python3 scripts/check_bringup_frames.py --socket /tmp/c64-video.sock \\
        --raw /tmp/claude/c64-bringup/tap.raw --png-dir /tmp/claude/c64-bringup
    # offline: analyse a saved dump
    python3 scripts/check_bringup_frames.py --raw tap.raw --png-dir out/
"""

from __future__ import annotations

import argparse
import bisect
import itertools
import json
import re
import socket
import struct
import sys
import time
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
EXPECTED = ROOT / "cocotb" / "fixtures" / "c64_bringup_expected.json"
CONFIG = ROOT / "cocotb" / "sim_config.json"
HEADER = struct.Struct("<QI")
PAD_COLOUR0, PAD_HSYNC, PAD_VSYNC = 1, 5, 6     # chip_core.sv pad assignment
MIN_LINE_SAMPLES = 400      # a PAL line is 504 pixels (63 cycles x 8)

# C64 palette (Pepto), indexed by colorIndex; same table as the Jacquard renderer.
PALETTE = [
    (0x00, 0x00, 0x00), (0xFF, 0xFF, 0xFF), (0x68, 0x37, 0x2B), (0x70, 0xA4, 0xB2),
    (0x6F, 0x3D, 0x86), (0x58, 0x8D, 0x43), (0x35, 0x28, 0x79), (0xB8, 0xC7, 0x6F),
    (0x6F, 0x4F, 0x25), (0x43, 0x39, 0x00), (0x9A, 0x67, 0x59), (0x44, 0x44, 0x44),
    (0x6C, 0x6C, 0x6C), (0x9A, 0xD2, 0x84), (0x6C, 0x5E, 0xB5), (0x95, 0x95, 0x95),
]


def drain_socket(path: str, raw: Path, idle_s: float) -> None:
    """Copy the tap stream to ``raw`` until cosim goes away for ``idle_s``."""
    last = time.time()
    connected = False
    with raw.open("wb") as f:
        while True:
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
                try:
                    s.connect(path)
                except (FileNotFoundError, ConnectionRefusedError):
                    if connected and time.time() - last > idle_s:
                        return
                    time.sleep(0.2)
                    continue
                connected = True
                print(f"connected to {path}", file=sys.stderr)
                while chunk := s.recv(1 << 20):
                    f.write(chunk)
            f.flush()
            last = time.time()
            print("tap disconnected", file=sys.stderr)


def read_samples(raw: Path) -> tuple[bytes, list[tuple[int, int]]]:
    """Return the sample bytes and one ``(sample_index, first_tick)`` per batch."""
    data = raw.read_bytes()
    out = bytearray()
    batches: list[tuple[int, int]] = []
    off = 0
    while off + HEADER.size <= len(data):
        tick, n = HEADER.unpack_from(data, off)
        off += HEADER.size
        if off + n > len(data):
            break                       # truncated final batch
        batches.append((len(out), tick))
        out += data[off:off + n]
        off += n
    return bytes(out), batches


def pad_bits(config: Path, stream: str = "video") -> dict[int, int]:
    """Map pad number -> sample bit, from the stream's ``signals`` order."""
    cfg = json.loads(config.read_text())
    sigs = next(s["signals"] for s in cfg["signal_streams"] if s["name"] == stream)
    pads = []
    for sig in sigs:
        m = re.search(r"\[(\d+)\]", sig)
        assert m, f"cannot find a pad index in signal {sig!r}"
        pads.append(int(m.group(1)))
    return {pad: bit for bit, pad in enumerate(pads)}


def colour_lut(bits: dict[int, int]) -> bytes:
    """256-entry translate table: sample byte -> colorIndex."""
    return bytes(
        sum(((b >> bits[PAD_COLOUR0 + i]) & 1) << i for i in range(4))
        for b in range(256)
    )


def rising_edges(samples: bytes, bit: int) -> list[int]:
    """Sample indices where ``bit`` goes 0 -> 1."""
    level = samples.translate(bytes((b >> bit) & 1 for b in range(256)))
    return [m.start() + 1 for m in re.finditer(b"\x00\x01", level)]


def frames_from(samples: bytes, batches: list[tuple[int, int]], bits: dict[int, int]):
    """Split the stream into frames (vsync rising) of lines (hsync rising).

    Returns ``[(first_tick_of_batch, [line_bytes, ...]), ...]``, each line
    holding decoded colorIndex values. Only frames closed by a following vsync
    are returned; the fragment before the first vsync is dropped.
    """
    colours = samples.translate(colour_lut(bits))
    vs = rising_edges(samples, bits[PAD_VSYNC])
    hs = rising_edges(samples, bits[PAD_HSYNC])
    batch_idx = [i for i, _ in batches]
    frames = []
    for start, end in itertools.pairwise(vs):
        inner = hs[bisect.bisect_right(hs, start):bisect.bisect_left(hs, end)]
        cuts = [start, *inner, end]
        lines = [colours[a:b] for a, b in itertools.pairwise(cuts)]
        tick = batches[bisect.bisect_right(batch_idx, start) - 1][1]
        frames.append((tick, lines))
    return frames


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
    ap.add_argument("--raw", type=Path, required=True, help="raw tap dump (read or written)")
    ap.add_argument("--socket", help="drain this tap socket into --raw first")
    ap.add_argument("--idle", type=float, default=30.0,
                    help="seconds without a tap connection before draining stops")
    ap.add_argument("--png-dir", type=Path, help="write frame_NN.png here")
    ap.add_argument("--config", type=Path, default=CONFIG,
                    help="cosim config whose video stream defines the sample bit order")
    ap.add_argument("--pad-order",
                    help="override the config: pads carried by sample bits 0..5, e.g. 432156")
    ap.add_argument("--expected", type=Path, default=EXPECTED)
    args = ap.parse_args()

    if args.socket:
        drain_socket(args.socket, args.raw, args.idle)
    exp = json.loads(args.expected.read_text())
    if args.pad_order:
        bits = {int(p): bit for bit, p in enumerate(args.pad_order)}
    else:
        bits = pad_bits(args.config)
    assert all(p in bits for p in range(1, 7)), f"pads 1..6 not all mapped: {bits}"
    samples, batches = read_samples(args.raw)
    frames = frames_from(samples, batches, bits)
    print(f"{len(samples)} samples, {len(frames)} vsync-delimited frames")

    if args.png_dir:
        args.png_dir.mkdir(parents=True, exist_ok=True)
    row = display_row(exp)
    n_ok = 0
    for i, (tick, lines) in enumerate(frames):
        res = check_frame(lines, exp, row)
        n_ok += res["ok"]
        print(f"frame {i}: tick {tick} {json.dumps(res)}")
        if args.png_dir and res["full"]:
            write_png(args.png_dir / f"frame_{i:02d}.png", lines)
    print(f"{n_ok} frame(s) match the expected pattern")
    return 0 if n_ok else 1


if __name__ == "__main__":
    sys.exit(main())
