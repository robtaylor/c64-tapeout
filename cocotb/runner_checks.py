"""Shared check for the cocotb runner scripts."""

from __future__ import annotations

import sys
from pathlib import Path

from cocotb_tools.runner import get_results


def exit_on_failure(results_xml: Path) -> None:
    """Exit non-zero if any test failed, or if none ran.

    cocotb's ``runner.test()`` only does this itself under pytest.
    """
    num_tests, num_failed = get_results(results_xml)
    if num_tests == 0 or num_failed:
        sys.exit(f"cocotb: {num_failed} of {num_tests} tests failed ({results_xml})")
