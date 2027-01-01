"""A declaration of a license does not prove a distribution includes its text."""

import hashlib
import runpy
from pathlib import Path

import pytest

TOOLS = Path(__file__).resolve().parents[1] / "local_player"


def test_notice_is_present_nonempty_and_matches_manifest(tmp_path):
    notices = runpy.run_path(str(TOOLS / "inventory.py"))["notice_paths"]
    package = tmp_path / "sample.dist-info"
    package.mkdir()
    path = package / "licenses" / "LICENSE"
    key = path.relative_to(tmp_path).as_posix()
    manifest = {key: hashlib.sha256(b"notice").hexdigest()}
    with pytest.raises(ValueError, match="No license"):
        notices(tmp_path, package, manifest)
    path.parent.mkdir()
    for text in (b"", b"modified"):
        path.write_bytes(text)
        with pytest.raises(ValueError, match="mismatched"):
            notices(tmp_path, package, manifest)
    path.write_bytes(b"notice")
    assert notices(tmp_path, package, manifest) == [key]


def test_unknown_notice_archive_cannot_be_unpacked(tmp_path):
    stage = runpy.run_path(str(TOOLS / "supplement.py"))["stage"]
    source = tmp_path / "other.tar.zst"
    source.write_bytes(b"wrong archive")
    output = tmp_path / "out"
    with pytest.raises(ValueError, match="digest"):
        stage(source, tmp_path / "AMD", tmp_path / "uvloop", output)
    assert not output.exists()
