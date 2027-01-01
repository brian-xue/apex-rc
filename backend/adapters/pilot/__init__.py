"""The only place that imports the research code (the pinned checkout or the validated export).

    plant     vehicle parameters, tire law and steering servo, as plain functions for backend.simulation
    lines     tracks, walls, racing lines, speed plans and start states, for backend.race
    drivers   the controllers, behind one small interface: reset(state), act(t, state) -> Command
"""

from __future__ import annotations

import sys

from ...backends import need_racing
from ...paths import EXPORTED, RACING

need_racing()
if str(RACING) not in sys.path:
    sys.path.insert(0, str(RACING))

if EXPORTED:
    from pilot.runtime import runtime

    if runtime is None:
        raise RuntimeError("Missing research runtime")
else:
    runtime = None
