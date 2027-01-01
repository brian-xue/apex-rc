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
        table[key] = dict(version=headers["Version"], license=label, metadata=files[str(path.relative_to(root))])
    if {k: v["version"] for k, v in python.items()} != read(root, "packages.json"):
        raise ValueError("Wheel inventory mismatch")
    web = {k.removeprefix("node_modules/"): v for k, v in read(root, "web-packages.json").items()}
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
        "Complete the source, license and attribution review before sharing binaries.",
        "",
        f"- [Research runtime]({ENGINE}/tree/{build['racing']}) and the Gym-Khana {runtime['gymkhana']} subset are MIT licensed. "
        "See vendor/racing/LICENSE and vendor/racing/pilot/GYMKHANA-LICENSE inside Contents/Resources/player.",
        f"- [Track archives]({MAPS}) supply the 22 derived courses. Resolve the fork and [upstream data terms]"
        "(https://github.com/f1tenth/f1tenth_racetracks), including derived arrays, lines and attribution.",
        f"- [Research policies]({ENGINE}/tree/{build['racing']}/policies) include three NumPy exports of trained checkpoints. "
        "Confirm coverage of the weights and training inputs with their owners.",
        f"- [CPython](https://www.python.org/psf/license/) {build['python']} via python-build-standalone {build['standalone']}. "
        "See lib/python3.11/LICENSE.txt and review the embedded toolchain libraries.",
        f"- [Cython](https://github.com/cython/cython/blob/master/LICENSE.txt) {build['cython']} is the build compiler (Apache-2.0)."
        if build["cython"]
        else "- This diagnostic build uses the JIT runtime.",
        "- Python notices accompany their packages. Review the actual bundled shared libraries, including "
        "[GEOS](https://libgeos.org/), GCC runtimes and image codecs, for additional terms, corresponding source "
        "and library replacement rights. Package-level labels alone are insufficient.",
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
