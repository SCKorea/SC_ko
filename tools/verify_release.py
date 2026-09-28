#!/usr/bin/env python3
"""Verify a locally generated four-variant release candidate without publishing it."""

import argparse
import hashlib
import json
import re
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RELEASE = ROOT / "release"
ZIP_ENTRY = "data/Localization/korean_(south_korea)/global.ini"
IDS = ("standard", "bp", "cd", "all")


def digest(data):
    return hashlib.sha256(data).hexdigest()


def verify(root=ROOT):
    release = root / "release"
    manifest = json.loads((release / "build-manifest.json").read_text(encoding="utf-8"))
    definition = json.loads((release / "variants.json").read_text(encoding="utf-8"))
    if tuple(variant["id"] for variant in definition["variants"]) != IDS:
        raise ValueError("Unexpected variant catalog")
    if manifest["zip_entry"] != ZIP_ENTRY or set(manifest["variants"]) != set(IDS):
        raise ValueError("Unexpected release manifest")
    tag = manifest["tag"]
    if not tag or "/" in tag or "\\" in tag:
        raise ValueError("Invalid release tag")
    if not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", manifest["target_game_version"]):
        raise ValueError("Invalid target game version")

    for name in IDS:
        ini = (release / "variants" / f"global_{name}.ini").read_bytes()
        asset = (release / "assets" / f"sc-ko-{tag}-{name}.zip").read_bytes()
        hashes = manifest["variants"][name]
        if digest(ini) != hashes["ini_sha256"] or digest(asset) != hashes["asset_sha256"]:
            raise ValueError(f"Checksum mismatch: {name}")
        with zipfile.ZipFile(release / "assets" / f"sc-ko-{tag}-{name}.zip") as archive:
            if archive.namelist() != [ZIP_ENTRY] or archive.read(ZIP_ENTRY) != ini:
                raise ValueError(f"Invalid ZIP contents: {name}")

    default = (root / "Data/Localization/korean_(south_korea)/global.ini").read_bytes()
    if default != (release / "variants/global_standard.ini").read_bytes():
        raise ValueError("Default global.ini differs from standard")
    for key, path in (("source_sha256", root / "Data/Localization/english/global.ini"),
                      ("translation_sha256", root / "Weblate/ko/global.ini")):
        if digest(path.read_bytes()) != manifest[key]:
            raise ValueError(f"Input changed since release build: {path}")
    print(f"Verified release candidate {tag}: four variants and four ZIP assets")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=ROOT, help="Repository root")
    args = parser.parse_args()
    verify(args.root)


if __name__ == "__main__":
    main()
