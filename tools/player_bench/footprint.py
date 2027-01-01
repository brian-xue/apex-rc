"""Reconcile extracted payload bytes to ZIP members, native components and wheel RECORDs."""

import argparse
import csv
import hashlib
import json
import zipfile
from collections import Counter, defaultdict
from pathlib import Path


def measure(app, archive):
    player = app / "Contents/Resources/player"
    site = player / "lib/python3.11/site-packages"
    owners = {}
    for record in sorted(site.glob("*.dist-info/RECORD")):
        name = record.parent.name.split("-")[0].replace("_", "-")
        with record.open() as f:
            for path, *_ in csv.reader(f):
                assert not Path(path).is_absolute() and ".." not in Path(path).parts, path
                assert (site / path).is_file(), path
                owners.setdefault(site / path, name)

    def component(file):
        if file.is_relative_to(site):
            return "wheel/" + owners[file]
        if not file.is_relative_to(player):
            return "macOS launcher, icon, plist"
        key = str(file.relative_to(player))
        for prefix, label in (
            ("lib/", "Python standard library"),
            ("bin/", "CPython binary"),
            ("backend/service/static/", "web client"),
            ("backend/", "game"),
            ("tracks/", "game"),
            ("vendor/racing/maps/", "maps"),
            ("vendor/racing/policies/", "policies"),
            ("vendor/racing/pilot/", "compiled kernels" if key.endswith(".so") else "pilot code"),
            ("vendor/racing/", "line files, gates, manifests"),
        ):
            if key.startswith(prefix):
                return label
        return "metadata, launcher entry and notices"

    groups = defaultdict(Counter)
    seen = set()
    with zipfile.ZipFile(archive) as zipped:
        files = set()
        for file in app.rglob("*"):
            if not file.is_file():
                continue
            key = str(file.relative_to(app.parent))
            info = zipped.getinfo(key)
            files.add(key)
            assert file.read_bytes() == zipped.read(key), key
            assert file.stat().st_mode & 0o111 == (info.external_attr >> 16) & 0o111, key
            st = file.stat()
            group = groups[component(file)]
            group.update(compressed=info.compress_size, files=1)
            inode = (st.st_dev, st.st_ino)
            if inode not in seen:
                group.update(logical=st.st_size, allocated=st.st_blocks * 512)
                seen.add(inode)
        assert len(files) == len(zipped.namelist())
    total = sum(groups.values(), Counter())
    return dict(
        components=groups,
        total=total,
        archive=archive.stat().st_size,
        zip_overhead=archive.stat().st_size - total["compressed"],
        sha256=hashlib.sha256(archive.read_bytes()).hexdigest(),
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("app", type=Path)
    parser.add_argument("archive", type=Path)
    args = parser.parse_args()
    print(json.dumps(measure(args.app, args.archive), indent=2, sort_keys=True))
