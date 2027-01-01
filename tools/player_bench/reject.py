"""Destructive cases only on a disposable copy. Never run the player's original profile."""

import argparse
import hashlib
import json
import shutil
import subprocess
import tempfile
from pathlib import Path

from launch import restricted, run


def negative_tests(original, temp):
    app = temp / "Broken Copy.app"
    shutil.copytree(original, app)
    root = app / "Contents/Resources/player"
    manifest = root / "build.json"
    database = root / "vendor/racing/runtime.json"
    original_build = manifest.read_bytes()
    original_engine = database.read_bytes()
    engine = json.loads(database.read_bytes())
    bundle = json.loads(manifest.read_bytes())

    def expect(case, text):
        home = temp / case / "data"
        home.parent.mkdir(exist_ok=True)
        result = subprocess.run(
            restricted(app, ["--no-browser", "--profile", home]),
            env={"HOME": str(temp), "PATH": "/no-tools", "TMPDIR": str(temp)},
            cwd=temp,
            capture_output=True,
            text=True,
            timeout=35,
        )
        detail = (home / "Launch.log").read_text() if home.is_dir() else result.stderr
        assert result.returncode == 1 and text in detail, (result, detail[-500:])
        assert not (home / "running").exists() and not (home / "records.sqlite").exists()
        print(json.dumps(dict(rejected=case, status=result.returncode, error=detail.strip().splitlines()[-1])))

    (temp / "file").mkdir()
    (temp / "file/data").write_text("occupied")
    expect("file", "Check the launch log")

    (kernel,) = (root / "vendor/racing/pilot").glob("riccati_core.*.so")
    saved = kernel.with_suffix(".disabled")
    kernel.rename(saved)
    expect("missing-engine", "FileNotFoundError")
    saved.rename(kernel)
    asset = root / "vendor/racing/maps/Austin/track.npz"
    prior = asset.read_bytes()
    asset.write_bytes(prior + b"X")
    expect("corrupt-map", "Damaged application file")
    asset.write_bytes(prior)
    for case, change, error in (
        ("schema", dict(version=999), "Incompatible pilot export"),
        ("engine", dict(engine="other"), "Incompatible pilot engine"),
        ("version", dict(versions={"numpy": "0"}), "Expected numpy"),
        ("catalog", dict(tracks={}), "Incomplete track catalog"),
    ):
        # Re-seal the external checksum to exercise the independent schema validator.
        database.write_text(json.dumps({**engine, **change}))
        bundle["files"]["vendor/racing/runtime.json"] = hashlib.sha256(database.read_bytes()).hexdigest()
        manifest.write_text(json.dumps(bundle))
        expect(case, error)
    database.write_bytes(original_engine)
    manifest.write_bytes(original_build)
    # Simulate replacing the app while keeping the same failed-start profile.
    # The old traceback is intentional, so retain the old log separately.
    profile = temp / "catalog/data"
    (profile / "Launch.log").rename(profile / "failed.log")
    run(app, temp / "catalog", 1)
    print(json.dumps(dict(recovered="catalog", profile_reused=True)))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("app", type=Path)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as tmp:
        negative_tests(args.app.resolve(), Path(tmp).resolve())
