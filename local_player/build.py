"""Build a relocatable .app from two immutable revisions and locked wheels."""

from __future__ import annotations

import csv
import hashlib
import importlib
import importlib.metadata as md
import json
import os
import platform
import plistlib
import re
import shutil
import subprocess
import sys
import sysconfig
import tempfile
import tomllib
import zipfile
from pathlib import Path
from urllib.parse import unquote

SRC = Path(__file__).resolve().parent
GAME = SRC.parent
LOCK = json.loads((SRC / "engine.lock").read_bytes())
CLANG = "/usr/bin/clang"
TARGET = "14.0"
FLAGS = ["-arch", "arm64", "-mmacosx-version-min=" + TARGET, "-O2", "-g0", "-fno-fast-math", "-ffp-contract=off"]
OBJC = [CLANG, *FLAGS, "-Wall", "-Werror", "-fobjc-arc", "-framework", "Cocoa"]
LIB = Path("lib/python3.11")
SITE = LIB / "site-packages"


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def write(path, value):
    path.write_text(json.dumps(value, sort_keys=True, indent=2) + "\n")


def output(*cmd, cwd=GAME):
    return subprocess.check_output(cmd, cwd=cwd, text=True).strip()


def run(*cmd, cwd=GAME, **kw):
    print("+", *cmd, flush=True)
    subprocess.run(cmd, cwd=cwd, check=True, **kw)


def check(condition, message):
    if not condition:
        raise RuntimeError(message)


def copy(source, dest):
    dest.parent.mkdir(exist_ok=True, parents=True)
    shutil.copyfile(source, dest)
    dest.chmod(0o644)


def relocate_sysconfig(root, python):
    """uv sets build_time_vars to the managed interpreter's absolute install path."""
    (target,) = (root / LIB).glob("_sysconfigdata_*.py")
    config = importlib.import_module(target.stem).build_time_vars
    check(Path(config["prefix"]) == python, "Unexpected standalone Python prefix")
    lines = ["# Relocatable copy of CPython's build settings", "import sys", "build_time_vars = {"]
    for key, value in sorted(config.items()):
        # Derive the installation paths from the running interpreter even after
        # a Finder move. Preserve every other compiler and ABI setting.
        expr = repr(value)
        if isinstance(value, str) and str(python) in value:
            expr = " + sys.base_prefix + ".join(map(repr, value.split(str(python))))
        lines.append(f"    {key!r}: {expr},")
    target.write_text("\n".join([*lines, "}", ""]))
    bindir = output(root / "bin/python3.11", "-IB", "-c", "import sysconfig; print(sysconfig.get_config_var('BINDIR'))")
    check(Path(bindir) == root / "bin", "Embedded interpreter still uses an external prefix")


def interpreter(root, engine):
    python = Path(sys.base_prefix)
    check(
        sys.version.split()[0] == LOCK["python"]
        and (python / "BUILD").read_text().strip() == LOCK["standalone"]
        and sha(python / "bin/python3.11") == LOCK["executable"],
        "Unexpected python-build-standalone build",
    )
    copy(python / "bin/python3.11", root / "bin/python3.11")
    (root / "bin/python3.11").chmod(0o755)
    omitted = {"site-packages", "ensurepip", "idlelib", "tkinter", "turtledemo", "config-3.11-darwin"}
    for file in (python / LIB).rglob("*"):
        rel = file.relative_to(python / LIB)
        if rel.parts[0] in omitted or file.name.startswith("_tkinter"):
            continue
        if file.is_file() and "__pycache__" not in rel.parts and file.suffix != ".pyc":
            copy(file, root / LIB / rel)
    relocate_sysconfig(root, python)

    config = tomllib.loads((SRC / "pyproject.toml").read_text())
    requirements = config["project"]["dependencies"]
    if engine == "jit":
        requirements += config["dependency-groups"]["jit"]
    packages = dict(item.split("==") for item in requirements)
    for package, version in packages.items():
        dist = md.distribution(package)
        check(dist.version == version, f"Expected {package}=={version}")
        shipped = set()
        for rel in dist.files:
            # Wheel entry points outside site-packages, site hooks and local caches have no player role.
            if ".." in rel.parts or "__pycache__" in rel.parts or rel.suffix in {".pyc", ".pth", ".nbi", ".nbc"}:
                continue
            # The arm64 wheel offers an optional OpenMP pool with an unresolved
            # @rpath/libomp.dylib. Scalar JIT uses no OpenMP. Select workqueue explicitly.
            if package == "numba" and rel.match("numba/np/ufunc/omppool.*.so"):
                continue
            source = dist.locate_file(rel)
            check(source.is_file() and not rel.is_absolute(), f"Missing wheel member {rel}")
            copy(source, root / SITE / rel)
            shipped.add(str(rel))
        # uv records the hash of each generated console script, including its
        # absolute build-environment shebang. Only describe files we ship.
        # A wheel can also ship nested metadata for its own vendored packages.
        (record,) = [root / SITE / rel for rel in shipped if rel.count("/") == 1 and rel.endswith(".dist-info/RECORD")]
        with record.open(newline="") as source_record:
            rows = [row for row in csv.reader(source_record) if row[0] in shipped]
        check({row[0] for row in rows} == shipped, f"Incomplete RECORD for {package}")
        with record.open("w", newline="") as player_record:
            csv.writer(player_record, lineterminator="\n").writerows(sorted(rows))
    write(root / "packages.json", packages)


def extensions(racing, temp):
    for name in ("constraints", "riccati_core"):
        code = temp / f"{name}.c"
        binary = temp / (name + sysconfig.get_config_var("EXT_SUFFIX"))
        run(
            sys.executable,
            "-IB",
            "-m",
            "cython",
            "-3",
            "-X",
            "boundscheck=True,wraparound=True,initializedcheck=True",
            "-o",
            code,
            f"pilot/{name}.py",
            cwd=racing,
        )
        run(
            CLANG,
            *FLAGS,
            "-I",
            sysconfig.get_path("include"),
            "-bundle",
            "-undefined",
            "dynamic_lookup",
            "-ffile-prefix-map=" + str(temp) + "=.",
            code,
            "-o",
            binary,
        )
        check(str(temp).encode() not in binary.read_bytes(), "Build path leaked into extension")


def audit(contents):
    """Validate every arm64 Mach-O slice, deployment target and transitive load path."""
    launcher = contents / "MacOS/ApexRC"
    binaries = sorted(
        [launcher, contents / "Resources/player/bin/python3.11", *contents.rglob("*.so"), *contents.rglob("*.dylib")]
    )
    binary_set = set(binaries)
    records = {}
    for offset in range(0, len(binaries), 70):
        command = output("/usr/bin/otool", "-arch", "arm64", "-l", *binaries[offset : offset + 70])
        for line in command.splitlines():
            value = line.strip()
            if line.startswith(str(contents)) and line.endswith(":"):
                binary = Path(line.split(" (architecture")[0].removesuffix(":"))
                record = records[str(binary.relative_to(contents))] = {"loads": []}
                kind = ""
            elif value.startswith("cmd "):
                kind = value.split()[1]
            elif (kind == "LC_BUILD_VERSION" and value.startswith("minos ")) or (
                kind == "LC_VERSION_MIN_MACOSX" and value.startswith("version ")
            ):
                version = value.split()[1]
                check(tuple(map(int, version.split(".")[:2])) <= (14, 0), f"{binary} needs macOS {version}")
                record["minos"] = version
            elif value.startswith("name ") and kind.endswith("_DYLIB") and kind != "LC_ID_DYLIB":
                name = value[5:].split(" (offset")[0]
                if name.startswith("@loader_path/"):
                    linked = (binary.parent / name.removeprefix("@loader_path/")).resolve()
                    check(linked in binary_set, f"Unresolved {name} for {binary}")
                else:
                    check(
                        name.startswith(("/usr/lib/", "/System/Library/")), f"External dependency {name} for {binary}"
                    )
                record["loads"].append(name)
    check(len(records) == len(binaries) and all("minos" in item for item in records.values()), "Missing arm64 target")
    for relative, item in records.items():
        if relative.startswith("MacOS/") or "/pilot/" in relative:
            check(item["minos"] == TARGET, f"Wrong native target {relative}")
    return records


def launcher(contents, temp):
    exe = contents / "MacOS/ApexRC"
    exe.parent.mkdir()
    run(*OBJC, SRC / "Launcher.m", "-o", exe)
    resources = contents / "Resources"
    icons = temp / "Apex.iconset"
    icons.mkdir()
    html = (GAME / "web/index.html").read_text()
    svg = re.search(r'href="data:image/svg\+xml,([^"]+)"', html)[1]
    (temp / "apex.svg").write_text(unquote(svg))
    run(*OBJC, SRC / "Icon.m", "-o", temp / "icon")
    run(temp / "icon", temp / "apex.svg", icons)
    run("/usr/bin/iconutil", "-c", "icns", icons, "-o", resources / "Apex.icns")
    info = dict(
        CFBundleName="Apex RC",
        CFBundleDisplayName="Apex RC",
        CFBundleIdentifier="local.apexrc.player",
        CFBundleIconFile="Apex.icns",
        CFBundleExecutable="ApexRC",
        CFBundlePackageType="APPL",
        CFBundleShortVersionString=LOCK["release"].split("-")[0].removeprefix("v"),
        CFBundleVersion=LOCK["release"].rsplit(".", 1)[1],
        LSMinimumSystemVersion=TARGET,
        LSArchitecturePriority=["arm64"],
        NSHighResolutionCapable=True,
        NSPrincipalClass="NSApplication",
    )
    (contents / "Info.plist").write_bytes(plistlib.dumps(info))


def game(root, temp):
    # Work on tracked inputs only. npm ci and Vite operate on an isolated copy.
    for name in output("git", "ls-files", "backend", "tracks", "web").splitlines():
        file = Path(name)
        target = temp if file.parts[0] == "web" else root
        copy(GAME / file, target / file)
    web = temp / "web"
    run("npm", "ci", cwd=web)
    run("npm", "run", "build", cwd=web)
    shutil.copytree(temp / "backend/service/static", root / "backend/service/static")
    packages = json.loads((web / "package-lock.json").read_bytes())["packages"]
    notices = {}
    for name, spec in packages.items():
        if not name or spec.get("dev") or not (web / name).is_dir():
            continue
        notices[name] = {key: spec.get(key) for key in ("version", "integrity", "license")}
        for file in (web / name).iterdir():
            if file.is_file() and file.name.lower().startswith(("license", "licence", "notice", "copying", "ofl")):
                copy(file, root / "notices/web" / name / file.name)
    write(root / "web-packages.json", notices)
    # CPython and wheel license files are preserved by interpreter().


def package(app, engine):
    suffix = "" if engine == "cython" else "-jit"
    archive = app.parent / f"Apex-RC-macOS-arm64{suffix}.zip"
    with zipfile.ZipFile(archive, "x") as z:
        for file in sorted(app.rglob("*")):
            if not file.is_file():
                continue
            entry = zipfile.ZipInfo(str(file.relative_to(app.parent)), (2026, 1, 1, 0, 0, 0))
            mode = 0o755 if os.access(file, os.X_OK) else 0o644
            entry.external_attr = (0o100000 | mode) << 16
            entry.create_system = 3
            z.writestr(entry, file.read_bytes(), compress_type=zipfile.ZIP_DEFLATED, compresslevel=6)
    (app.parent / "SHA256SUMS").write_text(f"{sha(archive)}  {archive.name}\n")
    print(f"{archive}  {archive.stat().st_size:,} bytes  {sha(archive)}")


def build(engine, racing, out, cache):
    check(platform.system() == "Darwin" and platform.machine() == "arm64", "Native Apple Silicon macOS required")
    check(output("git", "rev-parse", "HEAD:vendor/racing") == LOCK["pin"], "Research pin moved")
    check(output("git", "rev-parse", "HEAD", cwd=racing) == LOCK["export"], "Unexpected exporter commit")
    check(
        not output(
            "git",
            "status",
            "--porcelain",
            "--",
            "backend",
            "tracks",
            "web",
            "local_player",
            "pyproject.toml",
            "uv.lock",
        ),
        "Commit build inputs before packaging",
    )
    check(not output("git", "status", "--porcelain", cwd=racing), "Dirty research checkout")
    out.mkdir(parents=True, exist_ok=True)
    app = out / "Apex RC.app"
    contents = app / "Contents"
    root = contents / "Resources/player"
    check(not app.exists(), "Choose an empty APEX_OUTPUT for each build")
    root.mkdir(parents=True)
    with tempfile.TemporaryDirectory(dir=cache) as workspace:
        temp = Path(workspace)
        launcher(contents, temp)
        interpreter(root, engine)
        game(root, temp)
        if engine == "cython":
            extensions(racing, temp)
        home = cache / "map-home"
        home.mkdir(exist_ok=True)
        run(
            cache / "export/bin/python",
            "-B",
            "-m",
            "pilot.export_runtime",
            root / "vendor/racing",
            "--engine",
            engine,
            "--native-dir",
            temp,
            cwd=racing,
            env={**os.environ, "HOME": str(home), "TMPDIR": str(temp)},
        )
        copy(SRC / "entry.py", root / "entry.py")
        native = audit(contents)
        write(root / "native.json", native)
        write(
            root / "build.json",
            dict(
                format=1,
                release=LOCK["release"],
                engine=engine,
                python=LOCK["python"],
                standalone=LOCK["standalone"],
                game=output("git", "rev-parse", "HEAD"),
                pin=LOCK["pin"],
                racing=LOCK["export"],
                flags=FLAGS,
                clang=output(CLANG, "--version").splitlines()[0],
                sdk=output("xcrun", "--show-sdk-version"),
                cython=md.version("cython") if engine == "cython" else None,
                node=output("node", "-v"),
                npm=output("npm", "-v"),
                uv=output("uv", "--version"),
                locks={p: sha(GAME / p) for p in ("local_player/uv.lock", "uv.lock", "web/package-lock.json")},
                files={str(f.relative_to(root)): sha(f) for f in root.rglob("*") if f.is_file()},
            ),
        )
        print(f"Validated {len(native)} arm64 binaries. Target macOS {TARGET}")
    package(app, engine)


if __name__ == "__main__":
    build(sys.argv[1], *(Path(path).resolve() for path in sys.argv[2:]))
