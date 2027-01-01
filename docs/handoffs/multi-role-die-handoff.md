# Handoff: one die that acts as each C64 chip

**Branch:** `spike/multi-role-die`, in the worktree `c64-tapeout-wt/multi-role-die`. Both were created by Claude for this work.

**Next:** a trial layout of the die, in its own PR.

## What's being tried

Rob's idea (2027-01-01): one die whose strap pins choose its role, so that a board of them makes a realistic C64. With parallel buses the VIC gets its half of every cycle, so the fetch-ahead plan (`docs/plans/vic-memory-fetches.md`, tasks 4 to 8) would not be needed. **Those tasks are paused** until the spike has an answer. Rob approved the spike ("yeah. lets do it!"). Nothing about the tapeout itself is decided.

## Approach

1. `spike/multi_role/role_die.sv`: the die. Input `role`, and 40 pins as `p_in`, `p_out`, `p_oe`. No pad ring yet.
2. `spike/multi_role/role_board.sv`: five dies (CPU, VIC, CIA1, CIA2, PLA), eight 8Kx8 RAM blocks, colour RAM, ROMs as logic, I/O decoding, and shared buses resolved with muxes.
3. Check it in Verilator first (seconds), then synthesize die and board separately to gf180 cells with Yosys, join the netlists, and run Jacquard `cosim --backend cpu`.
4. Tests: `scripts/check_fetch_frames.py` (five graphics modes, every pixel), then `scripts/check_ready_screen.py` (BASIC).

## Facts already checked

- Jacquard flattens hierarchy, so one die netlist can be instantiated several times. Its RAM model is at most 8192 deep and 32 bits wide. `sram_init` only works with a single RAM, so ROMs are logic for now. The netlist can't contain operators or parameters: synthesize the board too.
- Raster sinks take up to 8 data nets. Plan: put a sticky bus-conflict flag in bit 4, so a conflict makes every frame comparison fail.
- Timing in `c64_system.vhd`, 32 states at 32 MHz: phi is high in states 16-31; `enableVic` is high in 15 and 31; `enablePixel` in 3, 7, 11, ... 31; `enableCpu` in 31; VIC/CIA register write and `phi2_n` in 29; CIA `phi2_p` in 0.
- The VIC die makes phi2 from the dot clock. The other dies are clocked by it.
- CIA2's port A bits 0 and 1, inverted, give the VIC's bank.
- Ideal-memory bench: `/tmp/claude/ideal/` (`sim.cpp`, `cmp.py`) runs Verilated `c64_system` and compares frames with `check_fetch_frames.expected`. Scratch only; rewrite it if it's gone.
- A new worktree needs `ln -s <main checkout>/gf180mcu gf180mcu` (remove it before committing) and `JACQUARD_BIN=<main checkout>/deps/jacquard/target/release/jacquard`. Never run two `make` targets that build `build/c64_system_synth.v` at once.

## Pin map

| Pin | CPU | VIC | CIA | PLA |
|---|---|---|---|---|
| 0-7 | D0-7 | D0-7 | D0-7 | |
| 8-23 | A0-15 | 8-13 A0-5 then A8-13, 14-19 A6-11, 20 RAS#, 21 CAS# | 8-11 RS0-3, 12-19 PA0-7 | 12-14 VA12-14, 20-23 A12-15 |
| 24 | R/W out | R/W in | R/W in | R/W in |
| 25 | PHI2 in | PHI2 out | PHI2 in | |
| 26 | IRQ# in | IRQ# out | IRQ# out | |
| 27 | AEC in | AEC out | | AEC in |
| 28 | RDY in | BA out | | |
| 29 | NMI# in | CS# in | CS# in | |
| 30-37 | 30-35 P0-5 | 30-33 D8-11, 34-37 colour | PB0-7 | 30-32 LORAM, HIRAM, CHAREN; 33-37 CASRAM#, BASIC#, KERNAL#, CHAROM#, IO# |
| 38, 39 | | HSYNC, VSYNC | TOD, FLAG# | |

## State

Done; results are in `docs/spikes/multi-role-die.md`.

Rob wants to plug the dies into a real C64 through 40-pin adapters with jumpers. Claude advised one adapter per socket, because the power pins differ and the VIC socket can have 12 V on pin 13.

### RAS#, CAS# and real bus timing

Done; the spike doc has the results. Delay parameters are on `role_board` (`check_rtl.py TEST NAME=STEPS`), and `sweep_delays.py` derives chip corners from the cell counts in `role_die.sv`.

- Delay cells count as zero in simulation, so `role_board.sv` adds their delay. Moving that into `delay_cells` would need a simulation clock inside the die.
- The CPU's hold uses 26 chains, 728 cells. One late clock for its output flops might replace them (not tried).
- Pad delays come from the GF180 library. The logic between them is estimated from the single-chip layout until this die has one. Its SDC must set a real `OUTPUT_CAP_LOAD`: the default is 0.07 pF, in the single-chip design and the wafer.space template alike.

### Later

- CIA: CNT, SP and PC# on pins, and short FLAG# pulses. VIC: luminance and chrominance, a reset of its own. CPU: PHI2 output and two-way port pins.
- `docs/reference/victiming.pdf` (Linus Akesson's chart, cycle by cycle) is a checklist for the VIC core: fetches, borders, sprite crunch. The VIC die shots on `reference/die-shots` could show how the original delays RAS# and CAS#.
- Kawari is GPLv3: use it for timing facts only, and don't copy its code.
- Whether this replaces the single-chip design needs an ADR once Rob confirms it.

## Separate, still open

- Issues #6 to #11 on GitHub. #11 (PSRAM and flash reset commands) is a pre-tapeout bug in the QSPI design. #6 to #9 would become moot with parallel buses.
