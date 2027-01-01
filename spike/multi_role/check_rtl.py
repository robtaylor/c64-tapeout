"""Run role_board in Verilator and check what it draws. Needs build.sh first.

    python3 spike/multi_role/check_rtl.py fetches     # five graphics modes, every pixel
    python3 spike/multi_role/check_rtl.py ready       # boot BASIC and read READY.

Add parameters of role_board to change its delays, in 7.93 ns steps, such as PLA_STEPS=4.
"""

from __future__ import annotations

import struct
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
OUT = ROOT / "build" / "role"
sys.path.insert(0, str(ROOT / "scripts"))

import build_fetch_rom  # noqa: E402
import check_fetch_frames  # noqa: E402
import check_ready_screen  # noqa: E402

FRAMES = {"fetches": 11, "ready": 112}


def rom_image(test: str, run: Path) -> Path:
    if test == "ready":
        return ROOT / "cocotb" / "fixtures" / "c64_flash_rom.bin"
    image = run / "fetch_rom.bin"     # not shared: sweep_delays.py runs several at once
    build_fetch_rom.build(image)
    return image


def check(test: str, run: Path, image: Path, frames: list[tuple[int, list[bytes]]]) -> int:
    if max(max(line) for _, lines in frames for line in lines) > 15:    # see bit 4
        print("the board saw a fault")
        return 1
    if test == "fetches":
        return check_fetch_frames.check(run, image, frames)
    return check_ready_screen.check(run, image, frames)


def main() -> int:
    test = sys.argv[1]
    delays = sys.argv[2:]
    out = OUT.joinpath("delays", "-".join(delays)) if delays else OUT
    run = out / test
    run.mkdir(parents=True, exist_ok=True)
    image = rom_image(test, run)
    (run / "rom.hex").write_text("\n".join(f"{b:02x}" for b in image.read_bytes()))
    with (out / "verilator.log").open("w") as log:
        subprocess.run(
            ["verilator", "--cc", "--exe", "--build", "-O3", "-Wno-fatal", "-Wno-lint",
             "--top-module", "role_board", "--Mdir", str(out / "obj"), *(f"-G{d}" for d in delays), "-CFLAGS", "-O2",
             str(HERE / "role_board.sv"), str(HERE / "role_die.sv"), str(HERE / "board_ram.v"),
             str(OUT / "role_cores.v"), str(HERE / "mos6526_phi2.v"), str(HERE / "bench.cpp")],
            check=True, stdout=log, stderr=log)
    subprocess.run([str(out / "obj" / "Vrole_board"), str(FRAMES[test]), "frames.bin"],
                   cwd=run, check=True)
    data = (run / "frames.bin").read_bytes()
    frames, at = [], 0
    while at < len(data):
        clock, count = struct.unpack_from("<II", data, at)
        at += 8
        frames.append((clock, [data[at + i * 520:at + (i + 1) * 520] for i in range(count)]))
        at += count * 520
    return check(test, run, image, frames)


if __name__ == "__main__":
    sys.exit(main())
