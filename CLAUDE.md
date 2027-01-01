# C64 Tapeout — GF180MCU via wafer.space

Commodore 64 subset tapeout: T65 CPU + VIC-II + hybrid memory (external QSPI PSRAM + on-die ZP/stack SRAM) + 1× CIA on GF180MCU 1×1 slot.

## Project memory discipline

This project uses the four-document discipline from
<https://robtaylor.github.io/claude-project-discipline/>. Four kinds of
project memory, each with a clear home and a clear lifecycle:

| Doc kind | Lives in | Lifetime | Answers |
|---|---|---|---|
| **Architecture Decision Record (ADR)** | `docs/adr/NNNN-*.md` | Forever; amended in place; never deleted | *Why* did we choose this? |
| **Plan** | `docs/plans/<topic>.md` | Long-lived; updated as work lands | *What's next, in what order?* |
| **Spike** | `docs/spikes/<topic>.md` | Forever, marked Resolved | *Did this idea work?* |
| **Handoff** | `docs/handoffs/<topic>-handoff.md` | Ephemeral — folded into the others, then deleted | *What's in flight right now?* |

The load-bearing rule: **information has exactly one home, and the
handoff is the only doc that gets deleted.**

### Where things go

| If you're about to write… | It belongs in… |
|---|---|
| "We chose X over Y because Z" | A new ADR |
| "What needs to happen next, in what order" | The relevant plan doc |
| "I want to validate <assumption> before committing" | A new spike |
| "Here's what's in flight right now" | A handoff |

## Build commands

```bash
nix develop            # Enter dev shell (LibreLane 3.0 + GHDL + cocotb)
make clone-pdk         # Fetch GF180MCU PDK
make sim               # cocotb RTL simulation
make librelane-synth   # LibreLane lint + synthesis only (what CI runs)
make librelane-pdn     # Fast PnR iteration (skip DRC/LVS)
make librelane         # Full signoff flow
make jacquard-build    # Build Jacquard's latest main in deps/jacquard
make jacquard-cosim    # Jacquard cosim of the layout in final/, CPU backend
make jacquard-test     # Bring-up ROM on that layout, checking the video frames
make jacquard-test-fetches # One graphics mode per frame, every pixel checked
make jacquard-test-synth # Bring-up ROM on a fresh synthesis of the RTL
make jacquard-test-ready # Boot to BASIC and read READY. off the video
make jacquard-ir       # Jacquard timing IR; needs jacquard-opensta, not used by cosim yet
```

## RTL source

The C64 core RTL lives in `rtl/` (copied from C64_MiSTer with minimal modifications):
- VHDL: T65 CPU, VIC-II, bus logic, 6510 wrapper, color palette
- Verilog: CIA 6526
- SystemVerilog: chip_top.sv, chip_core.sv (tapeout wrapper)

VHDL is synthesized via the GHDL-Yosys plugin (ghdl --synth → Yosys RTLIL).

## Key constraints

- Clock: single-domain, 32 MHz (C64 system clock). 32-state sequencer → ~8 MHz pixel, ~1 MHz CPU. See ADR 0001.
- Memory (hybrid, ADR 0004): bulk 64 KB in external QSPI PSRAM via `qspi_psram_ctrl`; on-die 5V ZP/stack SRAM ($0000–$01FF) = 2× `gf180mcu_fd_ip_sram__sram256x8m8wm1`; color RAM stays flops; KERNAL/BASIC/CHARGEN ROMs in external QSPI flash on the shared bus (ADR 0005, `0xEB` QPI read on CSN1, image built by `scripts/build_flash_image.py`). c64_system fires early PSRAM and ROM triggers at the start of each period so the ~500 ns quad reads close before the CPU sample.
- PDK: gf180mcu_fd_sc_mcu9t5v0 (9-track 5V). Must export STD_CELL_LIBRARY before LibreLane.
- Slot: 1×1 (3932×5122 µm die).

## Reference

- `~/Code/Apitronix/test-tapeout-1` — Hazard3 tapeout (crib for flow/infra)
- `~/Code/Retro/C64_MiSTer` — source RTL (FPGA64 by Peter Wendrich)
