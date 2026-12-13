"""Archive a published Gravity CLI release with python -m gravity_eval.snapshots VERSION."""
import base64
import hashlib
import io
import json
from pathlib import Path
import re
import tarfile
from tempfile import TemporaryDirectory
from urllib.request import urlopen

DIRECTORY = Path(__file__).resolve().parents[1] / "cli-snapshots"
PACKAGE = "@gravity-ai/tracking"


def versions():
    return sorted(p.parent.name for p in DIRECTORY.glob("*/integrity.txt"))


def verify(version, data, integrity):
    digest = base64.b64encode(hashlib.sha512(data).digest()).decode()
    if integrity != "sha512-" + digest:
        raise ValueError(f"Integrity mismatch for Gravity CLI {version}.")
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as archive:
        manifest = json.load(archive.extractfile("package/package.json"))
    if (manifest["name"], manifest["version"]) != (PACKAGE, version):
        raise ValueError("CLI package identity mismatch.")


def snapshot(version):
    if version not in versions():
        raise ValueError(f"Archive CLI {version} with python -m gravity_eval.snapshots first.")
    folder = DIRECTORY / version
    data = (folder / "tracking.tgz").read_bytes()
    integrity = (folder / "integrity.txt").read_text().strip()
    verify(version, data, integrity)
    return data, integrity


def archive_version(version):
    if not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+(?:[-+][0-9A-Za-z.+-]+)?", version):
        raise ValueError("An exact version is required.")
    if version in versions():
        snapshot(version)
        return
    with urlopen(f"https://registry.npmjs.org/@gravity-ai%2ftracking/{version}", timeout=30) as response:
        dist = json.load(response)["dist"]
    with urlopen(dist["tarball"], timeout=30) as response:
        data = response.read()
    verify(version, data, dist["integrity"])
    with TemporaryDirectory(dir=DIRECTORY) as temporary:
        folder = Path(temporary) / version
        folder.mkdir()
        (folder / "tracking.tgz").write_bytes(data)
        (folder / "integrity.txt").write_text(dist["integrity"] + "\n")
        folder.rename(DIRECTORY / version)


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("version")
    archive_version(parser.parse_args().version)
