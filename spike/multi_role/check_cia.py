"""Check mos6526_phi2 against rtl/mos6526.v, cycle by cycle, on random traffic.

    python3 spike/multi_role/check_cia.py [CYCLES]
"""

from __future__ import annotations

import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
OUT = ROOT / "build" / "role" / "cia"
SEEDS = range(1, 5)


def main() -> int:
    cycles = sys.argv[1] if len(sys.argv) > 1 else "5000000"
    OUT.mkdir(parents=True, exist_ok=True)
    with (OUT / "verilator.log").open("w") as log:
        subprocess.run(
            ["verilator", "--cc", "--exe", "--build", "-O3", "-Wno-fatal", "-Wno-lint",
             "--top-module", "cia_pair", "--Mdir", str(OUT / "obj"), "-CFLAGS", "-O2",
             str(HERE / "cia_pair.v"), str(HERE / "mos6526_phi2.v"),
             str(ROOT / "rtl" / "mos6526.v"), str(HERE / "cia_bench.cpp")],
            check=True, stdout=log, stderr=log)
    with ThreadPoolExecutor(len(SEEDS)) as pool:
        runs = list(pool.map(
            lambda seed: subprocess.run([OUT / "obj" / "Vcia_pair", cycles, str(seed)],
                                        capture_output=True, text=True, check=False), SEEDS))
    for run in runs:
        print(run.stdout, end="")
    return int(any(run.returncode for run in runs))


if __name__ == "__main__":
    sys.exit(main())
