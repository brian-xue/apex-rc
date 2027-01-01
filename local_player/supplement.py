"""Stage verified additional notices for review. Never write into the application or its ZIP."""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import subprocess
import tarfile
import tempfile
from pathlib import Path

# RC3 uses install_only_stripped. The matching full build also contains PYTHON.json and dependency licenses.
PYTHON = "4e1e6570f461bfbd051a9774a2a14613c5014dfda0be9cb402597b51e7dc4b3b"
AMD = "09d5c2e5ee64fd5fd338ca8d0fce940385ef61bb0d36b855531a675a46176f00"
UVLOOP = "5249873ab53a31c2593c5edcfe0cbb334c733b3f15740e0b8576bb3b66c7ce3b"


def check(path, expected):
    if hashlib.sha256(path.read_bytes()).hexdigest() != expected:
        raise ValueError(f"Unexpected source digest for {path.name}")


def stage(archive, amd, uvloop, output):
    check(archive, PYTHON)
    check(amd, AMD)
    check(uvloop, UVLOOP)
    lock = json.loads(Path(__file__).with_name("engine.lock").read_bytes())
    with tempfile.TemporaryDirectory() as tmp:
        subprocess.run(
            ["/usr/bin/tar", "-xf", archive, "-C", tmp, "python/PYTHON.json", "python/licenses"], check=True
        )
        root = Path(tmp) / "python"
        info = json.loads((root / "PYTHON.json").read_bytes())
        if lock["standalone"] != "20261026" or lock["python"] != info["python_version"]:
            raise ValueError("Review interpreter notices for this build")
        licenses = {info["license_path"]}
        for name, variants in info["build_info"]["extensions"].items():
            if name != "_tkinter":  # omitted in build.interpreter()
                for variant in variants:
                    licenses.update(variant.get("license_paths", []))
        output.mkdir()
        for name in sorted(licenses):
            shutil.copyfile(root / name, output / Path(name).name)
        shutil.copyfile(amd, output / "LICENSE.osqp-amd.txt")
        with tarfile.open(uvloop) as src:
            for name in ("LICENSE", "LICENSE-extra"):
                member = src.extractfile(f"uvloop-0.24.0/vendor/libuv/{name}")
                (output / f"{name}.libuv.txt").write_bytes(member.read())
        print(f"Staged {len(licenses)} interpreter notices, AMD and libuv. Redistribution review still required.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("amd", type=Path)
    parser.add_argument("uvloop", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    stage(args.archive, args.amd, args.uvloop, args.output)
