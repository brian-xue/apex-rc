"""The only place that imports the research code (vendor/racing, pinned and never modified).

    plant     vehicle parameters, tire law and steering servo, as plain functions for backend.simulation
    lines     tracks, walls, racing lines, speed plans and start states, for backend.race
    drivers   the controllers, behind one small interface: reset(state), act(t, state) -> Command
"""

from __future__ import annotations

import sys

from ...paths import RACING

if not (RACING / "pilot").is_dir():
    raise RuntimeError("vendor/racing is empty. Run: git submodule update --init --depth 1")
if str(RACING) not in sys.path:
    sys.path.insert(0, str(RACING))
