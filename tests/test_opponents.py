"""The player's own controllers, opponents that fail, damaged files, and laps for other tools."""

import io
import json
import re
import zipfile

import numpy as np
import pytest

from backend.adapters.pilot.drivers import DriverSpec, PilotDriver, own_controllers
from backend.paths import REPO, asset
from backend.race import ghosts
from backend.race.event import Event, ghost_key
from backend.race.recording import COLUMNS, pack
from backend.records.export import export


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("CAR_GAME_HOME", str(tmp_path))
    (tmp_path / "controllers").mkdir()
    return tmp_path


def test_the_documented_controller_drives_a_lap(home):
    code = re.search(r"```python\n(.*?)```", (REPO / "docs/controllers.md").read_text(), re.S)[1]
    (home / "controllers/pursuit.py").write_text(code)
    (home / "controllers/not a name.py").write_text("")
    assert own_controllers() == {"own:pursuit": "pursuit"}
    spec, event = DriverSpec("own:pursuit"), Event("Austin")
    k, table, meta = ghosts.obtain(event, spec)
    assert (meta["outcome"], meta["valid"], meta["label"]) == ("finished", True, "pursuit") and 60 < meta["lap_time"] < 90
    (home / "controllers/pursuit.py").write_text(code + "\n# changed\n")
    assert ghost_key(event, spec) != k
    with pytest.raises(ValueError, match="unknown controller"):
        DriverSpec("own:../../evil")


@pytest.mark.parametrize("act", ("raise RuntimeError('no idea')", "return SimpleNamespace(steer=float('nan'), accel=0.0)"))
def test_a_controller_that_fails_makes_no_time(home, act):
    (home / "controllers/broken.py").write_text(f"from types import SimpleNamespace\nclass C:\n    def reset(self, *a): pass\n    def act(self, o):\n        {act}\ndef make(c): return C()\n")
    try:
        _, table, meta = ghosts.obtain(Event("Austin"), DriverSpec("own:broken"))
    except (RuntimeError, ValueError) as e:
        assert str(e)
        assert not list((home / "ghosts").glob("*")) if (home / "ghosts").exists() else True
    else:
        assert meta["lap_time"] is None and meta["outcome"] != "finished" and np.isfinite(table).all()


def test_an_opponent_that_crashes_is_shown_as_it_is(home):
    _, table, meta = ghosts.obtain(Event("Austin", "forward", 0.6), DriverSpec())
    assert (meta["outcome"], meta["lap_time"]) == ("wall", None)
    assert len(table) * 0.01 == pytest.approx(7.95, abs=0.05)


def test_a_lap_can_be_read_by_the_research_tools(home):
    from pilot import telemetry

    k, table, meta = ghosts.obtain(Event("Austin"), DriverSpec())
    name, z = export(pack(table, dict(meta, id=k, reason=None)))
    with zipfile.ZipFile(io.BytesIO(z)) as f:
        assert sorted(f.namelist()) == sorted([f"{name}.csv.gz", f"{name}.json", f"{name}-10ms.csv"])
        f.extractall(home)
    lap = telemetry.load(home / f"{name}.csv.gz")
    assert len(lap.data) == -(-(len(table) - 1) // 5) and np.allclose(np.diff(lap.data.t), 0.05)
    assert lap.data.v.max() == pytest.approx(table[:, COLUMNS.index("speed")].max(), abs=0.02)
    assert lap.meta["metrics"]["lap_time"] == meta["lap_time"] and "fy_front" in lap.meta["unavailable"]["columns"]


def test_a_damaged_ghost_is_driven_again_and_a_damaged_lap_is_refused(home):
    k, table, meta = ghosts.obtain(Event("Austin"), DriverSpec())
    good = asset("ghosts", k).read_bytes()
    asset("ghosts", k).write_bytes(good[: len(good) // 2])
    again, _, m = ghosts.obtain(Event("Austin"), DriverSpec())
    assert again == k and m["lap_time"] == meta["lap_time"]
    with pytest.raises(ValueError, match="damaged"):
        export(good[: len(good) // 2])
    assert json.dumps(m["splits"]) == json.dumps(meta["splits"])


def test_the_published_levels():
    """Every track, direction and road has levels that differ, and the table tells the truth."""
    import itertools

    from backend.adapters.pilot import lines
    from backend.race import levels
    from backend.race.event import GRIPS

    for track, direction, grip in itertools.product(lines.tracks(), lines.DIRECTIONS, GRIPS.values()):
        z = levels.levels(track, direction, grip)
        assert len(z) >= 2 and any(q["name"] == "normal" for q in z), (track, direction, grip)
        assert all(a["time"] / b["time"] >= 1.03 for a, b in itertools.pairwise(z)), z
        for q in z:
            DriverSpec(**q["driver"])
    easy = levels.levels("Spielberg", "reverse", 0.8)[0]
    a = ghosts.drive(Event("Spielberg", "reverse", 0.8), PilotDriver(DriverSpec(**easy["driver"]), "Spielberg", "reverse"), 200.0)
    assert a.valid and a.lap_time == pytest.approx(easy["time"], abs=0.002)
