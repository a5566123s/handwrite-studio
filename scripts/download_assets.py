"""Install checksum-pinned resource archives or fetch missing files from a release."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess
import tarfile
from urllib.request import urlopen
from uuid import uuid4
import zipfile

ROOT = Path(__file__).resolve().parents[1]
ASSETS = ROOT / "assets"
VERSION = "v0.1.0-beta"


def release_url():
    if shutil.which("git"):
        result = subprocess.run(["git", "remote", "get-url", "origin"], cwd=ROOT, capture_output=True, text=True)
        match = re.fullmatch(r"(?:https://github.com/|git@github.com:)([\w.-]+/handwrite-studio)(?:\.git)?", result.stdout.strip())
        if match:
            return f"https://github.com/{match[1]}/releases/download/{VERSION}"
    return None


def verify(path, expected):
    with path.open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != expected:
            raise SystemExit(f"SHA-256 mismatch: {path.name}. Replace the archive before retrying.")


def install(name, path):
    if name.endswith(".zip"):
        with zipfile.ZipFile(path) as archive:
            for member in archive.infolist():
                target = (ASSETS / member.filename).resolve()
                if not target.is_relative_to(ASSETS / path.stem):
                    raise ValueError(member.filename)
                archive.extract(member, ASSETS)
    else:
        root = ROOT / "node_modules/@kurgm/kage-engine"
        with tarfile.open(path) as archive:
            for member in archive:
                if member.isfile():
                    target = (root / Path(member.name).relative_to("package")).resolve()
                    if not target.is_relative_to(root):
                        raise ValueError(member.name)
                    target.parent.mkdir(parents=True, exist_ok=True)
                    with archive.extractfile(member) as src, target.open("wb") as dest:
                        shutil.copyfileobj(src, dest)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--packs", type=Path, default=ASSETS / "cache")
    parser.add_argument("--base-url")
    parser.add_argument("--offline", action="store_true")
    args = parser.parse_args()
    args.packs.mkdir(parents=True, exist_ok=True)
    manifest = json.loads((ASSETS / "manifest.json").read_bytes())
    for name, expected in manifest.items():
        path = args.packs / name
        if not path.exists():
            base = ("https://registry.npmjs.org/@kurgm/kage-engine/-" if name.endswith(".tgz")
                    else args.base_url or release_url())
            if args.offline or not base:
                raise SystemExit(f"Missing {path}. Supply --packs or --base-url.")
            if not base.startswith("https://"):
                raise SystemExit("Use HTTPS for assets.")
            temporary = args.packs / (name + "." + uuid4().hex + ".part")
            try:
                with urlopen(base.rstrip("/") + "/" + name, timeout=90) as response, temporary.open("xb") as dest:
                    shutil.copyfileobj(response, dest)
                verify(temporary, expected)
                temporary.replace(path)
            finally:
                temporary.unlink(missing_ok=True)
        verify(path, expected)
    for name in manifest:
        print("Installing", name, flush=True)
        install(name, args.packs / name)


if __name__ == "__main__":
    main()
