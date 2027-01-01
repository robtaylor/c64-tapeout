#!/usr/bin/env bash
# Synthesize the die or the board to gf180 cells. Run in the nix shell after build.sh.
#   synth.sh die PDK_ROOT             -> build/role/role_die.nl.v
#   synth.sh board PDK_ROOT RUN_DIR   -> RUN_DIR/board.nl.v, with RUN_DIR/rom.hex inside
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
root=$(cd "$here/../.." && pwd)
lib=$2/gf180mcuD/libs.ref/gf180mcu_fd_sc_mcu9t5v0/lib/gf180mcu_fd_sc_mcu9t5v0__tt_025C_5v00.lib
# The select fails the run if a cell has no gf180 equivalent.
map="dfflibmap -liberty $lib; abc -liberty $lib; setattr -unset init; setundef -zero; splitnets; opt_clean -purge; select -assert-none t:\$*; stat -liberty $lib"
if [ "$1" = die ]; then
    cd "$root"
    yosys -q -l build/role/die.log -p "read_liberty -lib $lib; read_verilog build/role/role_cores.v; read_verilog -sv spike/multi_role/role_die.sv spike/multi_role/mos6526_phi2.v; \
        synth -flatten -top role_die; $map; write_verilog -noattr -noexpr -nohex build/role/role_die.nl.v"
else
    cd "$3"
    yosys -q -l board.log -p "read_liberty -lib $lib; read_verilog -lib -sv $here/role_die.sv; read_verilog -lib $here/board_ram_shim.v; \
        read_verilog -sv $here/role_board.sv; synth -flatten -top role_board; $map; write_verilog -noattr -noexpr -nohex board.nl.v"
fi
