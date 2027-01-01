# Spike: Can one QSPI bus serve the CPU and the VIC?

**Status:** Resolved (2026-12-31). Yes, if the VIC's glyphs are fetched ahead into a buffer and a single-byte read takes at most 37 pad clocks. Back-to-back reads take 35 today. This is a model; the RTL still has to confirm it.

## Question

The VIC doesn't issue memory reads yet. Once it does, is there room for them next to the CPU on the shared bus, at 32 MHz SCK and with no CPU wait states?

## Why this is in question

Single-byte reads issued back to back take 35 pad clocks each, and a C64 cycle has 64. (One read on its own takes 34 from request to data, in `make sim-qspi`. The 35 was measured on 2026-12-31 by requesting the next read as each one ended.) The CPU can use the bus in every cycle, and in 40 cycles of each text line the VIC needs a glyph as well. Two reads need 70 clocks, so they can't share a cycle. The VIC's own half is also too short: its address settles about 30 clocks before it samples the data.

## Approach

`vic-fetch-schedule.py` simulates the bus over 17 raster lines, three of them badlines. Other runs cover FLI, a mid-line change of glyph address, and the character ROM on the die. It assumes that:

- the CPU uses the bus in every cycle in which it isn't halted, which is the worst case;
- each glyph is a separate read, and screen codes come in bursts of 10 bytes;
- a sprite needs one pointer read and one 3-byte burst;
- each further byte of a burst takes 4 clocks, measured on 2027-01-01 by `make sim-qspi`;
- a glyph that can no longer arrive in time is skipped.

## Findings

| Clocks per read | Sprites | Glyphs fetched | Screen codes start | Bus load | Missed |
|---|---|---|---|---|---|
| 35 | 0 | in their own cycle | BA falls (cycle 11) | 56% | all 560 glyphs outside badlines |
| 35 | 0 or 8 | ahead | BA falls | 84-85% | none |
| 37 | 0 or 8 | ahead | BA falls | 89-90% | none |
| 38 | 0 or 8 | ahead | BA falls | 84-86% | 98 to 140 of 680 glyphs |
| 35 | 0 | ahead | cycle 13 | 84% | none |
| 35 | 0 | ahead | cycle 14 | 84% | a code and a glyph on every badline |

The buffer holds at most 17 glyphs in ordinary lines and 24 in bitmap FLI, which sets its size. Average load isn't the limit: the CPU's deadlines leave gaps, and above 37 clocks the gaps no longer fit enough glyph reads.

**FLI** forces a badline on every line, three cycles late. Nothing is missed up to 38 clocks per read, for text or bitmaps, without sprites. The CPU is halted for 40 cycles of each line, so the load is only 61% at 35 clocks. At 42 clocks, text misses a code and a glyph on every line.

**A mid-line change of glyph address** makes the VIC fetch the rest of the line again, at 35 clocks per read:

| Write in cycle | Glyphs late |
|---|---|
| 4 or earlier | 0 of 40 |
| 10 | 5 of 40 |
| 13 to 18 (worst) | 8 of up to 40 |
| 24 | 6 of 30 |
| 44 | 2 of 10 |

**With the character ROM on the die**, text needs only screen codes from the bus. Eight sprites and all CPU reads still fit at 56 clocks per read; at 60, sprites come late.

## Outcome

[The VIC fetch plan](../plans/vic-memory-fetches.md) fetches ahead. It has two margins to protect: 2 clocks per read, and 2 cycles between BA falling and the first burst of screen codes. The CPU may still be writing in those cycles, so the burst can't wait until it has stopped.
