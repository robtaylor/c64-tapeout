# Spike: Can one die act as each of the C64's chips?

**Status:** Resolved (2027-01-01): yes, in simulation. Five copies of one die, wired as CPU, VIC, two CIAs and PLA, work as a C64 in simulation. Nothing has been laid out.

## Question

Could one die, with strap pins that choose its role, make a realistic C64 when several are wired together? And can Jacquard simulate the copies as one system?

## Why this is in question

The single-chip design keeps RAM and ROM on a serial bus that is too slow for the VIC's half of each cycle, so it needs [early fetches](../plans/vic-memory-fetches.md), and some tricks then show wrong graphics. Separate chips have the pins for parallel buses. They also need to agree on timing and take turns driving shared wires, which our RTL has never had to do.

## Approach

Everything is in `spike/multi_role/`.

- `role_die.sv` is the die: two role straps, a clock, a reset and 40 two-way pins. Every copy contains all four circuits. The pin table is in its header.
- `role_board.sv` is the board: five dies, the RAM behind its multiplexers and the PLA, colour RAM, the ROMs, address decoding and CIA2's choice of VIC bank. Every chip has a delay, in steps of 7.93 ns. Shared wires become muxes. A flag goes up for good if the RAM's or colour RAM's timing limits are broken, two chips drive a bus together, or a bus changes just as a chip samples it. It makes every frame check fail.
- Each die runs only on the clock that its socket in a C64 has. The VIC gets the dot clock, eight to a cycle, and makes PHI2 from it. The CPU and the CIAs run on PHI2. The board's own clock, 16 times the dot clock, only steps the delays.
- The die is synthesized once, to GF180 cells, and instantiated five times. Jacquard flattens the result.

To repeat it, in the nix shell, with `TEST` as `fetches` or `ready`:

```bash
bash spike/multi_role/build.sh
python3 spike/multi_role/check_cia.py
python3 spike/multi_role/check_rtl.py TEST
python3 spike/multi_role/sweep_delays.py
bash spike/multi_role/synth.sh die PDK_ROOT
bash spike/multi_role/synth.sh board PDK_ROOT build/role/TEST
python3 spike/multi_role/check_cosim.py TEST JACQUARD
```

CI runs the CIA check, the RTL `fetches` test and the die's synthesis. The sweep and the gate-level runs are manual.

## Findings

| Test | RTL (Verilator) | Gates (Jacquard, CPU backend) |
|---|---|---|
| Five graphics modes, every pixel | pass, 10 s with the build | pass, about 3 min |
| Boot to BASIC and read `READY.` | pass, 40 s | pass, about 30 min |

- **The VIC needs no early fetches.** It reads memory in its own half of each cycle, as on a real C64, with the RTL it has today.
- **No die needs a fast clock.** The 32 steps per cycle came from the FPGA version of the cores, and the 64 MHz clock was for the serial memories. The CPU and VIC cores run unchanged at the original chips' rates.
- **The CIA was rewritten to use PHI2 alone.** The original takes two steps as PHI2 falls, on separate edges of a faster clock: the bus access, then the timers. `mos6526_phi2.v` takes both on one edge. `check_cia.py` runs the two side by side on random traffic, and they agree on every read and every output pin over 40 million cycles. The check catches five deliberate faults, and an earlier version whose timers ran a cycle late.
- **The new CIA differs in three ways.** It only does the "old" 6526, not the 8521. It samples FLAG# and TOD once per cycle, so it can miss a shorter pulse. Reset clears its timers' pipelines, which the original leaves running.
- **An earlier version** gave every die a 32 MHz clock and had it find its place from PHI2. It passed the same tests.
- **RAM timing works, with delays at the right edges.** See [RAS#, CAS# and the RAM](#ras-cas-and-the-ram).
- **Jacquard needed no changes.** It follows the dot clock and PHI2 as clocks made inside the design. It can't trace a clock through the gates that choose a pin's role, but the board's delays put a flop after them. It also rejects wiring loops that a role blocks, and one had to be broken.
- **The die is small:** about 10,000 cells and 0.39 mm² from a quick synthesis, against a 12.9 mm² core. That excludes the colour RAM, which moves to the board.
- **The pins fit, for this reduced set:** 40 two-way signals, two straps, a clock and a reset. The slot has 40 two-way and 12 input pads, so every two-way pad is used. Left out are the CIA's CNT, SP and PC#, the VIC's light pen, and the PLA's GAME# and EXROM#. Those roles have spare pins for them.

## What this doesn't show

- **Exact board timing.** Delays are whole steps of 7.93 ns, one fixed value per chip. The sweep below varies them. The RAM's limits come from its datasheet. The ROM and colour RAM access times, the multiplexer and decoder delays, the delay of the logic inside each die, and when the ROMs start to drive, are estimates. Setup times at the dies aren't checked.
- **Delays at gate level.** Jacquard's run has the board's delays, but the delay cells inside the die count as zero, so the board adds theirs too. Layout will change them.
- **Plugging into a real C64.** That needs analogue video and the colour clock. This board has digital video. See [below](#follow-on-sockets-in-a-real-c64).
- **Sound.** There is no SID. Its filters are analogue, so a digital version would need an external DAC.
- **The CPU's port pins.** They only drive. Their pull-ups and the cassette switch are constants inside the die, and a real board would need them outside.
- **More software.** Only these two programs have run. FLI, mid-line changes, NMI, the CIAs' time-of-day clocks and the VIC's other banks are untested. The keyboard isn't connected.
- **ROM as a chip.** The ROMs are logic in the board netlist, because Jacquard can only preload a design's RAM if it has a single one.

## What native support in Jacquard would add

Flattening covers chips whose clocks all come from one source, as in a C64. These look like new features:

- following a clock through gates whose other inputs are constant, such as a role strap ([#347](https://github.com/gpu-eda/Jacquard/issues/347));
- pad and board delays on the wires between chips;
- checks for bus conflicts that don't have to be built into the board netlist;
- preloading more than one RAM or ROM.

## Follow-on: sockets in a real C64

Rob's proposal (2027-01-01): put the wafer.space chip-on-board module on an adapter with a 40-pin DIP footprint, choose the role with jumpers, and plug it into a real C64. Checked so far:

- **Size:** the run 2 1x1 module is 14 x 16 mm with a 70-pin connector. All 56 signal pads have their own net on its PCB.
- **Input levels:** the pads take TTL levels at 5 V. The library's table gives 0.8 V and 2.0 V. In ngspice, `in_c` and `bi_24t` switch at 1.40 to 1.48 V, and `in_s`, or `bi_24t` with `CS` high, at 1.67 to 1.75 V rising and 1.18 to 1.26 V falling. That covers three cases: typical at 5.0 V and 25 C, slow at 4.75 V and 0 C, fast at 5.25 V and 70 C. The pad's decoupling capacitors were left out because their model didn't load.
- **Signals:** the 6510 and the CIA each have 38. The VIC has 35 and two analogue outputs.

| Role | Socket | +5 V | Ground | Clock at the socket |
|---|---|---|---|---|
| CPU | 40-pin | 6 | 21 | PHI0, about 1 MHz |
| VIC | 40-pin | 40 | 20 | dot clock and colour clock |
| CIA | 40-pin | 20 | 1 | PHI2, about 1 MHz |
| PLA, SID | 28-pin | | | not checked |

Pin 13 of the VIC socket carries +12 V on boards made for the 6567 or 6569. It must never reach the die.

What the die would need:

- **VIC:** a reset of its own (the socket has none), and luminance and chrominance outputs.
- **CPU:** PHI2 output, and port pins that can be inputs.
- **CIA:** CNT, SP and PC# on pins, and a way to catch short FLAG# pulses.
- **Colour.** The colour signal needs the colour clock that the socket supplies.

## RAS#, CAS# and the RAM

The VIC times the RAM for every half cycle, the CPU's included. Its edges come from both edges of the dot clock. Times are from PHI2 changing:

| Event | This die | Kawari, estimated |
|---|---|---|
| RAS# rises | 0 | 21 ns |
| CAS# rises | 0 | 14 ns |
| AEC changes | 14 to 46 ns (delay cells) | not checked |
| Row address out | 63 ns, pins on 10 to 30 ns later (delay cells) | not checked |
| RAS# falls | 127 ns | 160 ns |
| Column address out | 190 ns | 190 ns |
| CAS# falls | 254 ns | 240 ns |

The last column is estimated from the source of [Kawari](https://github.com/randyrossi/vicii-kawari), which replaces the VIC in real C64s. No datasheet timing for the original was found.

The RAM model is a 4164 of the slowest grade in the Fairchild F4164 datasheet, 200 ns. It gives wrong data until the access time has passed and checks eleven limits. CAS# reaches it through the PLA, whose delay of about 25 ns gives the CPU's address multiplexers time to switch ([The C64 PLA Dissected](https://skoe.de/docs/c64-dissected/pla/c64_pla_dissected_a4ds.pdf)).

What the model showed:

- **AEC must change after CAS# rises.** Otherwise the PLA takes the end of one access for the start of another. Twelve delay cells do it. With 8 ns instead of 24, the model catches two chips driving the data bus.
- **The VIC must wait before it drives the address.** On a slow chip, AEC is late enough that the CPU is still on the bus at 63 ns. Eight more delay cells hold the VIC's pins off a little longer.
- **The CPU must hold its outputs at least 24 ns after PHI2 falls.** The colour RAM's write pulse only ends after CAS# has risen and passed through the PLA. The die has 28 delay cells on each of those outputs, for 34 to 106 ns. They also make the CPU start driving write data late, after the RAM has let go.
- **CAS# needs no delay of its own.** An earlier version delayed its rising edge, as Kawari does. That made slow chips fail, because it also stretched the colour RAM's write. The pads' own delay holds the RAM's data long enough.
- **The VIC's register address shares its low address pins**, so it has to be caught before CAS# falls.

`sweep_delays.py` runs the graphics test on fast, typical and slow chips, and with a fast VIC beside slow others and the reverse, each with PLA delays of 24 and 32 ns. All 18 pass, and six bad settings are all caught. Each kind of hold check was also seen to fire on a deliberate fault.

**Pad delays** come from the GF180 library, for an input pad and an output pad together, driving 50 to 100 pF (its tables stop at 53 pF, so the higher figure is extrapolated):

| Chip | Both pads | With logic between, worst path |
|---|---|---|
| fast, -40 C, 5.5 V | 3 to 6 ns | about 8 ns |
| typical, 25 C, 5 V | 4 to 7 ns | about 12 ns |
| slow, 125 C, 4.5 V | 7 to 10 ns | about 21 ns |

The last column adds the clock tree and logic of the slowest output path in the single-chip design's July 2026 layout: 5, 7 and 12 ns. This die is smaller and its outputs have less logic, but the real figure needs its own layout. The sweep tries totals on both sides of these: 8 ns for every chip, and 8, 16 and 32 ns for fast, typical and slow. wafer.space's [project template](https://github.com/wafer-space/gf180mcu-project-template) has no pad timings of its own and uses the same library.

**The PLA's speed matters.** With a 16 ns PLA, the CPU's column address reaches the RAM too late, even with typical chips, so a fast modern PLA replacement in the board could be a problem. With a 40 ns PLA, typical and slow chips pass but fast ones fail.
