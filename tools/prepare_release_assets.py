#!/usr/bin/env python3
"""Reconstruct and verify GitHub Release assets from committed `release/` files.

Goal:
    Rebuild deterministic GitHub Release attachment files (`sc-ko-<tag>-*`) and
    release metadata from the tracked files under `release/` (which exclude the
    gitignored `release/assets/` directory), verify all checksums and canonical
    INI constraints, and emit machine-readable metadata for CI draft-release
    uploads.

Behavior:
    - Reads `release/variants.json`, `release/build-manifest.json`,
      `release/base/global.ini`, and every `release/features/<id>.ini`.
    - Validates catalog and manifest schemas, then reconstructs the exact
      attachment files declared in `build-manifest.json` inside `release/assets/`
      (using deterministic `zip_ini_bytes` for `.zip` assets).
    - Generates `sc-ko-<tag>-release-notes.md` via `make_release._build_release_notes`
      for use as the GitHub Release body (not included in the upload asset list).
    - Runs `verify_release.verify(..., check_inputs=False, quiet=True)` to verify
      every canonical INI, entry count, SHA-256, `asset_sha256`, and base parity
      with `Data/Localization/korean_(south_korea)/global.ini`.
    - Formats release metadata matching the repository's patch release convention:
      title `<tag> (for <target_game_version>-<game_channel>)` and
      `prerelease = (game_channel != "LIVE")`.

Parameters (CLI):
    --root <PATH> (optional, default: repository root):
        Repository root containing `release/` and
        `Data/Localization/korean_(south_korea)/global.ini`.
    --json-out <PATH> (optional):
        Write release metadata JSON to this file instead of stdout.

Examples:
    python tools/prepare_release_assets.py
    python tools/prepare_release_assets.py --json-out release/assets/release-meta.json
"""

import argparse
import json
from pathlib import Path

from make_release import _build_release_notes
from scini.features import (
    Catalog, read_json_bytes, validate_manifest, zip_ini_bytes,
)
from verify_release import verify

ROOT = Path(__file__).resolve().parent.parent


def _build_asset_payload(raw_data: bytes, asset_name: str) -> bytes:
    if asset_name.endswith(".zip"):
        return zip_ini_bytes(raw_data)
    if asset_name.endswith(".ini"):
        return raw_data
    raise ValueError(f"Unsupported INI asset format: {asset_name}")


def prepare_assets(root: Path = ROOT) -> dict:
    """Reconstruct `release/assets/` from committed `release/` files and verify."""
    root = Path(root).resolve()
    release = root / "release"
    assets = release / "assets"

    catalog_data = (release / "variants.json").read_bytes()
    catalog = Catalog.from_bytes(catalog_data)
    manifest_data = (release / "build-manifest.json").read_bytes()
    manifest = validate_manifest(read_json_bytes(manifest_data), catalog)
    tag = manifest["tag"]

    assets.mkdir(parents=True, exist_ok=True)
    for stale in assets.glob(f"sc-ko-{tag}-*"):
        if stale.is_file():
            stale.unlink()

    catalog_asset = manifest["catalog"]["asset"]
    manifest_asset = f"sc-ko-{tag}-build-manifest.json"
    base_descriptor = manifest["base"]
    base_asset = base_descriptor["asset"]

    (assets / catalog_asset).write_bytes(catalog_data)
    (assets / manifest_asset).write_bytes(manifest_data)

    base_data = (release / base_descriptor["path"]).read_bytes()
    (assets / base_asset).write_bytes(_build_asset_payload(base_data, base_asset))

    ordered_ids = catalog.ordered_selection(catalog.by_id)
    upload_assets = [
        str(assets / base_asset),
        str(assets / catalog_asset),
        str(assets / manifest_asset),
    ]
    ordered_descriptors = {}
    for identifier in ordered_ids:
        descriptor = manifest["features"][identifier]
        feature_data = (release / descriptor["path"]).read_bytes()
        asset_name = descriptor["asset"]
        (assets / asset_name).write_bytes(_build_asset_payload(feature_data, asset_name))
        upload_assets.append(str(assets / asset_name))
        ordered_descriptors[identifier] = descriptor

    game_version = manifest["target_game_version"]
    game_channel = manifest.get("game_channel", "LIVE")
    game_build = manifest.get("game_build", "")
    metadata = {
        "target_game_version": game_version,
        "game_channel": game_channel,
        "game_build": game_build,
    }
    notes_path = assets / f"sc-ko-{tag}-release-notes.md"
    notes_path.write_bytes(
        _build_release_notes(
            tag,
            catalog,
            ordered_ids,
            metadata,
            base_asset,
            catalog_asset,
            ordered_descriptors,
        )
    )

    verify(root, check_inputs=False, quiet=True)

    return {
        "tag": tag,
        "name": f"{tag} (for {game_version}-{game_channel})",
        "prerelease": game_channel != "LIVE",
        "game_version": game_version,
        "game_channel": game_channel,
        "game_build": game_build,
        "notes_path": str(notes_path),
        "assets": upload_assets,
    }


def main():
    parser = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--root", type=Path, default=ROOT, help="Repository root containing release/")
    parser.add_argument("--json-out", type=Path, help="Optional path to write release metadata JSON")
    args = parser.parse_args()
    result = prepare_assets(args.root)
    payload = json.dumps(result, ensure_ascii=False, indent=2) + "\n"
    if args.json_out:
        args.json_out.parent.mkdir(parents=True, exist_ok=True)
        args.json_out.write_text(payload, encoding="utf-8")
    else:
        print(payload, end="")


if __name__ == "__main__":
    main()
