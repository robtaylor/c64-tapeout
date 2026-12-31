#!/usr/bin/env python3
"""Can one QSPI bus serve the CPU and the VIC? See vic-fetch-schedule.md.

Simulates the bus over PAL raster lines, in 64 MHz pad clocks. Accesses can't be
interrupted once started. The CPU uses the bus in every cycle it isn't halted.

Run:  python3 docs/spikes/vic-fetch-schedule.py
"""

from typing import NamedTuple

CYCLE = 64                      # pad clocks in a C64 cycle
LINE = 63 * CYCLE
WRITE = 22                      # measured by sim-qspi
SAMPLE = 30                     # the VIC samples at the end of its half cycle
BURST = 10                      # screen codes per burst
BURST_BYTE = 4                  # each further byte of a burst: 2 SCK


class Job(NamedTuple):
    release: int
    deadline: int
    length: int
    kind: str                   # cpu, code, glyph or sprite
    line: int
    column: int = 0


def line_jobs(line: int, read: int, sprites: int, ahead: bool,
              codes_from: int) -> list[Job]:
    start = line * LINE
    bad = line % 8 == 0
    jobs = []
    for c in range(63):
        at = start + c * CYCLE
        # The CPU may still write in the first three cycles after BA falls.
        writing = (bad and 11 <= c < 14) or (sprites and 54 <= c < 57)
        halted = (bad and 11 <= c <= 53) or (sprites and (c >= 54 or c < 10))
        if writing:             # latched by the controller, so it can finish late
            jobs.append(Job(at, at + CYCLE + SAMPLE - 4, WRITE, "cpu", line))
        elif not halted:
            jobs.append(Job(at, at + 60, read, "cpu", line))
    for s in range(sprites):    # a pointer, then three bytes in one burst
        at = start + (57 + 2 * s) * CYCLE
        jobs.append(Job(at - CYCLE, at + SAMPLE, read, "sprite", line))
        jobs.append(Job(at + SAMPLE + 1, at + 2 * CYCLE - 2,
                        read + 2 * BURST_BYTE, "sprite", line))
    if bad:
        for col in range(0, 40, BURST):
            jobs.append(Job(start + codes_from * CYCLE, start + (15 + col) * CYCLE + SAMPLE - read,
                            read + (BURST - 1) * BURST_BYTE, "code", line, col))
    early = start + codes_from * CYCLE if bad else start - 6 * CYCLE
    for col in range(40):
        own = start + (15 + col) * CYCLE
        release = early if ahead or bad else own
        jobs.append(Job(release, own + SAMPLE, read, "glyph", line, col))
    return jobs


def simulate(read: int, sprites: int, ahead: bool = True, codes_from: int = 11,
             lines: int = 17) -> str:
    todo = sorted(j for n in range(lines) for j in line_jobs(n, read, sprites, ahead, codes_from))
    now = busy = 0
    missed: dict[str, int] = {}
    held: list[tuple[int, int]] = []        # when each glyph enters and leaves the buffer
    while todo:
        near = [j for j in todo if j.release < now + 3 * CYCLE]
        codes = {(j.line, j.column) for j in near if j.kind == "code"}

        def can_start(j: Job) -> bool:
            if j.kind != "glyph":
                return True
            if (j.line, j.column // BURST * BURST) in codes:
                return False                # its screen code isn't here yet
            end = now + j.length            # never make the CPU or a sprite late
            return all(max(end, k.release) + k.length <= k.deadline
                       for k in near if k.kind in ("cpu", "sprite"))

        ready = [j for j in near if j.release <= now and can_start(j)]
        if not ready:
            now = min(j.release for j in todo if j.release > now)
            continue
        job = min(ready, key=lambda j: j.deadline)
        todo.remove(job)
        now += job.length
        busy += job.length
        if now > job.deadline:
            missed[job.kind] = missed.get(job.kind, 0) + 1
        elif job.kind == "glyph":
            held.append((now, job.deadline))
    depth = max((sum(a <= t < b for a, b in held) for t, _ in held), default=0)
    return (f"{read:4} | {sprites:7} | {'ahead' if ahead else 'in cycle':8} | {codes_from:5} | "
            f"{busy / (lines * LINE):4.0%} | {depth:6} | {missed or 'none'}")


if __name__ == "__main__":
    print("read | sprites | fetch    | codes | load | buffer | missed")
    print(simulate(35, 0, ahead=False))
    for clocks in (35, 37, 38):
        for count in (0, 8):
            print(simulate(clocks, count))
    for cycle in (13, 14):      # BA falls in cycle 11
        print(simulate(35, 0, codes_from=cycle))
