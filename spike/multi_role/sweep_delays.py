"""Run the graphics test with different chip delays. Needs build.sh first.

    python3 spike/multi_role/sweep_delays.py

Delays are in 7.93 ns steps; role_board.sv says what each one is. Good settings must
draw every pixel with no fault. Bad ones must be caught by the board's fault flag, which
shows that its checks work.
"""

from __future__ import annotations

import re
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent

STEP = 7.93                                 # ns
CELL = {"fast": 1.2, "typical": 2.0, "slow": 3.8}       # ns, from the GF180 library

# From a die's clock or input to its output pin. The GF180 pad library gives 3 to 6 ns
# fast, 4 to 7 typical and 7 to 10 slow for an input pad and an output pad together,
# driving 50 to 100 pF. With the slowest output path of the single-chip layout between
# them, that makes about 8, 12 and 21 ns. These go to both sides of that.
PAD = {"fast": (1, 1), "typical": (1, 2), "slow": (1, 4)}      # steps: least, most


def cells(instance: str) -> int:
    """How many cells role_die.sv has in a chain."""
    found = re.findall(rf"delay_cells #\((\d+)\)\s+{instance} ", (HERE / "role_die.sv").read_text())
    assert len(found) == 1, f"{instance}: {found}"
    return int(found[0])


def chips(vic: str, others: str, pla: int, most: int) -> str:
    def steps(instance: str, speed: str) -> int:
        return round(cells(instance) * CELL[speed] / STEP)
    return (f"VIC_PAD={PAD[vic][most]} AEC_LATE={steps('aec_delay', vic)} VIC_DRIVE={steps('drive_delay', vic)} "
            f"CPU_PAD={PAD[others][most]} CPU_HOLD={steps('hold', others)} CIA_PAD={PAD[others][most]} PLA_STEPS={pla}")


PAIRS = [(speed, speed) for speed in CELL] + [("fast", "slow"), ("slow", "fast")]
GOOD = list(dict.fromkeys(chips(*pair, pla, most) for pair in PAIRS for pla in (3, 4) for most in (0, 1)))
BAD = ["AEC_LATE=0", "AEC_LATE=1", "AEC_LATE=8 VIC_DRIVE=0", "CPU_HOLD=0", "PLA_STEPS=1", "PLA_STEPS=9"]


def run(delays: str) -> tuple[bool, str]:
    done = subprocess.run([sys.executable, str(HERE / "check_rtl.py"), "fetches", *delays.split()],
                          capture_output=True, text=True, check=False)
    if done.returncode == 0:
        return True, "passes"
    faults = [ln for ln in done.stdout.splitlines() if ln.startswith("first fault:")]
    return False, " | ".join(faults) or "NO FAULT SEEN: " + (done.stdout + done.stderr)[-300:]


def main() -> int:
    extra = sys.argv[1:]
    cases = [(d, None) for d in extra] or [(d, True) for d in GOOD] + [(d, False) for d in BAD]
    wrong = 0
    with ThreadPoolExecutor(4) as pool:
        for (delays, want), (passed, text) in zip(cases, pool.map(run, [d for d, _ in cases])):
            ok = want is None or (passed == want and not text.startswith("NO FAULT"))
            wrong += not ok
            print(f"{'ok   ' if ok else 'WRONG'} {delays}: {text}", flush=True)
    return int(wrong > 0)


if __name__ == "__main__":
    sys.exit(main())
