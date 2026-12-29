"""The report on how evenly the picture moves: what its rows leave out, and that it says so."""

import json

import numpy as np
import pytest

from tools import jitter

SPIN = slice(100, 130)


@pytest.fixture
def recorded(tmp_path):
    """200 even pictures at 8 m/s along x. In 30 of them the car is sideways and the camera swings; ``twice``: that one stays for two."""

    def write(name="a", twice=None):
        n, ms = 205, 1000 / 60
        f = {k: np.zeros(n) for k in jitter.COLS}
        shown = 1000 + np.arange(n) * ms + (0 if twice is None else ms * (np.arange(n) > twice))
        f.update(ts=shown - 10, now=shown - 10, end=shown - 8, tick=shown / 10, newest=shown / 10 + 1, x=shown * 0.008, v=np.full(n, 8.0), scale=np.full(n, 60.0), angle=np.full(n, np.pi / 2))
        f["camx"] = f["x"].copy()
        f["slip"][5:][SPIN], f["camy"][5:][SPIN] = 0.7, np.arange(30) % 2 * 0.1  # 6 px to and fro
        path = tmp_path / f"{name}.json"
        states = [[k, 10.0 * k] for k in range(100, 500)]
        path.write_text(json.dumps(dict(about=dict(view="fixed", v="8", assist="off"), frames=np.stack([f[k] for k in jitter.COLS], 1).tolist(), states=states, shown=shown.tolist())))
        return str(path)

    return write


@pytest.fixture
def told(monkeypatch, capsys):
    def run(*args):
        monkeypatch.setattr("sys.argv", ["jitter", *args])
        jitter.main()
        out = capsys.readouterr().out
        rows = [z for z in out.splitlines() if "6-11 m/s straight" in z]
        return out, [(int(z.split(" n")[1].split()[0]), float(z.split("road")[1].split("/")[3].split()[0])) for z in rows]

    return run


def test_pictures_of_a_spin_are_left_out_and_counted(recorded, told):
    out, rows = told(recorded())
    assert "leave out 30 of 198 pictures for |sideslip| >= 0.6 rad, and 0 next to one shown twice" in out and "back in time: 0" in out
    assert len(rows) == 1 and rows[0][0] == 168 and rows[0][1] < 6.1
    out, rows = told(recorded(), "--max-slip", "9")
    assert "leave out 0 of 198 pictures for |sideslip| >= 9 rad" in out
    assert rows[0][0] == 198 and rows[0][1] > 11


def test_recordings_are_counted_together(recorded, told):
    out, rows = told(recorded("a"), recorded("b", twice=50), "--together")
    assert "All 2 together" in out and "leave out 60 of 396 pictures" in out and "and 2 next to one shown twice" in out
    assert [n for n, _ in rows] == [334]
