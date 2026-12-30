"""What a fork server loads once, for all simulations: their memory starts as one copy (Linux). Everything here is only read later."""

import gc
import warnings

warnings.filterwarnings("ignore")

from backend.adapters.pilot.drivers import warm_up  # noqa: E402
from backend.assist import assistant  # noqa: E402, F401
from backend.race import course, ghosts  # noqa: E402, F401
from backend.simulation import catalog, worker  # noqa: E402, F401

from .processes import first_steps  # noqa: E402

warm_up()
first_steps()
gc.collect()
gc.freeze()
