"""Pair by layout, grip, level and actual driver. Compare raw tables (including commands) before packaging."""

import csv
import gzip
import hashlib
import json
import sys
from pathlib import Path as P

import numpy as np

ev = P("evidence")


def rows(p):
    return [json.loads(s) for s in P(p).read_text().splitlines()]


def hash_array(t):
    return hashlib.sha256(t.tobytes()).hexdigest()


def grid():
    def index(directory):
        data = rows(P(directory) / "laps.jsonl")
        d = {(r["track"], r["direction"], r["grip"], r["level"]): r for r in data}
        assert len(data) == len(d) == 528
        return d

    a, b = index("runs/main"), index("runs/player")
    assert a.keys() == b.keys()
    with (ev / "laps.csv").open("w") as f:
        w = csv.writer(f)
        w.writerow(
            [
                "track",
                "direction",
                "grip",
                "level",
                "controller",
                "seed",
                "main_outcome",
                "player_outcome",
                "main_valid",
                "player_valid",
                "main_time",
                "player_time",
                "main_fallbacks",
                "player_fallbacks",
                "main_rows",
                "player_rows",
                "max_position_delta_m",
                "main_sha256",
                "player_sha256",
            ]
        )
        same = 0
        ticks = 0
        for k, r in sorted(a.items()):
            s = b[k]
            assert r["driver"] == s["driver"] and r["published"] == s["published"]
            assert all(r[key] == s[key] for key in ("valid", "outcome", "time", "fallbacks", "ended"))
            assert r["valid"] and r["outcome"] == "finished" and not r["fallbacks"]
            n = f"{k[0]}-{k[1]}-{k[2]:g}-{k[3]}.npz"
            x, y = (np.load(P("runs") / d / n)["t"] for d in ["main", "player"])
            h, g = hash_array(x), hash_array(y)
            same += int(h == g and x.shape == y.shape and x.dtype == y.dtype)
            ticks += len(x) - 1
            m = min(len(x), len(y))
            w.writerow(
                [
                    *k,
                    r["driver"]["controller"],
                    r["driver"].get("seed", ""),
                    r["outcome"],
                    s["outcome"],
                    r["valid"],
                    s["valid"],
                    r["time"],
                    s["time"],
                    r["fallbacks"],
                    s["fallbacks"],
                    len(x),
                    len(y),
                    np.hypot(*(x[:m, :2] - y[:m, :2]).T).max(),
                    h,
                    g,
                ]
            )
    print("trajectory byte matches", same, "ticks", ticks)
    assert same == 528


def extras():
    for test in ["simulation", "extra", "geometry", "limits"]:

        def useful(d, test=test):
            return [(k, v) for k, v in rows(f"logs/{test}-{d}.jsonl") if k != "imports" and k[0] != "new"]

        a, b = useful("main"), useful("player")
        assert len(a) == len(b) == dict(simulation=6, extra=14, geometry=328, limits=3)[test]
        different = [k for (k, v), (k2, v2) in zip(a, b, strict=True) if (k, v) != (k2, v2)]
        print(test, len(a), "differences", len(different), different[:6])
        if not different:
            with (ev / f"{test}.jsonl").open("w") as f:
                for k, v in a:
                    if k == "catalog":
                        v = hashlib.sha256(json.dumps(v, sort_keys=True).encode()).hexdigest()
                    print(json.dumps([k, v]), file=f)
        assert not different


def fingerprints():
    def read(file):
        result = {}
        for line in P("logs", file).read_text().splitlines():
            name, body = line.split(" ", 1)
            row = json.loads(body)
            # The full result also includes the engine-specific ghost cache key.
            metadata = row.pop("about")
            print(file, name, "result metadata digest", metadata)
            result[name] = row
        assert len(result) == 5
        return result

    expected = read("states-main")
    for source in ("states-player", "prepared-main", "prepared-player"):
        assert read(source) == expected, source
    print("Matched every state stream, recording, record class, outcome and time in all four runs")


def ghost_files():
    """Compare the serialized ghosts from parity and same_laps, retaining their distinct identities."""

    def index(label):
        items = {}
        for path in sorted(P("data", label, "game", "ghosts").glob("*.json.gz")):
            body = json.loads(gzip.decompress(path.read_bytes()))
            meta = body["meta"]
            ghost = meta.pop("id")
            assert path.name == ghost + ".json.gz"
            provenance = meta.pop("software")
            digest = hashlib.sha256(json.dumps(body, sort_keys=True).encode()).hexdigest()
            assert digest not in items
            items[digest] = ghost
            print(json.dumps(dict(target=label, ghost=ghost, digest=digest, software=provenance)))
        return items

    left, right = index("main"), index("player")
    assert len(left) == 6 and left.keys() == right.keys()
    assert all(left[key] != right[key] for key in left)


if __name__ == "__main__":
    for arg in sys.argv[1:]:
        {"grid": grid, "extras": extras, "fingerprints": fingerprints, "ghosts": ghost_files}[arg]()
