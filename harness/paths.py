"""Where the benchmark data (tasks/, pilots/) lives.

In a source checkout this is the checkout root. An installed distribution
contains only code, schemas and the browser engine; hidden task files,
references and controls are never packaged. Point ``OPENAGENTBENCH_HOME`` at a
checkout (or an extracted, verified task bundle root) to run an installed
harness outside the source tree.
"""
import os
from pathlib import Path

CODE_ROOT = Path(__file__).resolve().parents[1]


def data_root():
    configured = os.environ.get("OPENAGENTBENCH_HOME")
    return Path(configured).resolve() if configured else CODE_ROOT
