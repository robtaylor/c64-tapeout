# Spike: Can one QSPI bus serve the CPU and the VIC?

**Status:** Resolved (2026-12-31). Yes, if the VIC's glyphs are fetched ahead into a buffer and a single-byte read takes at most 37 pad clocks. Back-to-back reads take 35 today. This is a model; the RTL still has to confirm it.

## Question

The VIC doesn't issue memory reads yet. Once it does, is there room for them next to the CPU on the shared bus, at 32 MHz SCK and with no CPU wait states?

## Why this is in question

Single-byte reads issued back to back take 35 pad clocks each, and a C64 cycle has 64. (One read on its own takes 34 from request to data, in `make sim-qspi`. The 35 was measured on 2026-12-31 by requesting the next read as each one ended.) The CPU can use the bus in every cycle, and in 40 cycles of each text line the VIC needs a glyph as well. Two reads need 70 clocks, so they can't share a cycle. The VIC's own half is also too short: its address settles about 30 clocks before it samples the data.

## Approach

`vic-fetch-schedule.py` simulates the bus over 17 raster lines, three of them badlines. It assumes that:

- the CPU uses the bus in every cycle in which it isn't halted, which is the worst case;
- each glyph is a separate read, and screen codes come in bursts of 10 bytes;
- a sprite needs one pointer read and one 3-byte burst;
- each further byte of a burst takes 4 clocks, which has not been measured.

## Findings

| Clocks per read | Sprites | Glyphs fetched | Screen codes start | Bus load | Missed |
|---|---|---|---|---|---|
| 35 | 0 | in their own cycle | BA falls (cycle 11) | 84% | all 560 glyphs outside badlines |
| 35 | 0 or 8 | ahead | BA falls | 84-85% | none |
| 37 | 0 or 8 | ahead | BA falls | 89-90% | none |
| 38 | 0 or 8 | ahead | BA falls | 92% | most glyphs, and some CPU reads or sprites |
| 35 | 0 | ahead | cycle 13 | 84% | none |
| 35 | 0 | ahead | cycle 14 | 84% | a code and a glyph on every badline |

The buffer never holds more than 17 glyphs. Average load isn't the limit: the CPU's deadlines leave gaps, and above 37 clocks the gaps no longer fit enough glyph reads.

## Outcome

[The VIC fetch plan](../plans/vic-memory-fetches.md) fetches ahead. It has two margins to protect: 2 clocks per read, and 2 cycles between BA falling and the first burst of screen codes. The CPU may still be writing in those cycles, so the burst can't wait until it has stopped.
