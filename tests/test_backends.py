"""Who computes the AI: the default needs no PyTorch, every choice drives the same lap, and ghosts of one are never taken for those of another. See docs/backends.md."""

import asyncio
import importlib.util
import os
import subprocess
import sys

import numpy as np
import pytest

from backend.adapters.pilot import drivers
from backend.adapters.pilot.drivers import DriverSpec, PilotDriver
from backend.backends import BACKENDS, ENV, backends
from backend.paths import REPO
from backend.race import ghosts, levels
from backend.race.event import Event, ghost_key, software
from backend.service import cli, game, link

EVENT = Event("Spielberg", "reverse", 0.8)
has_torch = pytest.mark.skipif(importlib.util.find_spec("stable_baselines3") is None, reason="PyTorch is not installed: uv sync --group reference")


@pytest.fixture
def use(monkeypatch):
    def use(mpc="fast", policy="numpy"):
        monkeypatch.setenv("CAR_GAME_MPC", mpc)
        monkeypatch.setenv("CAR_GAME_POLICY", policy)
        software.cache_clear()

    yield use
    monkeypatch.undo()
    software.cache_clear()


def expert() -> DriverSpec:
    d = levels.driver_of(EVENT.track, EVENT.direction, EVENT.grip, "expert")
    assert d.seed == 2  # the learned steering, so both parts are used
    return d


def driven(spec=None):
    d = PilotDriver(spec or expert(), EVENT.track, EVENT.direction)
    return ghosts.drive(EVENT, d, 200.0)


def test_the_default(monkeypatch):
    for v in ENV.values():
        monkeypatch.delenv(v, raising=False)
    assert backends() == dict(mpc="fast", policy="numpy")
    d = PilotDriver(expert(), EVENT.track, EVENT.direction)
    assert d.controller.backends == d.backends == dict(mpc="fast", policy="numpy")
    assert all(drivers.policies().values()) and len(drivers.policies()) == 3  # they come with vendor/racing, nothing to download
    assert PilotDriver(DriverSpec(), "Austin", "forward").controller.backends == dict(mpc="fast")


def test_a_normal_installation_drives_without_pytorch():
    code = ("import sys, importlib.abc\n"
            "class Gone(importlib.abc.MetaPathFinder):\n"
            "    def find_spec(self, name, *a):\n"
            "        if name in ('torch', 'stable_baselines3'): raise ModuleNotFoundError(name)\n"
            "sys.meta_path.insert(0, Gone())\n"
            "from backend.simulation.catalog import catalog; assert catalog()['policies'] == {'0': True, '1': True, '2': True}\n"
            "from backend.adapters.pilot.drivers import DriverSpec, PilotDriver; from backend.race.ghosts import drive; from backend.race.event import Event\n"
            "a = drive(Event(), PilotDriver(DriverSpec('slip-rl', 2), 'Austin', 'forward'), 3.0); assert a.t >= 3.0 and a.outcome == 'gave_up'")
    r = subprocess.run([sys.executable, "-c", code], cwd=REPO, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr[-1500:]


def test_fast_is_the_original_to_the_last_bit(use):
    use("fast")
    a = driven()
    use("reference")
    b = driven()
    assert a.outcome == "finished" and a.valid and np.array_equal(a.recording.table, b.recording.table, equal_nan=True)


def test_equality_drives_the_same_lap(use):
    use("fast")
    a = driven()
    use("equality")
    d = PilotDriver(expert(), EVENT.track, EVENT.direction)
    b = ghosts.drive(EVENT, d, 200.0)
    assert d.controller.backends["mpc"] == "equality" and b.outcome == "finished" and b.valid
    n = min(a.k, b.k)
    x, y = a.recording.table[:n, :2], b.recording.table[:n, :2]
    assert b.lap_time == pytest.approx(a.lap_time, abs=0.01) and 0 < np.hypot(*(x - y).T).max() < 0.05


@has_torch
def test_numpy_drives_the_lap_of_stable_baselines(use):
    use(policy="sb3")
    if not all(drivers.policies().values()):
        pytest.skip("its policies are missing: uv run --group reference car-game setup --reference")
    a = driven()
    use(policy="numpy")
    b = driven()
    assert a.k == b.k and b.lap_time == pytest.approx(a.lap_time, abs=1e-4) and np.abs(a.recording.table[:, :2] - b.recording.table[:, :2]).max() < 1e-3


def test_a_ghost_belongs_to_its_backend(use, tmp_path, monkeypatch):
    monkeypatch.setenv("CAR_GAME_HOME", str(tmp_path))
    mpc, learned = DriverSpec(), expert()
    keys = {}
    for m in BACKENDS["mpc"]:
        use(m)
        keys[m] = ghost_key(EVENT, mpc), ghost_key(EVENT, learned)
    assert len({k for z in keys.values() for k in z}) == 6
    use("equality")
    k, _, meta = ghosts.obtain(EVENT, learned)
    assert k == keys["equality"][1] and meta["backends"] == dict(mpc="equality", policy="numpy") and "torch" not in meta["software"]
    monkeypatch.setattr(ghosts, "PilotDriver", None)
    assert ghosts.obtain(EVENT, learned)[0] == k  # from the cache
    use("fast")
    with pytest.raises(TypeError):
        ghosts.obtain(EVENT, learned)  # no lap of its own yet: the other one is not taken
    a = drivers.policy_digest(2)
    monkeypatch.setenv("CAR_GAME_POLICY", "sb3")
    assert drivers.policy_digest(2) != a


def test_nothing_is_left_to_prepare_when_the_ghost_sets_off(use):
    from pilot import riccati

    use("equality")
    riccati.ready.cache_clear()
    drivers.warm_up()
    assert riccati.ready.cache_info().currsize == 1  # compiled when the simulation starts
    d = PilotDriver(expert(), "Zandvoort", "forward")
    assert d.track._wall_side is not None  # the distances to the walls


WRONG = [("CAR_GAME_MPC", "shifted", "CAR_GAME_MPC=shifted: choose from fast, equality, reference"),
         ("CAR_GAME_MPC", "Fast", "CAR_GAME_MPC=Fast: choose from fast, equality, reference"),
         ("CAR_GAME_POLICY", "torch", "CAR_GAME_POLICY=torch: choose from numpy, sb3")]


@pytest.mark.parametrize("variable, name, text", WRONG)
def test_a_wrong_choice_ends_the_start_with_one_clear_line(variable, name, text, tmp_path):
    """It used to end the simulation only: the service waited for it for ever."""
    env = dict(os.environ, CAR_GAME_MPC="", CAR_GAME_POLICY="", CAR_GAME_HOME=str(tmp_path)) | {variable: name}
    r = subprocess.run([sys.executable, "-m", "backend.service.cli", "play", "--api-only", "--no-browser"], cwd=REPO, env=env, capture_output=True, text=True, timeout=30)
    assert r.returncode == 1 and r.stderr.strip() == text and not r.stdout


@pytest.mark.parametrize("variable, name, text", WRONG)
def test_no_simulation_is_started_with_a_wrong_choice(use, monkeypatch, variable, name, text):
    """Whoever starts the service, also without car-game play."""
    use()
    monkeypatch.setenv(variable, name)
    monkeypatch.setattr(link.multiprocessing, "get_context", lambda *_: pytest.fail("the simulation was started"))

    async def start():
        game.Game()

    with pytest.raises(ValueError, match=text):
        asyncio.run(start())


@pytest.mark.parametrize("old, text", [(False, "vendor/racing is empty."), (True, "vendor/racing is too old for this version of the game.")])
def test_research_code_that_does_not_fit_ends_the_start_too(use, monkeypatch, capsys, tmp_path, old, text):
    """As after a git pull without git submodule update."""
    use()
    if old:
        (tmp_path / "pilot").mkdir()
    monkeypatch.setattr("backend.backends.RACING", tmp_path)
    monkeypatch.setattr(sys, "argv", ["car-game", "play"])
    assert cli.main() == 1 and capsys.readouterr().err.strip() == f"{text} Run: git submodule update --init --depth 1"


def test_an_option_wins_over_the_environment_and_pytorch_has_to_be_there(use, monkeypatch, capsys):
    use(mpc="shifted")
    monkeypatch.setattr(importlib.util, "find_spec", lambda name: None)
    monkeypatch.setattr(sys, "argv", ["car-game", "play", "--mpc", "equality", "--policy", "sb3"])
    assert cli.main() == 1 and backends() == dict(mpc="equality", policy="sb3")
    assert "uv run --group reference" in capsys.readouterr().err


def test_a_missing_policy_is_explained_and_never_replaced(use, tmp_path, monkeypatch):
    monkeypatch.setenv("CAR_GAME_HOME", str(tmp_path))
    use(policy="sb3")
    assert not any(drivers.policies().values())
    with pytest.raises(ValueError, match="setup --reference"):
        PilotDriver(expert(), EVENT.track, EVENT.direction)
    use(policy="numpy")
    monkeypatch.setattr(drivers.checkpoints, "EXPORTED", tmp_path)
    (tmp_path / "manifest.json").write_bytes((REPO / "vendor/racing/policies/manifest.json").read_bytes())
    (tmp_path / "arm-r-seed2.npz").write_bytes(b"altered")
    assert not any(drivers.policies().values())
    with pytest.raises(ValueError, match="git submodule update"):
        PilotDriver(expert(), EVENT.track, EVENT.direction)


def test_a_controller_of_the_players_own_can_use_the_mpc(use, tmp_path, monkeypatch):
    monkeypatch.setenv("CAR_GAME_HOME", str(tmp_path))
    (tmp_path / "controllers").mkdir()
    (tmp_path / "controllers/mine.py").write_text("from pilot.control import make_controller\ndef make(config): return make_controller('slip-mpc', config)\n")
    use("equality")
    spec = DriverSpec("own:mine")
    assert PilotDriver(spec, "Austin", "forward").controller.backends == dict(mpc="equality")
    k = ghost_key(Event(), spec)
    use("fast")
    assert ghost_key(Event(), spec) != k
