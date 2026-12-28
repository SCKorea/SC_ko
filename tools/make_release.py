#!/usr/bin/env python3
"""Build, stage, verify, and promote a Star Citizen Korean release candidate.

Goal:
    Generate one canonical feature-free base translation (`global.ini`) plus
    all catalog-driven independent feature suffix files (`release/features/<id>.ini`),
    package GitHub Release attachment candidates (including a deterministic
    `sc-ko-<tag>-base.zip`), and verify the complete staging tree before
    promoting it into the target root.

Behavior:
    - Validates the new release tag (rejecting tags that already exist in Git)
      and the schema-2 catalog at `release/variants.json`.
    - Reads the installed game version/build for the selected channel and
      verifies the local DataForge cache when any registered catalog generator
      declares a DataForge dependency.
    - Reads each input file (`Data/Localization/english/global.ini`,
      `Weblate/ko/global.ini`, generator-declared extra inputs such as
      `tools/locations.txt`, and optional `tools/leading_trailing_space_info.pkl`)
      once to record SHA-256 checksums and parse source/translation data.
    - Builds the base translation and generates all independent suffix files,
      writes all outputs plus `build-manifest.json` and a release-notes draft
      into an isolated temporary staging directory, and runs `verify_release.verify`
      against staging (re-checking input hashes and canonical/asset integrity).
    - Atomically swaps staged outputs into `release/` and
      `Data/Localization/korean_(south_korea)/global.ini`, moving any previous
      `release/assets/` to `release/old_assets/` (deleting any prior
      `release/old_assets/`), preserving other replaced outputs under
      `release/local/backups/`, and restoring everything on error.
    - Strictly local: never creates/pushes Git tags, contacts Weblate/GitHub,
      or modifies the game installation directory.

Parameters (CLI):
    --tag <TAG> (required):
        New single release tag (matching `[A-Za-z0-9][A-Za-z0-9._-]*`).
        Must not already exist in the repository's Git tags.
    --game-version <MAJOR.MINOR.PATCH> (optional):
        Target Star Citizen version recorded in metadata and release notes
        (e.g. `5.0.0`, `4.10.3`). When omitted, parsed automatically from
        the installed channel's `data_version` prefix.
    --expected-build <BUILD> (optional):
        Guard value checked against the detected game build. Accepts either
        the build number alone (`13416434`) or the full `version_build`
        string (`500_13416434`).
    --channel <CHANNEL> (optional):
        Override the game channel (`LIVE`, `PTU`, `EPTU`, `TECH-PREVIEW`,
        `HOTFIX`) for this invocation without editing `tools/sc_config.py`.
    --output-root <PATH> (optional, default: repository root):
        Destination root where `release/` and `Data/Localization/...` outputs
        are promoted. Inputs are still read from this repository.

Examples:
    # Run from NEWTRY/tools inside WSL with ../.venv activated:
    python make_release.py --tag 0.70.0 --game-version 5.0.0 --expected-build 500_13416434

    # Override channel temporarily without changing tools/sc_config.py:
    python make_release.py --tag 0.70.0 --channel LIVE --expected-build 13416434

    # Build an isolated release candidate into a separate directory:
    python make_release.py --tag 0.70.0-rc1 --output-root /tmp/sc-ko-candidate
"""

import argparse
from pathlib import Path
import pickle
import shutil
import tempfile
import uuid

from scini.features import (
    Catalog, ini_bytes, json_bytes, read_ini_bytes, sha256,
    validate_manifest, validate_tag, zip_ini_bytes,
)

ROOT = Path(__file__).resolve().parent.parent
GAME_RELATIVE = Path("Data/Localization/korean_(south_korea)/global.ini")
SOURCE_RELATIVE = "Data/Localization/english/global.ini"
TRANSLATION_RELATIVE = "Weblate/ko/global.ini"
SPACING_RELATIVE = "tools/leading_trailing_space_info.pkl"


def _descriptor(path, asset, data, *, count=None, asset_data=None):
    result = {"path": path, "asset": asset, "sha256": sha256(data)}
    if asset_data is not None:
        result["asset_sha256"] = sha256(asset_data)
    if count is not None:
        result["entries"] = count
    return result


def _write_staging_file(path: Path, data: bytes):
    """Write directly inside an isolated staging directory (promoted atomically later)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)


def _build_release_notes(
    tag: str,
    catalog: Catalog,
    ordered_ids: tuple[str, ...],
    metadata: dict,
    base_asset: str,
    catalog_asset: str,
    feature_descriptors: dict[str, dict],
) -> bytes:
    features_by_id = catalog.by_id
    notes = [
        f"# {tag} ({metadata['target_game_version']}-{metadata['game_channel']})", "",
        f"- 게임 빌드: {metadata['game_build']}", "",
        "## 번역 변경", "", "- [작성] 이번 번역 변경 사항을 적습니다.", "",
        "## 부가기능", "",
        "기본 번역에 선택한 기능을 우선순위 순서로 연결하여 설치합니다.", "",
        "기본 번역은 global.ini 하나를 담은 ZIP으로 배포합니다. 패처는 INI와 ZIP을 모두 지원합니다.", "",
    ]
    for identifier in ordered_ids:
        feature = features_by_id[identifier]
        notes.extend((f"### {feature.name}", f"- {feature.description}", ""))
    defaults = ", ".join(catalog.ordered_selection(catalog.default_selection)) or "없음"
    notes.extend((f"기본 선택: {defaults}", "", "## 첨부 파일", ""))
    attachments = [base_asset, catalog_asset, f"sc-ko-{tag}-build-manifest.json"]
    attachments.extend(descriptor["asset"] for descriptor in feature_descriptors.values())
    notes.extend(f"- {name}" for name in attachments)
    return ("\n".join(notes) + "\n").encode("utf-8")


def _remove_path(path: Path):
    if path.is_symlink() or path.is_file():
        path.unlink()
    elif path.is_dir():
        shutil.rmtree(path)


def _promote_candidate(staging: Path, root: Path):
    """Replace managed outputs; move previous assets to `release/old_assets` and retain other backups."""
    relative_targets = [
        Path("release/base"), Path("release/features"), Path("release/assets"),
        Path("release/variants.json"), Path("release/build-manifest.json"), GAME_RELATIVE,
    ]
    backup = root / "release/local/backups" / uuid.uuid4().hex
    moved = []
    try:
        for relative in relative_targets:
            source, target, previous = staging / relative, root / relative, backup / relative
            had_previous = target.exists()
            if had_previous:
                previous.parent.mkdir(parents=True, exist_ok=True)
                target.replace(previous)
            moved.append((target, previous, had_previous, False))
            target.parent.mkdir(parents=True, exist_ok=True)
            source.replace(target)
            moved[-1] = (target, previous, had_previous, True)
    except Exception:
        for target, previous, had_previous, installed in reversed(moved):
            if installed and target.exists():
                failed = backup / "failed" / target.relative_to(root)
                failed.parent.mkdir(parents=True, exist_ok=True)
                target.replace(failed)
            if had_previous and previous.exists():
                previous.replace(target)
        raise
    previous_assets = backup / "release/assets"
    if previous_assets.exists():
        old_assets = root / "release/old_assets"
        if old_assets.exists() or old_assets.is_symlink():
            _remove_path(old_assets)
        previous_assets.replace(old_assets)
        print(f"Previous release assets moved to {old_assets}")
    legacy = root / "release/variants"
    if legacy.is_dir():
        previous = backup / "release/variants"
        previous.parent.mkdir(parents=True, exist_ok=True)
        legacy.replace(previous)
    if backup.exists():
        backup_release = backup / "release"
        if backup_release.is_dir() and not any(backup_release.iterdir()):
            backup_release.rmdir()
        if not any(backup.iterdir()):
            backup.rmdir()
        else:
            print(f"Previous generated outputs retained at {backup}")


def package_release(root: Path, tag: str, catalog: Catalog, base: bytes,
                    parts: dict[str, bytes], metadata: dict, inputs: dict[str, str],
                    *, input_root: Path | None = None) -> dict:
    """Package pre-generated data, including small fixtures or real inputs."""
    from verify_release import verify

    root = Path(root).resolve()
    input_root = Path(input_root or root).resolve()
    validate_tag(tag)
    base_entries = read_ini_bytes(base, label="base")
    if ini_bytes(base_entries) != base:
        raise ValueError("Base must use canonical UTF-8 BOM and LF")
    features_by_id = catalog.by_id
    if set(parts) != set(features_by_id):
        raise ValueError("Generated feature IDs differ from the catalog")
    ordered_ids = catalog.ordered_selection(features_by_id)
    base_keys = base_entries.keys()
    validated_parts = {}
    for identifier in ordered_ids:
        data = parts[identifier]
        entries = read_ini_bytes(data, label=identifier, allow_empty=True)
        if ini_bytes(entries) != data or entries.keys() - base_keys:
            raise ValueError(f"Invalid feature suffix file: {identifier}")
        validated_parts[identifier] = (data, len(entries))

    root.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="sc-ko-candidate-", dir=root) as directory:
        staging = Path(directory)
        release = staging / "release"
        assets = release / "assets"
        (release / "base").mkdir(parents=True)
        (release / "features").mkdir()
        assets.mkdir()

        catalog_data = json_bytes(catalog.definition)
        catalog_asset = f"sc-ko-{tag}-variants.json"
        base_asset = f"sc-ko-{tag}-base.zip"
        base_zip = zip_ini_bytes(base)
        _write_staging_file(release / "variants.json", catalog_data)
        _write_staging_file(assets / catalog_asset, catalog_data)
        _write_staging_file(release / "base/global.ini", base)
        _write_staging_file(assets / base_asset, base_zip)
        _write_staging_file(staging / GAME_RELATIVE, base)

        feature_descriptors = {}
        for identifier in ordered_ids:
            data, entry_count = validated_parts[identifier]
            path, asset = f"features/{identifier}.ini", f"sc-ko-{tag}-{identifier}.ini"
            _write_staging_file(release / path, data)
            _write_staging_file(assets / asset, data)
            feature_descriptors[identifier] = _descriptor(path, asset, data, count=entry_count)

        manifest = {
            "schema_version": 2, "tag": tag, **metadata, "inputs": inputs,
            "catalog": _descriptor("variants.json", catalog_asset, catalog_data),
            "base": _descriptor("base/global.ini", base_asset, base,
                                count=len(base_entries), asset_data=base_zip),
            "features": feature_descriptors,
        }
        validate_manifest(manifest, catalog, tag)
        manifest_data = json_bytes(manifest)
        _write_staging_file(release / "build-manifest.json", manifest_data)
        _write_staging_file(assets / f"sc-ko-{tag}-build-manifest.json", manifest_data)
        _write_staging_file(
            assets / f"sc-ko-{tag}-release-notes.md",
            _build_release_notes(
                tag, catalog, ordered_ids, metadata,
                base_asset, catalog_asset, feature_descriptors,
            ),
        )
        verify(staging, input_root=input_root, quiet=True)
        _promote_candidate(staging, root)
    print(f"Release candidate {tag}: one base, {len(parts)} feature files, and two metadata files")
    print(f"Review {root / 'release/assets'} before attaching the assets to one GitHub Release.")
    return manifest


def _resolve_game_version(raw_version: str) -> str:
    if len(raw_version) == 3 and raw_version.isdigit():
        return f"{raw_version[0]}.{int(raw_version[1])}.{int(raw_version[2])}"
    if len(raw_version) in (4, 5) and raw_version.isdigit():
        return f"{raw_version[0]}.{int(raw_version[1:3])}.{int(raw_version[3:])}"
    raise ValueError(f"Unexpected game version format: {raw_version}")


def build(tag, game_version=None, expected_build=None, *, output_root=ROOT, channel=None):
    from git import Repo
    import scini.getter as getter
    import scini.parser as parser
    from scini.feature_generators import (
        GenerationContext, generate_features, required_input_paths,
        requires_dataforge, validate_generators,
    )
    from sc_config import SC_CHANNEL

    validate_tag(tag)
    if tag in Repo(ROOT).tags:
        raise ValueError(f"Tag already exists: {tag}")
    catalog = Catalog.from_bytes((ROOT / "release/variants.json").read_bytes())
    validate_generators(catalog)
    channel = getter.SC_Channel(channel) if channel else SC_CHANNEL
    version = getter.get_versioninfo(channel)
    if "UNKNOWN" in version or "_" not in version:
        raise ValueError("Game build is unknown; check the configured channel")
    raw_version, build_number = version.split("_", 1)
    if game_version is None:
        game_version = _resolve_game_version(raw_version)
    if expected_build is not None and expected_build not in (build_number, version):
        raise ValueError(f"Expected build {expected_build}, found {version}")

    dataforge = ROOT / "Data/Datacore/archive" / version
    if requires_dataforge(catalog) and not (dataforge / "libs/foundry/records").is_dir():
        raise FileNotFoundError(f"DataForge cache missing for {channel.value} {version}: {dataforge}")

    extra_input_paths = required_input_paths(catalog)
    input_paths = [SOURCE_RELATIVE, TRANSLATION_RELATIVE, *extra_input_paths]
    if parser.SPACING_FILE.exists():
        input_paths.append(SPACING_RELATIVE)

    # Read each input file once for both checksum recording and parsing.
    raw_inputs = {path: (ROOT / path).read_bytes() for path in input_paths}
    inputs = {path: sha256(data) for path, data in raw_inputs.items()}
    original = read_ini_bytes(raw_inputs[SOURCE_RELATIVE], label="English source")
    translated = parser.parse_weblate_bytes(raw_inputs[TRANSLATION_RELATIVE])
    spacing = pickle.loads(raw_inputs[SPACING_RELATIVE]) if SPACING_RELATIVE in raw_inputs else {}
    feature_inputs = {path: raw_inputs[path] for path in extra_input_paths}
    del raw_inputs

    base = ini_bytes(parser.build_game_data(translated, original, spacing))
    parts = generate_features(
        catalog,
        GenerationContext(original, translated, dataforge, repo_root=ROOT, input_bytes=feature_inputs),
    )
    metadata = {
        "target_game_version": game_version, "game_channel": channel.value,
        "game_build": build_number, "data_version": version,
    }
    return package_release(output_root, tag, catalog, base, parts, metadata, inputs, input_root=ROOT)


def main():
    parser = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--tag", required=True, help="New single release tag")
    parser.add_argument("--game-version", help="Target game version major.minor.patch")
    parser.add_argument("--expected-build", help="Require the build number or complete version_build")
    parser.add_argument("--channel", help="Override this build's channel without changing sc_config.py")
    parser.add_argument("--output-root", type=Path, default=ROOT, help="Candidate root; defaults to this repository")
    args = parser.parse_args()
    build(args.tag, args.game_version, args.expected_build, output_root=args.output_root, channel=args.channel)


if __name__ == "__main__":
    main()
