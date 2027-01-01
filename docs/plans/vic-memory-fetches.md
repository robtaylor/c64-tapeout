# Plan: Give the VIC its own memory fetches

**Status:** Accepted (2027-01-01); tasks 1 to 3 are done. Blocks tapeout. Takes over task 5 of [memory-integration.md](memory-integration.md) and the VIC half of task 2 in [rom-flash-integration.md](rom-flash-integration.md).

## Goal

The C64 boots to BASIC and `READY.` is readable on the video output. Bitmaps, character sets in RAM and sprites work too, because they use the same fetches.

## The problem

The chip boots to BASIC, and the start-up message is in screen memory, but the text area shows noise. `c64_system.vhd` starts external reads only for the CPU (`psramCE` and `romCE`, both in `CYCLE_EXT0`). The VIC then samples whatever byte the CPU last read. Colour RAM and the registers are on the die, so colours are right.

The bring-up ROM test passes because its expected picture was built around this: it parks a known byte in the ROM read register. It checks sync, colours and the pixel path, not fetches.

## Constraint

The CPU and the VIC can't both read in one cycle. [The schedule spike](../spikes/vic-fetch-schedule.md) shows that a line has room if glyphs are fetched ahead. It leaves two margins: 2 clocks per read, and 2 cycles to start fetching screen codes after BA falls.

## Design

**The VIC works out what it needs next.** Only `video_vicII_656x.vhd` knows its mode, row, column and sprite state, and it exports just the current address. A module outside would have to copy those state machines. So a second address generator goes inside the VIC, next to the existing one, and puts out requests: address, kind and column.

**A new VHDL module, `vic_fetch`, queues the requests and holds the bytes.** It lives in `c64_system`, next to the VIC. It has to be VHDL because GHDL can't resolve Verilog modules there.

| Fetch | When it's read | Held in |
|---|---|---|
| Screen codes, 40 per badline | Bursts of 10 from the moment BA falls, between up to three CPU writes | 40 bytes |
| Glyph or bitmap bytes, 40 per line | From cycle 58 of the line before; on badlines, after their screen codes | 24 bytes |
| Sprite pointers and data | Around the sprite's own two cycles, with the CPU halted | 4 bytes |
| Idle byte at `$3FFF` or `$39FF` | Once per line | 1 byte |

That's about 550 flops of data plus control, next to about 6,200 in the chip now, and no SRAM macros. The VIC already keeps the line's codes in `charStore`, a shift register that can't be read at a chosen column. If the 40 bytes replace the code half of it, about 320 of those flops come back. The colour half stays.

**The controller gets a third port for the VIC.** It has its own latch, a 24-bit address, a device select, a length and a byte stream. Sharing the RAM port won't work: a CPU request would overwrite the address in the middle of a VIC burst. The VIC also needs bursts from both devices, because everything it reads at `$1000-$1FFF` comes from the character ROM.

**The sequencer in `c64_system` protects the CPU's deadline.** It knows the cycle phase, so it opens a window in which a VIC read may start. The controller's arbiter stays unaware of phase. While BA halts the CPU, `psramCE` and `romCE` must stop, because today they'd repeat the stalled read every cycle.

**One function defines the VIC's memory map.** `vic_region(addr)` in `c64_buslogic`, in the style of `cpu_rom_region`, returns character ROM, on-die low page or PSRAM. Today's `vicCharLoc` and the return muxes follow the current address, so they'd misroute a byte fetched ahead. `vic_fetch` replaces that path, including `lastVicDi`, which also supplies the CPU's open-bus value. Reads below `$0200` go to the on-die SRAM, which the CPU shares.

**A fetched byte is dropped when the prediction it was based on turns out wrong.** Each run of fetches keeps the state it assumed, and the VIC compares that with the live state:

- **Screen codes:** the screen memory address and the starting column.
- **Glyphs:** the character set or bitmap address, the bitmap and extended-colour bits, display or idle state, the row and the starting column. A text glyph also goes when its screen code is replaced.

This one rule covers register writes and badlines that are forced or cancelled. Writing `$D016` drops nothing, because it doesn't affect addresses.

## What gets less faithful

A real C64 reads each glyph about a cycle before drawing it. Here it's read up to a line early, so some tricks can show old graphics. We accept that for this chip (2027-01-01). It affects some demos and games, and no BASIC program. Each trick has an issue, and counts as unsupported until its test passes.

| Trick | Expected, from [the model](../spikes/vic-fetch-schedule.md) | Issue |
|---|---|---|
| Changing `$D018` or the graphics mode mid-line | Some glyphs late; exact if changed in the border, early enough | [#6](https://github.com/robtaylor/c64-tapeout/issues/6) |
| FLI, a forced badline on every line | Fits, without sprites | [#7](https://github.com/robtaylor/c64-tapeout/issues/7) |
| FLD, DMA delay and linecrunch | Not modelled | [#8](https://github.com/robtaylor/c64-tapeout/issues/8) |
| Rewriting a glyph or `$3FFF` just before it's drawn | Old byte shown | [#9](https://github.com/robtaylor/c64-tapeout/issues/9) |

Graphics outside bank 0 don't work either, because there is no CIA2 ([ADR 0001](../adr/0001-system-scope-and-clock.md)).

## Tasks, in order

1. **Failing test. Done (2026-12-31).** `make jacquard-test-ready` boots the real ROMs, reads the text off the last video frame by matching the character ROM, and requires the start-up message. It takes about 4 minutes and fails today.
2. **Fast test. Done (2027-01-01).** `make jacquard-test-fetches` shows text from the character ROM, text from RAM, a bitmap, extended-colour text and eight sprites, one per frame, and checks every pixel. The CPU runs from PSRAM and writes to it throughout. It takes about 30 seconds and fails today in every mode. On the same C64 RTL with memory that answers at once, all five modes match, so the expected pictures are right.
3. **VIC port and burst reads in `qspi_psram_ctrl`. Done (2027-01-01).** `make sim-qspi` measures 35 clocks between single reads and 4 for each further byte, as the spike assumed. Nothing uses the port yet. The PSRAM crosses pages in linear bursts up to 84 MHz and allows 3 µs per access; the longest burst, 31 bytes, takes 2.4 µs. The flash part isn't chosen, so its limits still need checking.
4. **Start window and `vic_region`.** Assert in simulation that every CPU read completes before its sample.
5. **Screen codes and glyphs.** The VIC's request generator and `vic_fetch`, for text, then bitmap and extended-colour modes. `make jacquard-test-ready` passes after this step.
6. **Sprites and the idle byte.**
7. **Close timing.** Run synthesis and `make librelane`, then both tests on the routed netlist. Add the fast test to CI.
8. **Records.** Amend ADR 0005, whose 2026-07-07 amendment calls the buffer optional, and ADR 0004's line-buffer note. Record there that graphics are read early, and what that costs. Remove the parked-byte trick from the bring-up ROM and the "fails until" note from the Makefile.

## Exit criteria

- `make jacquard-test-ready` passes on the routed netlist.
- The fast test passes in CI, with all of its modes.
- No CPU read misses its sample in any test.
- Timing passes at the corners that pass today.

## If it doesn't fit

1. **Flash continuous-read mode.** Drops the command byte, which saves 4 clocks per flash read. ADR 0005 rejected it because a sequential buffer would absorb that cost, but glyph reads aren't sequential, so the reason doesn't hold here. PSRAM reads stay as they are, so it helps ROM text and not RAM graphics.
2. **Character ROM in on-die SRAM** ([#10](https://github.com/robtaylor/c64-tapeout/issues/10)). Eight `sram512x8` macros, copied from flash at boot. There is room for them: [the macro spike](../spikes/onchip-sram-macro-count.md) routed 25 of them, but without DRC or LVS. The VIC could then read ROM glyphs in its own half cycle, so mid-line changes would be exact for ROM text, and slower reads would fit. RAM graphics would still be fetched ahead. Needs an ADR.
3. **CPU wait states.** Always work, but break the cycle-accuracy decision in [memory-integration.md](memory-integration.md).
