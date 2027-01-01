MAKEFILE_DIR := $(shell dirname $(realpath $(firstword $(MAKEFILE_LIST))))

TOP = chip_top

# macOS local-signoff fixes:
#  (1) open_pdks gf180mcuD KLayout decks call Linux-only `pmap` for a memory
#      log line — nil.strip crashes KLayout.DRC/.Antenna/.Density and LVS on
#      Darwin. Prepend a committed shim. Linux/CI has a real pmap and must
#      not have it shadowed. See tools/pmap-shim/pmap.
#  (2) KLayout 0.30.x parallel DRC crashes (std::bad_cast) on the macOS
#      build for large designs — KLayout #2339. Layer a serial overlay LAST
#      on Darwin ONLY; Linux/CI keeps workers: max.
ifeq ($(shell uname -s),Darwin)
export PATH := $(MAKEFILE_DIR)/tools/pmap-shim:$(PATH)
KLAYOUT_SERIAL_OVERLAY := librelane/klayout_serial_macos.yaml
endif

PDK_ROOT ?= $(MAKEFILE_DIR)/gf180mcu
PDK ?= gf180mcuD
PDK_TAG ?= 1.8.0

# Standard-cell library: 9T 5V. Must be exported BEFORE LibreLane loads
# the PDK config.tcl (same gotcha as test-tapeout-1).
export STD_CELL_LIBRARY ?= gf180mcu_fd_sc_mcu9t5v0

SLOT ?= 1x1

# GHDL pre-synthesis output. Defined up here because make expands a rule's
# prerequisites when it reads the rule, and the librelane targets need this.
GHDL ?= ghdl
GHDL_WORK = build/ghdl_work
GHDL_VERILOG = build/c64_system_synth.v

.DEFAULT_GOAL := help

help: ## Show this help message
	@echo 'Usage: make [target]'
	@echo ''
	@echo 'Available targets:'
	@grep -E '^[a-zA-Z_-]+:.*?## .*$$' $(MAKEFILE_LIST) | awk 'BEGIN {FS = ":.*?## "}; {printf "  %-20s %s\n", $$1, $$2}'
.PHONY: help

all: librelane ## Build the project (runs LibreLane)
.PHONY: all

clone-pdk: ## Clone the GF180MCU PDK repository
	rm -rf $(MAKEFILE_DIR)/gf180mcu
	git clone https://github.com/wafer-space/gf180mcu.git $(MAKEFILE_DIR)/gf180mcu --depth 1 --branch ${PDK_TAG}
.PHONY: clone-pdk

librelane: $(GHDL_VERILOG) ## Run full LibreLane flow incl. signoff
	librelane librelane/slots/slot_${SLOT}.yaml librelane/config.yaml $(KLAYOUT_SERIAL_OVERLAY) --save-views-to $(MAKEFILE_DIR)/final --pdk ${PDK} --pdk-root ${PDK_ROOT} --manual-pdk
.PHONY: librelane

LIBRELANE_ITER_SKIPS = \
	--skip OpenROAD.FillInsertion \
	--skip Checker.YosysUnmappedCells \
	--skip KLayout.Antenna --skip Checker.KLayoutAntenna \
	--skip KLayout.DRC --skip Checker.KLayoutDRC \
	--skip KLayout.Density --skip Checker.KLayoutDensity \
	--skip KLayout.Filler \
	--skip KLayout.SealRing \
	--skip KLayout.XOR --skip Checker.XOR \
	--skip Magic.DRC --skip Checker.MagicDRC \
	--skip Magic.SpiceExtraction \
	--skip Netgen.LVS --skip Checker.LVS

librelane-pdn: $(GHDL_VERILOG) ## Run LibreLane through PnR/STA/IR-drop, skip GDS signoff (fast iteration)
	librelane librelane/slots/slot_${SLOT}.yaml librelane/config.yaml $(KLAYOUT_SERIAL_OVERLAY) --save-views-to $(MAKEFILE_DIR)/final --pdk ${PDK} --pdk-root ${PDK_ROOT} --manual-pdk $(LIBRELANE_ITER_SKIPS)
.PHONY: librelane-pdn

# Kept out of final/, which holds the layout.
SYNTH_VIEWS := build/synth

librelane-synth: $(GHDL_VERILOG) ## Run LibreLane lint, synthesis and config checks only (no PnR)
	librelane librelane/slots/slot_${SLOT}.yaml librelane/config.yaml --save-views-to $(MAKEFILE_DIR)/$(SYNTH_VIEWS) --pdk ${PDK} --pdk-root ${PDK_ROOT} --manual-pdk --to OpenROAD.CheckMacroInstances
.PHONY: librelane-synth

librelane-openroad: ## Open the last run in OpenROAD
	librelane librelane/slots/slot_${SLOT}.yaml librelane/config.yaml --pdk ${PDK} --pdk-root ${PDK_ROOT} --manual-pdk --last-run --flow OpenInOpenROAD
.PHONY: librelane-openroad

librelane-klayout: ## Open the last run in KLayout
	librelane librelane/slots/slot_${SLOT}.yaml librelane/config.yaml --pdk ${PDK} --pdk-root ${PDK_ROOT} --manual-pdk --last-run --flow OpenInKLayout
.PHONY: librelane-klayout

# ----------------------------------------------------------------------------
# GHDL + Yosys synthesis test (no PDK required)
# ----------------------------------------------------------------------------
$(GHDL_WORK):
	mkdir -p $@

$(GHDL_VERILOG): $(wildcard rtl/*.vhd rtl/t65/*.vhd) vhdl.f | $(GHDL_WORK)
	@while IFS= read -r f; do \
		case "$$f" in \#*|"") continue;; esac; \
		echo "GHDL-a: $$f"; \
		$(GHDL) -a --std=08 -fsynopsys --workdir=$(GHDL_WORK) "$$f" || exit 1; \
	done < vhdl.f
	$(GHDL) --synth --std=08 -fsynopsys --workdir=$(GHDL_WORK) --out=verilog c64_system 2>build/ghdl_warnings.txt > $@.tmp || { cat build/ghdl_warnings.txt >&2; exit 1; }
	# Rename SystemVerilog reserved words emitted as identifiers by GHDL.
	# T65 uses `break` as a VHDL signal name; Icarus rejects it (Yosys is fine).
	# The `do` ports are escaped as `\do ` by newer GHDL, but not by 5.1.1.
	perl -pe 's/\bbreak\b/break_sig/g; s/(?<!\\)\bdo\b/\\do /g' $@.tmp > $@
	rm -f $@.tmp
	@echo "GHDL synth: $$(wc -l < $@) lines of Verilog"

# Python that runs the cocotb benches. In the nix dev shell, which has its own
# cocotb, use COCOTB_PYTHON=python3.
COCOTB_PYTHON ?= uv run --with "cocotb>=2.0" python

sim-smoke: $(GHDL_VERILOG) ## Run cocotb smoke test on chip_core (Verilator)
	cd cocotb && SIM=verilator $(COCOTB_PYTHON) chip_core_tb.py
.PHONY: sim-smoke

sim-qspi: ## Run cocotb test on the standalone qspi_psram_ctrl (Verilator)
	cd cocotb && SIM=verilator $(COCOTB_PYTHON) qspi_psram_tb.py
.PHONY: sim-qspi

synth-test: $(GHDL_VERILOG) ## Synthesize design with Yosys (no PDK, generic cells)
	yosys -p " \
		read_verilog $(GHDL_VERILOG); \
		read_verilog -sv rtl/mos6526.v; \
		read_verilog -sv ip/pulp/spi_master_clkgen.sv; \
		read_verilog -sv ip/pulp/spi_master_tx.sv; \
		read_verilog -sv ip/pulp/spi_master_rx.sv; \
		read_verilog -sv ip/pulp/spi_master_controller.sv; \
		read_verilog -sv rtl/qspi_psram_ctrl.sv; \
		read_verilog -sv src/zpstack_sram.sv; \
		read_verilog -sv src/chip_core.sv; \
		hierarchy -top chip_core -chparam NUM_INPUT_PADS 12 -chparam NUM_BIDIR_PADS 40 -chparam NUM_ANALOG_PADS 2; \
		synth -top chip_core -flatten; \
		stat; \
	" > build/synth_test.log 2>&1; rc=$$?; tail -30 build/synth_test.log; exit $$rc
.PHONY: synth-test

sim: ## Run RTL simulation with cocotb
	cd cocotb; PDK_ROOT=${PDK_ROOT} PDK=${PDK} SLOT=${SLOT} python3 chip_top_tb.py
.PHONY: sim

sim-gl: ## Run gate-level simulation with cocotb
	cd cocotb; GL=1 PDK_ROOT=${PDK_ROOT} PDK=${PDK} SLOT=${SLOT} python3 chip_top_tb.py
.PHONY: sim-gl

sim-view: ## View simulation waveforms in GTKWave
	gtkwave cocotb/sim_build/chip_top.fst
.PHONY: sim-view

# ----------------------------------------------------------------------------
# Jacquard post-PnR simulation
# ----------------------------------------------------------------------------

# A plain clone of Jacquard's main (`make jacquard-build`), because no release
# has `cosim --backend cpu` yet. Set JACQUARD_BIN to use another build.
JACQUARD_REPO      ?= https://github.com/gpu-eda/Jacquard.git
# JACQUARD_REV picks another commit.
JACQUARD_REV       ?= origin/main
JACQUARD_DIR       := deps/jacquard
JACQUARD_BIN       ?= $(JACQUARD_DIR)/target/release/jacquard
OPENSTA_TO_IR_BIN  ?= $(JACQUARD_DIR)/crates/opensta-to-ir/target/release/opensta-to-ir
OPENSTA_BIN        ?= $(JACQUARD_DIR)/vendor/opensta/build/sta

# cpu needs no GPU and is about 25x faster than Metal on this design. For gpu,
# also build with JACQUARD_FEATURES=metal (or cuda, hip).
JACQUARD_BACKEND   ?= cpu
JACQUARD_FEATURES  ?=

JACQUARD_CORNER    ?= nom_tt_025C_5v00
LIBERTY_CORNER     := $(subst nom_,,$(JACQUARD_CORNER))
JACQUARD_TOP       ?= chip_top
JACQUARD_OUT       := build/jacquard
COSIM_CONFIG       ?= cocotb/sim_config.json
COSIM_MAX_EDGES    ?= 5000000
COSIM_PERF_JSON    ?= $(JACQUARD_OUT)/cosim_perf.json
# GPU backend only: the cpu backend ignores it.
# Split the AIG into pipeline stages at this combinational level so the
# partitioner can map the design onto GPU blocks. Without it, one register's
# fan-in cone overflows a block and cosim panics ("A single endpoint still
# cannot map"). 40 is the coarsest cut that maps this netlist (the cone fills a
# block around level 40-50); lower it if a future P&R run panics here again.
COSIM_LEVEL_SPLIT  ?= 40

NETLIST            ?= final/pnl/chip_top.pnl.v
SDF                := final/sdf/$(JACQUARD_CORNER)/chip_top__$(JACQUARD_CORNER).sdf
LIBERTY            := gf180mcu/$(PDK)/libs.ref/gf180mcu_fd_sc_mcu9t5v0/lib/gf180mcu_fd_sc_mcu9t5v0__$(LIBERTY_CORNER).lib
TIMING_IR          := $(JACQUARD_OUT)/chip_top__$(JACQUARD_CORNER).jtir

$(JACQUARD_OUT):
	mkdir -p $@

jacquard-rev: ## Print the commit that jacquard-build would use
	@case "$(JACQUARD_REV)" in \
	    origin/*) git ls-remote $(JACQUARD_REPO) refs/heads/$(JACQUARD_REV:origin/%=%) | cut -f1 ;; \
	    *) echo "$(JACQUARD_REV)" ;; \
	esac
.PHONY: jacquard-rev

# Only the 9-track cell models are fetched, so this build suits this chip only.
jacquard-build: ## Fetch Jacquard's latest main and build it (needs Rust)
	test -d $(JACQUARD_DIR)/.git || git clone $(JACQUARD_REPO) $(JACQUARD_DIR)
	git -C $(JACQUARD_DIR) fetch origin
	git -C $(JACQUARD_DIR) checkout --detach $(JACQUARD_REV)
	git -C $(JACQUARD_DIR) submodule update --init --depth 1 \
	    vendor/eda-infra-rs vendor/gf180mcu_fd_sc_mcu9t5v0
	cd $(JACQUARD_DIR) && cargo build --release --features "$(JACQUARD_FEATURES)" --bin jacquard
.PHONY: jacquard-build

jacquard-opensta: ## Build the timing IR tools: OpenSTA and opensta-to-ir
	cd $(JACQUARD_DIR) && git submodule update --init vendor/opensta
	$(JACQUARD_DIR)/scripts/build-opensta.sh
	cd $(JACQUARD_DIR)/crates/opensta-to-ir && cargo build --release
.PHONY: jacquard-opensta

$(TIMING_IR): $(OPENSTA_TO_IR_BIN) $(OPENSTA_BIN) $(NETLIST) $(SDF) $(LIBERTY) | $(JACQUARD_OUT)
	$(OPENSTA_TO_IR_BIN) \
	    --opensta-bin $(OPENSTA_BIN) \
	    --liberty $(LIBERTY_CORNER)=$(LIBERTY) \
	    --verilog $(NETLIST) \
	    --sdf $(SDF) \
	    --top chip_top \
	    --output $@

jacquard-ir: $(TIMING_IR) ## Build timing IR (Liberty+SDF+netlist), not used by cosim yet
.PHONY: jacquard-ir

# The part of the cosim command that every run shares.
JACQUARD_COSIM = $(JACQUARD_BIN) cosim $(NETLIST) \
	    --backend $(JACQUARD_BACKEND) \
	    --top-module $(JACQUARD_TOP) \
	    --cell-library tools/jacquard_cell_lib/sram_shim.v \
	    --level-split $(COSIM_LEVEL_SPLIT)

jacquard-cosim: | $(JACQUARD_OUT) ## Boot the real ROMs on NETLIST
	$(JACQUARD_COSIM) \
	    --config $(COSIM_CONFIG) \
	    --cosim-perf-json $(COSIM_PERF_JSON) \
	    --max-clock-edges $(COSIM_MAX_EDGES)
.PHONY: jacquard-cosim

# Runs the bring-up ROM and checks its video frames, because cosim itself passes
# whatever the chip draws. A frame is 2.5M edges; 8M edges gives two whole ones.
BRINGUP_EDGES      ?= 8000000

jacquard-test: ## Run the bring-up ROM on NETLIST and check its video frames
	python3 scripts/check_bringup_frames.py --config $(COSIM_CONFIG) \
	    --out-dir $(JACQUARD_OUT)/bringup -- \
	    $(JACQUARD_COSIM) --max-clock-edges $(BRINGUP_EDGES)
.PHONY: jacquard-test

# Boots the real ROMs and reads the prompt off the last video frame, so it needs
# working VIC fetches. Fails until docs/plans/vic-memory-fetches.md is done.
READY_EDGES        ?= 281800000

jacquard-test-ready: ## Boot NETLIST to BASIC and check that READY. is readable on the video
	python3 scripts/check_ready_screen.py --config $(COSIM_CONFIG) \
	    --out-dir $(JACQUARD_OUT)/ready -- \
	    $(JACQUARD_COSIM) --max-clock-edges $(READY_EDGES)
.PHONY: jacquard-test-ready

# Shows one graphics mode per frame and checks every pixel. The program needs six
# frames to fill memory and five for the modes. Fails until the same plan is done.
FETCH_EDGES        ?= 29000000

jacquard-test-fetches: ## Check text, bitmap and sprite fetches in NETLIST's video frames
	python3 scripts/check_fetch_frames.py --config $(COSIM_CONFIG) \
	    --out-dir $(JACQUARD_OUT)/fetches -- \
	    $(JACQUARD_COSIM) --max-clock-edges $(FETCH_EDGES)
.PHONY: jacquard-test-fetches

jacquard-test-synth: librelane-synth ## Synthesize the current RTL, then run jacquard-test on it
	$(MAKE) jacquard-test NETLIST=$(SYNTH_VIEWS)/nl/chip_top.nl.v
.PHONY: jacquard-test-synth

render-image: ## Render chip layout as PNG
	mkdir -p img/
	PDK_ROOT=${PDK_ROOT} PDK=${PDK} python3 scripts/lay2img.py final/gds/${TOP}.gds img/${TOP}.png --width 2048 --oversampling 4
.PHONY: render-image
