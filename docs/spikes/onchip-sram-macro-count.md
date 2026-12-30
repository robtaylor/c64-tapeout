# Spike: How many 512×8 SRAM macros does the 1×1 slot take?

**Status:** Resolved (2026-07-31). At least 25 `sram512x8` macros place and route next to the two ZP/stack macros. DRC and LVS have not been run.

## Question

Moving CHARGEN, and perhaps some ROM, from external flash to on-die SRAM would give the VIC clean character fetches. Can the floorplan, power grid and router cope with that many macros?

## Why this is in question

Area is not the limit: 25 macros take 41% of the core. Phase 1 already struggled with 8 to 16 macros, and ADR 0004 and ADR 0005 both rejected larger on-die arrays partly on macro count.

## Approach

`src/rom_probe_sram.sv` instantiates N macros on the live memory bus and XORs their outputs into the heartbeat pad, so synthesis can't remove them. It has no useful function. Run `make librelane-pdn`, which skips DRC, LVS and fill.

The code is on the `spike/onchip-sram-macro-count` branch, not on `main`.

| N | Holds |
|---|---|
| 1 | colour RAM |
| 9 | colour RAM + CHARGEN (4 KB) |
| 17 | colour RAM + 8 KB |
| 25 | colour RAM + KERNAL + CHARGEN (12 KB) |

## Findings

- **2026-07-30, 25 macros spread out in a 6-wide grid: failed.** Detailed placement stopped with DPL-0036. After the 10 µm halos, the 28 µm channels were too narrow for a legal cell row.
- **2026-07-31, 25 macros in a 5×5 block with about 20 µm channels: routed.** The halos meet, so no cells are trapped between macros, and the logic keeps one contiguous area.

| Result, 31 July | |
|---|---|
| Macros | 27 (25 probe + 2 ZP/stack), 5.53 mm² of a 12.90 mm² core |
| Core utilisation | 59% |
| Routing DRC, antenna, power-grid and hold violations | 0 |
| Setup, typical corner | 1 violation, -11.3 ns worst |
| Setup, slow corner | 63 to 70 violations, -28.4 ns worst |

- The typical-corner violation runs from a probe macro through the XOR tree to the heartbeat pad. It comes from the probe, not from the C64 logic.
- In the slow corner at nominal parasitics, 1 of the 67 violations is that path. The others are 34 from the reset pad to flops, 30 between registers and 2 from registers to pads. We have no run without the probe to compare against, so its effect on those paths is unknown.

## Outcome

Macro count does not rule out colour RAM plus 12 KB on-die. Still open:

- DRC and LVS. ADR 0004 expects KLayout wide-metal trouble with this many macros.
- Timing with a real read mux instead of the XOR tree.
- How the SRAM gets loaded. It is volatile, so it needs a copy from flash at boot.
- All 20 KB of ROM (40 macros), which was not tried.

Using this would change ADR 0005, so it needs an amendment or a new ADR first.
