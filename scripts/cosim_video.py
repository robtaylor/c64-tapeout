"""Run Jacquard cosim and read the video it draws. Shared by the check_*.py scripts.

Stdlib only. The frame format is in Jacquard's ``docs/raster-sinks.md``.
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

from build_flash_image import REGIONS

ROOT = Path(__file__).resolve().parent.parent
CONFIG = ROOT / "cocotb" / "sim_config.json"
# magic, frame, end edge, width, height, bits per pixel, dropped, crc32, bytes
HEADER = struct.Struct("<4sIQ6I")
Frame = tuple[int, list[bytes]]     # end edge, lines of colour indexes

# C64 palette (Pepto), indexed by colorIndex.
PALETTE = [
    (0x00, 0x00, 0x00), (0xFF, 0xFF, 0xFF), (0x68, 0x37, 0x2B), (0x70, 0xA4, 0xB2),
    (0x6F, 0x3D, 0x86), (0x58, 0x8D, 0x43), (0x35, 0x28, 0x79), (0xB8, 0xC7, 0x6F),
    (0x6F, 0x4F, 0x25), (0x43, 0x39, 0x00), (0x9A, 0x67, 0x59), (0x44, 0x44, 0x44),
    (0x6C, 0x6C, 0x6C), (0x9A, 0xD2, 0x84), (0x6C, 0x5E, 0xB5), (0x95, 0x95, 0x95),
]


def arg_parser(doc: str | None) -> argparse.ArgumentParser:
    """Return a parser with the arguments that ``capture`` needs."""
    ap = argparse.ArgumentParser(description=doc,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out-dir", type=Path, required=True)
    ap.add_argument("--config", type=Path, default=CONFIG, help="cosim config to start from")
    ap.add_argument("cosim", nargs="+", help="cosim command, without --config")
    return ap


def capture(args: argparse.Namespace,
            firmware: Path | None = None) -> tuple[Path, Path, list[Frame]]:
    """Run cosim and return the output directory, the flash image and the frames.

    Boots ``firmware``, or the config's own flash image. Exits with the end of the
    log if cosim fails or draws nothing.
    """
    out = args.out_dir.resolve()
    out.mkdir(parents=True, exist_ok=True)
    config, sock, log = out / "config.json", out / "video.sock", out / "cosim.log"

    cfg = json.loads(args.config.read_text())
    [rom] = [m for m in cfg["qspi_memory"] if m["name"] == "rom"]
    if firmware:
        rom["firmware"] = str(firmware)
    [sink] = cfg["raster_sinks"]
    sink["socket"] = str(sock)
    config.write_text(json.dumps(cfg, indent=2))

    status, frames = run_cosim([*args.cosim, "--config", str(config)], sock, log)
    if status or not frames:
        print("\n".join(log.read_text(errors="replace").splitlines()[-20:]), file=sys.stderr)
        sys.exit(f"cosim ended with status {status} after {len(frames)} frames, see {log}")
    return out, ROOT / rom["firmware"], frames


def read_frames(stream: BinaryIO) -> Iterator[Frame]:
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


def run_cosim(cmd: list[str], sock: Path, log: Path) -> tuple[int, list[Frame]]:
    """Run cosim to its end. Return its exit status and the frames it sent."""
    frames: list[Frame] = []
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


COLUMNS, ROWS = 40, 25
WINDOW = (63, 140)              # first line and pixel of the text in a frame
UNREADABLE = "?"


def pixels(byte: int, ink: int, paper: int) -> bytes:
    """One byte of graphics as 8 pixels, leftmost first."""
    return bytes(ink if byte >> (7 - p) & 1 else paper for p in range(8))


def char_rom(flash_image: Path) -> bytes:
    [(offset, size)] = [(off, size) for name, size, off in REGIONS if name == "rom_chargen.sv"]
    return flash_image.read_bytes()[offset:offset + size]


def read_screen(lines: list[bytes], flash_image: Path, text: int, background: int) -> list[str]:
    """Return the text rows of a frame, with ``UNREADABLE`` for unknown cells.

    Matches each cell against the glyphs of screen codes 0 to 63 in the character
    ROM, drawn in colour ``text`` on ``background``.
    """
    rom = char_rom(flash_image)
    # Screen codes 0-31 are ASCII 64-95 and 32-63 are themselves.
    glyphs = {
        b"".join(pixels(byte, text, background) for byte in rom[c * 8:c * 8 + 8]): chr(c + 64 if c < 32 else c)
        for c in range(64)
    }
    assert len(glyphs) == 64, "two characters share a glyph"
    y0, x0 = WINDOW

    def cell(row: int, col: int) -> str:
        y, x = y0 + row * 8, x0 + col * 8
        return glyphs.get(b"".join(ln[x:x + 8] for ln in lines[y:y + 8]), UNREADABLE)

    return ["".join(cell(r, c) for c in range(COLUMNS)).rstrip() for r in range(ROWS)]
