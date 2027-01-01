#!/usr/bin/env python3
"""Can one QSPI bus serve the CPU and the VIC? See vic-fetch-schedule.md.

Simulates the bus over PAL raster lines, in 64 MHz pad clocks. Accesses can't be
interrupted once started. The CPU uses the bus in every cycle it isn't halted.

Run:  python3 docs/spikes/vic-fetch-schedule.py
"""

from collections import Counter
from typing import NamedTuple

CYCLE = 64                      # pad clocks in a C64 cycle
LINE = 63 * CYCLE
LINES = 17                      # simulated lines, three of them ordinary badlines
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
    needs_code: bool = False    # a text glyph's address comes from its screen code


def burst(count: int, read: int) -> int:
    return read + (count - 1) * BURST_BYTE


def drawn(line: int, col: int) -> int:
    """When the VIC samples this column's glyph."""
    return line * LINE + (15 + col) * CYCLE + SAMPLE


def cpu_read(line: int, cycle: int, read: int) -> Job:
    at = line * LINE + cycle * CYCLE
    return Job(at, at + 60, read, "cpu", line)


def cpu_write(line: int, cycle: int) -> Job:
    """Latched by the controller, so it can finish in the next cycle."""
    at = line * LINE + cycle * CYCLE
    return Job(at, at + CYCLE + SAMPLE - 4, WRITE, "cpu", line)


def line_jobs(line: int, read: int, sprites: int = 0, ahead: bool = True,
              codes_from: int = 11) -> list[Job]:
    start = line * LINE
    bad = line % 8 == 0
    jobs = []
    for c in range(63):
        # The CPU may still write in the first three cycles after BA falls.
        writing = (bad and 11 <= c < 14) or (sprites and 54 <= c < 57)
        halted = (bad and 11 <= c <= 53) or (sprites and (c >= 54 or c < 10))
        if writing:
            jobs.append(cpu_write(line, c))
        elif not halted:
            jobs.append(cpu_read(line, c, read))
    for s in range(sprites):    # a pointer, then three bytes in one burst
        at = start + (57 + 2 * s) * CYCLE
        jobs.append(Job(at - CYCLE, at + SAMPLE, read, "sprite", line))
        jobs.append(Job(at + SAMPLE + 1, at + 2 * CYCLE - 2,
                        burst(3, read), "sprite", line))
    if bad:
        for col in range(0, 40, BURST):
            jobs.append(Job(start + codes_from * CYCLE, drawn(line, col) - read,
                            burst(BURST, read), "code", line, col))
    early = start + codes_from * CYCLE if bad else start - 6 * CYCLE
    for col in range(40):
        release = early if ahead or bad else drawn(line, col) - SAMPLE
        jobs.append(Job(release, drawn(line, col), read, "glyph", line, col, bad))
    return jobs


def fli_jobs(line: int, read: int, bitmap: bool) -> list[Job]:
    """A badline forced by a $D011 write in cycle 13, so BA falls in cycle 14.

    The chip reads $FF for the first three codes, and the CPU is halted at once
    because the cycle after the write is a read.
    """
    start = line * LINE
    jobs = [cpu_read(line, c, read) for c in range(63) if c < 13 or c >= 54]
    jobs.append(cpu_write(line, 13))
    forced = start + 14 * CYCLE + read      # worst case: a stale read is in the way
    for col in range(3, 40, BURST):
        # Text needs the code in time to fetch its glyph, a bitmap only for its colours.
        deadline = drawn(line, col) - (0 if bitmap else read)
        jobs.append(Job(forced, deadline, burst(min(BURST, 40 - col), read), "code", line, col))
    for col in range(40):
        jobs.append(Job(start - 6 * CYCLE if bitmap else forced, drawn(line, col), read,
                        "glyph", line, col, not bitmap and col >= 3))
    return jobs


def split_jobs(line: int, read: int, cycle: int) -> list[Job]:
    """An ordinary line in which a write in this cycle changes where glyphs come from."""
    fresh = line * LINE + (cycle + 1) * CYCLE
    return [j._replace(release=max(j.release, fresh))
            if j.kind == "glyph" and j.deadline > fresh else j
            for j in line_jobs(line, read)]


def run(jobs: list[Job]) -> tuple[float, int, dict[str, int]]:
    """Returns the load over LINES lines, the most glyphs held at once, and what came too late."""
    todo = sorted(jobs)
    now = busy = 0
    missed: Counter[str] = Counter()
    held: list[tuple[int, int]] = []        # when each glyph enters and leaves the buffer
    while todo:
        near = [j for j in todo if j.release < now + 3 * CYCLE]
        late = [j for j in near if j.kind == "glyph" and max(now, j.release) + j.length > j.deadline]
        for j in late:                      # too late to draw, so don't spend the bus on it
            todo.remove(j)
            near.remove(j)
            missed["glyph"] += 1
        if not todo:
            break
        codes = [j for j in near if j.kind == "code"]

        def can_start(j: Job) -> bool:
            if j.kind != "glyph":
                return True
            if j.needs_code and any(k.line == j.line and k.column <= j.column for k in codes):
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
            missed[job.kind] += 1
        elif job.kind == "glyph":
            held.append((now, job.deadline))
    depth = max((sum(a <= t < b for a, b in held) for t, _ in held), default=0)
    return busy / (LINES * LINE), depth, dict(missed)


def simulate(read: int, sprites: int, ahead: bool = True, codes_from: int = 11) -> str:
    load, depth, missed = run([j for n in range(LINES)
                               for j in line_jobs(n, read, sprites, ahead, codes_from)])
    return (f"{read:4} | {sprites:7} | {'ahead' if ahead else 'in cycle':8} | {codes_from:5} | "
            f"{load:4.0%} | {depth:6} | {missed or 'none'}")


if __name__ == "__main__":
    print("read | sprites | fetch    | codes | load | buffer | missed")
    print(simulate(35, 0, ahead=False))
    for clocks in (35, 37, 38):
        for count in (0, 8):
            print(simulate(clocks, count))
    for cycle in (13, 14):      # BA falls in cycle 11
        print(simulate(35, 0, codes_from=cycle))

    print("\nFLI, a forced badline on every line")
    for clocks in (35, 37, 38, 42, 46):
        for bitmap in (False, True):
            load, depth, missed = run([j for n in range(LINES) for j in fli_jobs(n, clocks, bitmap)])
            print(f"{clocks:4} | {'bitmap' if bitmap else 'text':6} | {load:4.0%} | "
                  f"{depth:6} | {missed or 'none'}")

    print("\nGlyph source changed once in an ordinary line, 35 clocks per read")
    for cycle in (4, 5, 10, 14, 18, 24, 34, 44):
        missed = run(line_jobs(1, 35) + split_jobs(2, 35, cycle))[2]
        print(f"cycle {cycle:2} | {missed.get('glyph', 0):2} of {min(40, 54 - cycle):2} glyphs late | "
              f"other: { {k: v for k, v in missed.items() if k != 'glyph'} or 'none'}")

    print("\nCharacter ROM on the die, so text needs only screen codes from the bus")
    for clocks in (35, 50, 56, 60):
        load, _, missed = run([j for n in range(LINES) for j in line_jobs(n, clocks, sprites=8)
                               if j.kind != "glyph"])
        print(f"{clocks:4} | {load:4.0%} | {missed or 'none'}")
