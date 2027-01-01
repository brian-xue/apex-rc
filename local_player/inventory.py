"""Read the built bytes and emit a review inventory without importing application code."""

from __future__ import annotations

import hashlib
import json
import re
import sys
from email.parser import BytesParser
from pathlib import Path

# Some older wheels use a full license text, multiple license files or classifiers.
LABELS = {"scipy": "BSD-3-Clause + bundled terms", "jinja2": "BSD-3-Clause", "uvloop": "MIT AND Apache-2.0"}
MAPS = "https://github.com/TeoIlie/F1TENTH_Racetracks/releases/tag/v1.4.0"
ENGINE = "https://github.com/brian-xue/residual-rl-mpc-racing"


def read(root, name):
    return json.loads((root / name).read_bytes())


def notice_paths(root, directory, files):
    """A metadata label cannot stand in for the notice shipped to the player."""
    paths = []
    for path in sorted(directory.rglob("*")):
        if path.is_file() and path.name.lower().startswith(("license", "licence", "notice", "copying", "ofl")):
            key = path.relative_to(root).as_posix()
            if not path.stat().st_size or files.get(key) != hashlib.sha256(path.read_bytes()).hexdigest():
                raise ValueError(f"Empty or mismatched notice {key}")
            paths.append(key)
    if not paths:
        raise ValueError(f"No license text found for {directory.relative_to(root)}")
    return paths


def inventory(out):
    root = out / "Apex RC.app/Contents/Resources/player"
    build = read(root, "build.json")
    files = build.pop("files")
    runtime = read(root, "vendor/racing/runtime.json")
    if (runtime["pin"], runtime["revision"]) != (build["pin"], build["racing"]):
        raise ValueError("Research revisions disagree")
    (archive,) = out.glob("Apex-RC-macOS-arm64*.zip")
    digest = hashlib.sha256(archive.read_bytes()).hexdigest()
    if (out / "SHA256SUMS").read_text() != f"{digest}  {archive.name}\n":
        raise ValueError("ZIP digest mismatch")
    python, vendored = {}, {}
    site = root / "lib/python3.11/site-packages"
    for path in sorted(site.rglob("*.dist-info/METADATA")):
        headers = BytesParser().parsebytes(path.read_bytes(), headersonly=True)
        key = re.sub(r"[-_.]+", "-", headers["Name"].lower())
        label = LABELS.get(key) or headers["License-Expression"] or headers["License"]
        if not label and "License :: OSI Approved :: MIT License" in headers.get_all("Classifier", []):
            label = "MIT"
        if not label or "\n" in label:
            raise ValueError(f"Review the license metadata for {key}")
        table = python
        if path.parent.parent != site:
            table = vendored
            key = str(path.parent.parent.relative_to(site) / key)
        table[key] = dict(
            version=headers["Version"], license=label, metadata=files[str(path.relative_to(root))],
            notices=notice_paths(root, path.parent, files),
        )
    if {k: v["version"] for k, v in python.items()} != read(root, "packages.json"):
        raise ValueError("Wheel inventory mismatch")
    web = {}
    for name, spec in read(root, "web-packages.json").items():
        web[name.removeprefix("node_modules/")] = dict(
            spec, notices=notice_paths(root, root / "notices/web" / name, files)
        )
    data = dict(
        archive=archive.name,
        sha256=digest,
        bytes=archive.stat().st_size,
        build=build,
        python=python,
        vendored=vendored,
        frontend=web,
        native={
            name: dict(
                target=row["minos"],
                sha256=hashlib.sha256((out / "Apex RC.app/Contents" / name).read_bytes()).hexdigest(),
            )
            for name, row in read(root, "native.json").items()
        },
        notices={k: v for k, v in files.items() if re.search("licen[cs]e|copying|notice|/ofl", k, re.I)},
        pilot=dict(
            schema=runtime["version"],
            abi=runtime["abi"],
            gymkhana=runtime["gymkhana"],
            repository=ENGINE,
            weights={k: v for k, v in runtime["files"].items() if k.endswith(".npz") and k.startswith("policies/")},
            map_source=MAPS,
            map_commit="ed9384da1c533ddab2aaea0453540fab28f0017c",
            map_upstream="https://github.com/f1tenth/f1tenth_racetracks/tree/b95c4eff766f6367d66b310ea20cd2c9563712c0",
            map_hashes=runtime["inputs"],
        ),
    )
    (out / "DEPENDENCIES.json").write_text(json.dumps(data, indent=2, sort_keys=True) + "\n")
    lines = [
        "# Apex RC third-party notices and review status",
        "",
        f"Local evaluation build {build['release']} · {digest}",
        "",
        "Redistribution is on hold. This index and DEPENDENCIES.json identify the inputs for review. "
        "Retain the actual license texts and copyright notices inside the application. "
        "Complete the source, license and attribution review before sharing binaries. "
        "Stage the companion CPython, AMD and libuv texts with local_player/supplement.py. "
        "See local_player/REDISTRIBUTION.md for open obligations and source references.",
        "",
        f"- [Research runtime]({ENGINE}/tree/{build['racing']}) and the Gym-Khana {runtime['gymkhana']} subset are MIT licensed. "
        "See vendor/racing/LICENSE and vendor/racing/pilot/GYMKHANA-LICENSE inside Contents/Resources/player.",
        f"- [Track archives]({MAPS}) supply the 22 derived courses. Resolve the fork and [upstream data terms]"
        "(https://github.com/f1tenth/f1tenth_racetracks), including derived arrays, lines and attribution. "
        "The upstream tree carries GPLv3 and credits the [TUM database](https://github.com/TUMFTM/racetrack-database) "
        "and [OpenStreetMap contributors](https://www.openstreetmap.org/copyright).",
        f"- [Research policies]({ENGINE}/tree/{build['racing']}/policies) include three NumPy exports of trained checkpoints. "
        "Confirm coverage of the weights and training inputs with their owners.",
        f"- [CPython](https://www.python.org/psf/license/) {build['python']} via python-build-standalone {build['standalone']}. "
        "The application selects a subset of the standard library and adjusts generated sysconfig paths for relocation. "
        "See lib/python3.11/LICENSE.txt and the supplemental static library notices.",
        f"- [Cython](https://github.com/cython/cython/blob/{build['cython']}/COPYING.txt) {build['cython']} is the build compiler (Apache-2.0)."
        if build["cython"]
        else "- This diagnostic build uses the JIT runtime.",
        "- Python notices accompany their packages. Review the actual bundled shared libraries, including "
        "[GEOS](https://libgeos.org/), GCC runtimes and image codecs, for additional terms, corresponding source "
        "and library replacement rights. Package-level labels alone are insufficient.",
        "- Preserve the [OSQP AMD notice](https://github.com/osqp/osqp/blob/v1.0.0/algebra/_common/lin_sys/qdldl/amd/LICENSE) "
        "alongside the OSQP and QDLDL license texts. The archive contains nested setuptools packages including autocommand.",
        "- Frontend production dependencies come from the npm lock. Available texts are under notices/web. "
        "Retain the Barlow font license. Build tools and test dependencies are excluded.",
        "",
    ]
    for name, items in [
        ("Python wheels", python),
        ("Nested wheel metadata", vendored),
        ("Frontend production dependency tree", web),
    ]:
        lines += ["## " + name, "", "| Package | Version | Declared or reviewed license |", "| --- | --- | --- |"]
        for package, row in sorted(items.items()):
            lines.append(f"| {package} | {row['version']} | {row.get('license') or 'Review required'} |")
        lines.append("")
    (out / "THIRD-PARTY-NOTICES.md").write_text("\n".join(lines))


if __name__ == "__main__":
    inventory(Path(sys.argv[1]).resolve())
