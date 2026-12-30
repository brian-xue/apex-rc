"""A measurement that is not complete says so. Else a race in which somebody was missing, or of which half was not written down, would pass as a good one."""

import contextlib
import dataclasses
import sqlite3

import numpy as np
import pytest

from tools import complete
from tools.measure_sessions import felt

T0, SECONDS = 1000.0, 60.0


def person(without=lambda t: False, countdown_s=3.0, lap_s=27.0, **more):
    """Laps without a break, one state every 10 ms, and what the simulation has written down. ``without(t)``: these states never came."""
    came, races = [], []
    for n in range(int(SECONDS / (countdown_s + lap_s))):
        ticks = np.arange(-round(countdown_s * 100) + 1, round(lap_s * 100) + 1)
        t = T0 + n * (countdown_s + lap_s) + 0.01 * np.arange(len(ticks))
        came += [x for a, k in zip(t, ticks, strict=True) if not without(a - T0) for x in (a, n, k)]
        races.append(dict(late=[[n, k - 1, 0.001, a] for a, k in zip(t, ticks, strict=True)], work=[[n, k, 0.001, a] for a, k in zip(t, ticks, strict=True)]))
    log = dict(races=[dict(late=[x for r in races for x in r["late"]], work=[x for r in races for x in r["work"]])])
    return dict(dict(came=came, events=[], laps=[dict(t=T0 + 30, attempt="a", saved=True, error=None)], ready_s=1.0, closed=None, silent=False), **more), log


def took_part(z, log):
    return complete.took_part("person 1", z, T0, T0 + SECONDS, log)


def test_somebody_who_drives_all_the_time():
    assert took_part(*person()) == []
    assert took_part(*person(without=lambda t: 20 < t < 20.03)) == []  # that is for the limits to judge


@pytest.mark.parametrize("what, change", {
    "no state for": dict(without=lambda t: 30 < t < 32.5),
    "no state for 5": dict(without=lambda t: t > 9),  # gone, and nobody has said so
    "no state for 15": dict(without=lambda t: t < 15),  # came late
    "states in": dict(without=lambda t: t % 1 < 0.1),  # never silent for long, but a tenth is missing
    "no states": dict(without=lambda t: True),
    "drove during": dict(countdown_s=9.0, lap_s=21.0),
    "connection was ended": dict(closed=(1006, "")),
    "nothing was heard": dict(silent=True),
    "was not saved: disk full": dict(laps=[dict(t=T0, attempt="a", saved=False, error="disk full")]),
}.items())
def test_somebody_who_was_not_there_all_the_time(what, change):
    assert any(what in p for p in took_part(*person(**change)))


def test_the_times_of_all_ticks_are_there():
    z, log = person()
    assert any("no times" in p for p in took_part(z, None))
    for name in ("late", "work"):
        cut = dict(races=[dict(log["races"][0], **{name: log["races"][0][name][:-500]})])
        assert any("not written down 500 ticks" in p and name in p for p in took_part(z, cut)), name
    late = [x for x in log["races"][0]["late"] if (x[0], x[1]) != (0, 3)]
    assert any("first ten" in p for p in took_part(z, dict(races=[dict(log["races"][0], late=late)])))
    assert took_part(z, dict(races=[]))


def test_a_silence_counts_also_across_the_edge():
    """A gap that begins while something happens and ends after it, a state that never came, and a race that began anew."""
    z, _ = person(without=lambda t: 10 < t < 10.5)
    assert felt(z, T0 + 8, T0 + 9)["gap_ms"]["max"] == pytest.approx(10, abs=0.1)
    assert felt(z, T0 + 9, T0 + 10.2)["gap_ms"]["max"] > 490 and felt(z, T0 + 10.3, T0 + 11)["gap_ms"]["max"] > 490
    assert felt(z)["lost"] == 49 and felt(z)["late_states_percent"] == pytest.approx(100 * 49 / 6000, abs=0.01)


def test_a_number_that_is_missing_is_never_good_enough():
    from tools.measure_sessions import verdict
    nan = float("nan")
    for memory, first in ((nan, (1, 1)), (1500, (nan, 1)), (1500, (1, nan))):
        out = dict(ticks=[dict(late_ms=dict(p99=1, max=3), first_ten_late_ms=f) for f in first], people=[dict(late_states_percent=0, pauses=[])] * 2, memory_mb=memory)
        assert [w for w, v, m in verdict(out) if not v <= m] == ["memory_mb" if first == (1, 1) else "first_ten_ticks_late_ms"]


def test_processes_that_ended():
    a = dict(places=[1, 2], builder=3, packer=4)
    assert complete.helped(a, a, [0, 1]) == []
    assert "simulation 2 has ended" in complete.helped(a, dict(a, places=[1, 9]), [0, 1])[0] and complete.helped(a, dict(a, places=[1, 9]), [0]) == []
    assert "builder" in complete.helped(a, dict(a, builder=9), [0])[0] and "packer" in complete.helped(a, dict(a, packer=None), [0])[0]


@pytest.fixture(scope="module")
def recording(tmp_path_factory):
    """A real, short recording. -> (attempt, replay, outcome, valid) -> bytes"""
    from backend.race.recording import COLUMNS, pack

    table = np.zeros((30, len(COLUMNS)))
    return lambda attempt, replay, outcome="finished", valid=True, **more: pack(table, dict(attempt=attempt, id=replay, outcome=outcome, valid=valid, **more))


WHOLE = dict(outcome="finished", valid=True, complete=True, lap_time=61.2)


@pytest.mark.parametrize("change, why", [
    (dict(outcome="wall"), "did not finish: wall"),
    (dict(outcome="fault"), "did not finish: fault"),
    (dict(outcome="gave_up"), "did not finish: gave_up"),
    (dict(outcome=None), "did not finish"),
    (dict(valid=False, reason="off_track"), "does not count: off_track"),
    (dict(valid=None), "does not count"),
    (dict(valid="true"), "does not count"),
    (dict(complete=False), "recording is not complete"),
    (dict(complete=None), "recording is not complete"),
    *((dict(lap_time=t), "no lap time") for t in (None, 0, -1.0, float("nan"), float("inf"), True, "61.2")),
])
def test_only_a_whole_lap_that_counts_is_a_ghost(tmp_path, recording, change, why):
    def problems(**about):
        (tmp_path / "x").write_bytes(recording("", "x", **about))
        return complete.ghosts([(0, 60)], [], [tmp_path / "x"], 0, 100)

    assert problems(**WHOLE) == []
    (one,) = problems(**dict(WHOLE, **change))
    assert why in one, one
    without = {k: v for k, v in dict(WHOLE, reason=None).items() if k not in change}
    assert complete.lap(without), "what is not said does not count either"


def test_ghosts_as_the_game_describes_them():
    """This check and the game use the same words."""
    from backend.race.attempt import Attempt, Event
    from backend.race.course import load
    for outcome in ("wall", "fault", "gave_up"):
        a = Attempt(load("Austin"), Event("Austin", "forward", 1.0))
        a._end(outcome)
        assert complete.lap(a.summary()) == f"it did not finish: {outcome}"


def test_ghosts(tmp_path, recording):
    def files(*valid):
        for k, v in enumerate(valid):
            (tmp_path / f"{k}").write_bytes(recording("", f"{k}", **dict(WHOLE, valid=v)))
        return [tmp_path / f"{k}" for k in range(len(valid))]

    ask = lambda made, failed=(), new=None: complete.ghosts(made, list(failed), files(*[True] * len(made)) if new is None else new, 0, 100)  # noqa: E731
    assert ask([(10, 40), (50, 75)]) == []
    assert "during 49.0 %" in ask([(10, 40), (50, 69)])[0]
    assert "during 30.0 %" in ask([(10, 40), (10, 40)])[0]  # the same time twice is no more
    assert "during 45.0 %" in ask([(10, 40), (85, 130)])[0]  # nor is what came after the end
    assert "could not be made: x" in ask([(0, 60)], ["x"])[0]
    assert "0 are on the disk" in ask([(0, 60)], new=[])[0]
    assert "during 50.0 %" in ask([(0, 49.99)])[0] and ask([(0, 50)]) == []
    assert "does not count" in ask([(0, 60)], new=files(False))[0]
    (tmp_path / "0").write_bytes(b"cut off")
    assert "damaged" in ask([(0, 60)], new=[tmp_path / "0"])[0]


def test_the_memory_of_every_process():
    assert complete.measured([[500, 400, 300, 200, 100]] * 6, 5, 60, 10) == []
    assert "only on Linux" in complete.measured([[]] * 6, 5, 60, 10)[0]  # that made 0 MB, and was within the limit
    assert "only on Linux" in complete.measured([*[[500, 400, 300, 200, 100]] * 5, [500, 400, 300, 200]], 5, 60, 10)[0]
    assert "only 2 times" in complete.measured([[1] * 5] * 2, 5, 60, 10)[0] and complete.measured([], 5, 5, 10)


# ---------------------------------------------------------------- laps
@dataclasses.dataclass
class Game:
    """Laps as the game keeps them, through the store of the game itself."""

    home: object
    recording: object
    n: int = 0

    def __post_init__(self):
        from backend.records.store import Store
        self.store, self.laps = Store(), complete.Laps(self.home)

    def lap(self, valid=True, told=True):
        from backend.records import store
        self.n += 1
        attempt, outcome = f"lap {self.n}", "finished" if valid else "wall"
        about = store.described(attempt, dict(mode="race", handling="simcade", record_class="c", event=dict(key="k", track="Austin", direction="forward", grip=1.0), outcome=outcome, valid=valid, reason=None, ranked=True,
                                              complete=True, lap_time=60.0, splits=[], laps=[]))
        (self.home / "replays" / f"{about['id']}.json.gz").write_bytes(self.recording(attempt, about["id"], outcome, valid))
        self.store.enter(about)
        if told:
            self.laps.tell(attempt, valid, self.n)
        return about["id"]

    def files(self):
        return {f.name.removesuffix(".json.gz"): f.read_bytes() for f in (self.home / "replays").iterdir()}

    def backup(self, files=None, asked_at=None):
        with contextlib.closing(sqlite3.connect(self.home / f"copy-{self.n}")) as copy:
            self.store.db.backup(copy)
        self.laps.backup(self.home / f"copy-{self.n}", self.files() if files is None else files, self.n + 1 if asked_at is None else asked_at)

    def sql(self, text, *values):
        with self.store.db:
            self.store.db.execute(text, values)

    def found(self, what, **how):
        self.laps.finish(**how)
        assert any(what in p for p in self.laps.problems), self.laps.problems
        return True


@pytest.fixture
def game(tmp_path, monkeypatch, recording):
    monkeypatch.setenv("CAR_GAME_HOME", str(tmp_path))
    (tmp_path / "replays").mkdir(exist_ok=True)
    g = Game(tmp_path, recording)
    yield g
    g.store.close()


def test_laps_that_count_stay_and_of_the_others_the_newest_30(game):
    from backend.records.store import KEEP_FAILED
    for k in range(45):
        game.lap(valid=False)
        if k % 5 == 0:
            game.lap()
        if k % 10 == 0:
            game.backup()
    game.backup()
    out = game.laps.finish()
    assert game.laps.problems == []
    assert out == dict(laps=54, that_count=9, that_do_not=45, of_these_with_recording=KEEP_FAILED, recordings_checked=54, backups=6, backup_grew=[2, 54])  # also those that have gone since


def test_a_lap_that_counts_has_lost_its_recording(game):
    r = game.lap()
    (game.home / "replays" / f"{r}.json.gz").unlink()
    assert game.found("1 recordings are missing")


def test_a_lap_that_counts_was_dropped_like_one_that_does_not(game):
    r = game.lap()
    game.sql("UPDATE laps SET replay = NULL")
    (game.home / "replays" / f"{r}.json.gz").unlink()
    assert game.found("1 laps that count have no recording")


@pytest.mark.parametrize("keeps, what", [(29, "of the newest 30 laps that do not count have no recording"), (31, "older laps that do not count still have one")])
def test_too_few_or_too_many_failed_ones_are_kept(game, monkeypatch, keeps, what):
    from backend.records import store
    monkeypatch.setattr(store, "KEEP_FAILED", keeps)
    for _ in range(35):
        game.lap(valid=False)
    assert game.found(what)


def test_a_recording_is_damaged_changed_or_of_another_lap(game):
    a, b = game.lap(), game.lap()
    game.backup()
    here = game.home / "replays"
    (here / f"{a}.json.gz").write_bytes((here / f"{b}.json.gz").read_bytes())
    assert game.found(f"recording {a} has changed")
    game.laps = complete.Laps(game.home)
    assert game.found("is not the one of lap lap 1", exact=False)
    (here / f"{a}.json.gz").write_bytes((here / f"{b}.json.gz").read_bytes()[:100])
    game.laps = complete.Laps(game.home)
    assert game.found("damaged", exact=False)
    (here / "f00.json.gz").write_bytes(b"")
    assert game.found("1 recordings belong to no lap", exact=False)


def test_a_backup_is_the_game_at_one_moment(game):
    game.lap()
    game.lap(valid=False)
    files = game.files()
    game.backup(files=dict(list(files.items())[:1]))
    assert game.found("backup 1: 1 recordings are missing")
    game.laps = complete.Laps(game.home)
    game.backup(asked_at=3)
    game.backup(asked_at=4)
    game.laps.tell("lap 1", True, 1)
    game.lap(valid=False, told=False)
    game.laps.tell("lap 3", False, 3)  # somebody was told, and only the second backup had to have it. That they were, is known only now
    assert game.found("backup 2: 1 laps that were saved are not in the history", exact=False)
    assert not any("backup 1" in p for p in game.laps.problems)
    at, laps, files = game.laps.backups[1]
    game.laps.backups.append((0, laps[1:], files))
    assert game.found("backup 3 is not the history", exact=False)


def test_a_lap_that_is_just_being_saved(game, monkeypatch):
    """The recording is there before the entry. That is no damage, but the measurement has to wait for it."""
    game.lap()
    (game.home / "replays" / "f00.json.gz").write_bytes(b"half")
    waits = []
    def sleep(s):
        waits.append(s)
        if len(waits) == 1:
            (game.home / "replays" / "f00.json.gz").unlink()
            game.lap()
    monkeypatch.setattr(complete.time, "sleep", sleep)
    assert game.laps.finish()["laps"] == 2 and game.laps.problems == [] and len(waits) == 2


def test_laps_that_are_there_twice_or_were_never_driven(game):
    game.lap(told=False)
    assert game.found("1 laps, but the players were told of 0")
    game.lap()
    r = game.lap()
    game.sql("UPDATE laps SET replay = ?", r)
    assert game.found("two laps have the same recording")
    laps = complete.rows(game.home / "records.sqlite")
    assert any("attempt is there twice" in p for p in complete.kept("x", [*laps, laps[0]], [r]))
