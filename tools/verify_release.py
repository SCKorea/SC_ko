#!/usr/bin/env python3
"""Verify a base-and-suffix release candidate without publishing it."""

import argparse
from pathlib import Path, PurePosixPath

from scini.features import (
    Catalog, HASH_PATTERN, compose_bytes, ini_bytes, read_ini_asset_bytes, read_ini_bytes,
    read_json_bytes, sha256, validate_manifest,
)

ROOT = Path(__file__).resolve().parent.parent
SOURCE_RELATIVE = "Data/Localization/english/global.ini"
TRANSLATION_RELATIVE = "Weblate/ko/global.ini"


def verify(root=ROOT, *, input_root=None, check_inputs=True, quiet=False):
    root = Path(root)
    input_root = Path(input_root or root)
    release = root / "release"
    catalog_data = (release / "variants.json").read_bytes()
    catalog = Catalog.from_bytes(catalog_data)
    manifest_data = (release / "build-manifest.json").read_bytes()
    manifest = validate_manifest(read_json_bytes(manifest_data), catalog)
    tag = manifest["tag"]
    if sha256(catalog_data) != manifest["catalog"]["sha256"]:
        raise ValueError("Catalog changed since generation")
    assets = release / "assets"
    if (assets / manifest["catalog"]["asset"]).read_bytes() != catalog_data:
        raise ValueError("Catalog asset differs from the verified catalog")
    manifest_asset = f"sc-ko-{tag}-build-manifest.json"
    if (assets / manifest_asset).read_bytes() != manifest_data:
        raise ValueError("Manifest asset differs from the verified manifest")
    parts = {}
    base = None
    for identifier, descriptor in [("base", manifest["base"]), *manifest["features"].items()]:
        data = (release / descriptor["path"]).read_bytes()
        entries = read_ini_bytes(data, label=identifier, allow_empty=identifier != "base")
        if sha256(data) != descriptor["sha256"] or len(entries) != descriptor["entries"]:
            raise ValueError(f"Checksum or entry count mismatch: {identifier}")
        if ini_bytes(entries) != data:
            raise ValueError(f"Noncanonical INI: {identifier}")
        asset_data = (assets / descriptor["asset"]).read_bytes()
        if sha256(asset_data) != descriptor.get("asset_sha256", descriptor["sha256"]):
            raise ValueError(f"Asset checksum mismatch: {identifier}")
        if read_ini_asset_bytes(asset_data, descriptor["asset"]) != data:
            raise ValueError(f"Asset differs from the generated file: {identifier}")
        if identifier == "base":
            base = data
        else:
            parts[identifier] = data
    assert base is not None
    if {path.name for path in (release / "features").glob("*.ini")} != {
            f"{identifier}.ini" for identifier in catalog.by_id}:
        raise ValueError("Stale or missing feature files")
    expected_assets = {
        manifest["base"]["asset"], manifest["catalog"]["asset"], manifest_asset,
        f"sc-ko-{tag}-release-notes.md",
        *(descriptor["asset"] for descriptor in manifest["features"].values()),
    }
    if {path.name for path in assets.glob(f"sc-ko-{tag}-*")} != expected_assets:
        raise ValueError("Stale or missing release assets")
    if (root / "Data/Localization/korean_(south_korea)/global.ini").read_bytes() != base:
        raise ValueError("Default game file differs from the base translation")
    inputs = manifest.get("inputs")
    if not isinstance(inputs, dict) or not {SOURCE_RELATIVE, TRANSLATION_RELATIVE} <= inputs.keys():
        raise ValueError("Missing input hashes")
    for relative, digest in inputs.items():
        if not isinstance(relative, str):
            raise ValueError("Invalid input path")
        path = PurePosixPath(relative)
        if "\\" in relative or path.is_absolute() or ".." in path.parts or str(path) != relative:
            raise ValueError(f"Invalid input path: {relative}")
        if not isinstance(digest, str) or not HASH_PATTERN.fullmatch(digest):
            raise ValueError(f"Invalid input checksum: {relative}")
        if check_inputs and sha256((input_root / relative).read_bytes()) != digest:
            raise ValueError(f"Input changed since release build: {relative}")
    if check_inputs:
        original = read_ini_bytes((input_root / SOURCE_RELATIVE).read_bytes(), label="source")
        if read_ini_bytes(base).keys() != original.keys():
            raise ValueError("Base keys differ from the source")
    for identifiers in ((), catalog.default_selection, tuple(catalog.by_id)):
        compose_bytes(base, catalog, parts, identifiers,
                      warning_sink=lambda message: None if quiet else print(f"경고: {message}"))
    if not quiet:
        print(f"Verified {tag}: one base, {len(parts)} suffix files, and matching release assets")
    return manifest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=ROOT, help="Candidate root")
    parser.add_argument("--input-root", type=Path, help="Original input repository for an isolated candidate")
    args = parser.parse_args()
    verify(args.root, input_root=args.input_root)


if __name__ == "__main__":
    main()
