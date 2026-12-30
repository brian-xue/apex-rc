"""The report on single races from the start: what it says of a connection that is silent now and then, with a page that waits and with one that goes on."""

import json

import numpy as np
import pytest

from tools import cold

MS, V, SCALE = 1000 / 60, 8.0, 60.0
SILENT = 90.0  # [ms], twice a second


def recording(tmp_path, silent=False, goes_on=False, over=""):
    """One round of 12 s at 8 m/s along x, a countdown of 3 s with it. States take 5 ms, and none arrives in the silences: they come together after it."""
    ticks = np.arange(-300, 900)
    arrival = 5000 + ticks * 10 + 5.0
    if silent:
        arrival = np.where(arrival % 500 < SILENT, arrival - arrival % 500 + SILENT, arrival)
    offset = 5005.0  # the best delivery
    now = np.arange(arrival[0] + 1, arrival[-1], MS)
    newest = ticks[np.searchsorted(arrival, now, "right") - 1].astype(float)
    tick = np.minimum((now - offset - cold.BEHIND_MS) / 10, newest + (10 if goes_on else 0))
    f = {k: np.zeros(len(now)) for k in cold.COLS}
    f.update(ts=now, began=now, now=now, draw0=now, draw1=now + 2, end=now + 3, tick=tick, newest=newest, offset=np.full(len(now), offset), x=tick * V / 100, v=np.full(len(now), V), scale=np.full(len(now), SCALE))
    states = [[0, int(k), float(t), 0, 700, "a", k * V / 100, 0.0] for k, t in zip(ticks, arrival, strict=True)]
    part = dict(frames=np.stack([f[k] for k in cold.COLS], 1).tolist(), states=states, shown=(now + 10).tolist(), pings=[[0, 3000.0, 3012.0]], sent=[], long=[], gl=[["linkProgram", 1900.0, 14.0]])
    path = tmp_path / "a.json"
    path.write_text(json.dumps(dict(rounds=[dict(name="Spa", track="Spa", over=over)], parts=[part])))
    return str(path)


def test_an_even_race_has_no_jumps(tmp_path):
    (r,) = cold.rounds(recording(tmp_path))
    w = r["windows"]
    assert list(w) == ["0-1 s", "0-3 s", "0-5 s", "0-10 s", "steady"]  # it was too short for 30 s
    assert w["0-10 s"]["jumps"] == w["0-10 s"]["out"] == w["0-10 s"]["twice"] == 0
    assert w["0-10 s"]["place"][3] < 0.01 and w["0-10 s"]["late"] == 0 and w["0-10 s"]["draw"] == [2, 2, 2]
    assert w["0-1 s"]["trip"] == [12, 12, 12] and w["0-5 s"]["input"] == [None, None]
    assert r["gl"] == [("linkProgram", -0.1, 14.0)]


def test_silences_are_seen_and_what_the_page_makes_of_them(tmp_path):
    (r,) = cold.rounds(recording(tmp_path, silent=True))
    waits = r["windows"]["0-10 s"]
    (r,) = cold.rounds(recording(tmp_path, silent=True, goes_on=True))
    on = r["windows"]["0-10 s"]
    assert waits["apart"] == on["apart"] and waits["apart"][2] >= SILENT and waits["late"] == on["late"] > 10
    assert waits["jumps"] >= 40 and waits["place"][3] > 25  # the car stands, then skips
    assert on["jumps"] == 0 and on["out"] > 0 and on["place"][3] < 0.01  # this one goes straight on, as was guessed


def test_from_go_and_in_words(tmp_path, monkeypatch, capsys):
    path = recording(tmp_path, over="Paused")
    (r,) = cold.rounds(path, "go")
    assert r["windows"]["0-5 s"]["pictures"] == pytest.approx(300, abs=1) and r["windows"]["0-10 s"]["pictures"] == 540
    monkeypatch.setattr("sys.argv", ["cold", path])
    cold.main()
    out = capsys.readouterr().out
    assert "0 Spa (Spa)  ended: Paused" in out and "steady" in out
