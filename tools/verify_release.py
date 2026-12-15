#!/usr/bin/env python3
"""Verify a staged or promoted base-and-suffix release candidate.

Goal:
    Validate that every metadata file, base translation, independent feature
    suffix file, GitHub Release attachment (`.ini` or `.zip`), and recorded
    input checksum in a release candidate is intact, canonical, complete, and
    ready for publication or local composition.

Behavior:
    - Reads and validates `release/variants.json` (schema 2) and
      `release/build-manifest.json`, ensuring manifest and catalog assets in
      `release/assets/` match byte-for-byte.
    - Verifies `release/base/global.ini` and every `release/features/<id>.ini`
      for strict UTF-8 INI syntax, canonical UTF-8 BOM + LF bytes, entry count,
      and SHA-256 digest.
    - Verifies every attachment in `release/assets/` against `asset_sha256`
      (or `sha256` for direct INIs) and confirms the direct INI or sole inner
      INI of a `.zip` asset matches its generated local INI byte-for-byte.
    - Rejects stale or missing feature files in `release/features/` and stale
      or missing `sc-ko-<tag>-*` files in `release/assets/`, and checks that
      `Data/Localization/korean_(south_korea)/global.ini` matches `release/base/global.ini`.
    - Validates all recorded `inputs` paths and SHA-256 digests against
      `--input-root` and verifies base keys match `Data/Localization/english/global.ini`
      (when `check_inputs=True`, the CLI default).
    - Confirms every feature suffix only references known base keys and validates
      empty (`()`), default (`default_selection`), and all-feature selections,
      printing priority-tie warnings when not quiet.
    - Read-only: modifies no files and performs no network or Git operations.

Parameters (CLI):
    --root <PATH> (optional, default: repository root):
        Candidate root containing `release/` and
        `Data/Localization/korean_(south_korea)/global.ini`.
    --input-root <PATH> (optional, default: same as `--root`):
        Repository root holding the original input files recorded in
        `manifest["inputs"]`. Pass this when verifying an isolated candidate
        built with `make_release.py --output-root <PATH>`.

Examples:
    # Verify the release candidate in this repository (from NEWTRY/tools):
    python verify_release.py

    # Verify an isolated candidate against this repository's inputs:
    python verify_release.py --root /tmp/sc-ko-candidate --input-root ..
"""

import argparse
from pathlib import Path, PurePosixPath

from scini.features import (
    Catalog, HASH_PATTERN, ini_bytes, read_ini_asset_bytes, read_ini_bytes,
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
    features_by_id = catalog.by_id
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
    base = None
    base_entries = None
    part_entries = {}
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
            base_entries = entries
        else:
            part_entries[identifier] = entries
    assert base is not None and base_entries is not None
    if {path.name for path in (release / "features").glob("*.ini")} != {
            f"{identifier}.ini" for identifier in features_by_id}:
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
    source_bytes = None
    for relative, digest in inputs.items():
        if not isinstance(relative, str):
            raise ValueError("Invalid input path")
        path = PurePosixPath(relative)
        if "\\" in relative or path.is_absolute() or ".." in path.parts or str(path) != relative:
            raise ValueError(f"Invalid input path: {relative}")
        if not isinstance(digest, str) or not HASH_PATTERN.fullmatch(digest):
            raise ValueError(f"Invalid input checksum: {relative}")
        if check_inputs:
            raw = (input_root / relative).read_bytes()
            if sha256(raw) != digest:
                raise ValueError(f"Input changed since release build: {relative}")
            if relative == SOURCE_RELATIVE:
                source_bytes = raw
    if check_inputs:
        assert source_bytes is not None
        original = read_ini_bytes(source_bytes, label="source")
        if base_entries.keys() != original.keys():
            raise ValueError("Base keys differ from the source")
    base_keys = base_entries.keys()
    for identifier, entries in part_entries.items():
        unknown = entries.keys() - base_keys
        if unknown:
            raise ValueError(f"Feature {identifier} has unknown base keys: {', '.join(sorted(unknown))}")
    for identifiers in ((), catalog.default_selection, tuple(features_by_id)):
        selected = catalog.ordered_selection(identifiers)
        for message in catalog.priority_warnings(selected):
            if not quiet:
                print(f"경고: {message}")
    if not quiet:
        print(f"Verified {tag}: one base, {len(part_entries)} suffix files, and matching release assets")
    return manifest


def main():
    parser = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--root", type=Path, default=ROOT, help="Candidate root")
    parser.add_argument("--input-root", type=Path, help="Original input repository for an isolated candidate")
    args = parser.parse_args()
    verify(args.root, input_root=args.input_root)


if __name__ == "__main__":
    main()
