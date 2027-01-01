"""Run the synthesized board in Jacquard and check what it draws.

    python3 spike/multi_role/check_cosim.py fetches|ready JACQUARD

Needs build/role/role_die.nl.v and build/role/TEST/board.nl.v from synth.sh, whose
ROM contents come from a run of check_rtl.py TEST.
"""

from __future__ import annotations

import json
import sys

import check_rtl  # also puts scripts/ on the path
from cosim_video import run_cosim

# Two edges per clock. check_rtl.py reports the clock at which each frame ends.
EDGES = {"fetches": 56_000_000, "ready": 556_000_000}


def main() -> int:
    test, jacquard = sys.argv[1:]
    run = check_rtl.OUT / test
    netlist = run / "system.nl.v"
    netlist.write_text((check_rtl.OUT / "role_die.nl.v").read_text()
                       + (run / "board.nl.v").read_text())
    config = json.loads((check_rtl.HERE / "sim_config.json").read_text())
    socket = run / "v.sock"
    config["raster_sinks"][0]["socket"] = str(socket)
    (run / "config.json").write_text(json.dumps(config, indent=2))
    status, frames = run_cosim(
        [jacquard, "cosim", str(netlist), "--backend", "cpu", "--top-module", "role_board",
         "--cell-library", str(check_rtl.HERE / "board_ram_shim.v"), "--level-split", "40",
         "--max-clock-edges", str(EDGES[test]), "--config", str(run / "config.json")],
        socket, run / "cosim.log")
    if status or not frames:
        print(f"cosim ended with status {status} after {len(frames)} frames")
        return 1
    return check_rtl.check(test, run, check_rtl.rom_image(test, run), frames)


if __name__ == "__main__":
    sys.exit(main())
