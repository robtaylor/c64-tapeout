#!/usr/bin/env bash
# Build the VHDL cores as Verilog: build/role/role_cores.v. Run in the nix shell.
set -euo pipefail
cd "$(dirname "$0")/../.."
out=build/role
mkdir -p $out/ghdl
for f in $(grep -v '^#' vhdl.f) spike/multi_role/role_cores.vhd; do
    case $f in *c64_*|*spram*) continue ;; esac
    ghdl -a --std=08 -fsynopsys --workdir=$out/ghdl "$f"
done
ghdl --synth --std=08 -fsynopsys --workdir=$out/ghdl --out=verilog role_cores 2>$out/ghdl.log \
    | perl -pe 's/\bbreak\b/break_sig/g; s/(?<!\\)\bdo\b/\\do /g' > $out/role_cores.v
