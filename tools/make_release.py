#!/usr/bin/env python3
"""Build a single-tag release candidate with four deterministic ZIP assets.

Run from tools/: python make_release.py --tag <new-tag>
The command does not create a tag or publish a GitHub Release.
"""

import argparse
import hashlib
import json
import re
import shutil
import tempfile
import zipfile
from pathlib import Path

from git import Repo

import scini.getter
import scini.parser
from sc_config import SC_CHANNEL

ROOT = Path(__file__).resolve().parent.parent
RELEASE_DIR = ROOT / "release"
VARIANTS_DIR = RELEASE_DIR / "variants"
ASSETS_DIR = RELEASE_DIR / "assets"
GAME_FILE = ROOT / "Data/Localization/korean_(south_korea)/global.ini"
ZIP_ENTRY = "data/Localization/korean_(south_korea)/global.ini"
FIELDS = {
    "bp": ["blueprint_tag", "blueprints"],
    "rep": ["reputation"],
    "detail": ["engagement_type", "mission_type", "difficulty", "spawns", "turrets"],
    "cd": ["cooldown"],
}


def sha256(path):
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def validate_ini(path, expected_keys):
    if path.stat().st_size < 4:
        raise ValueError(f"Empty variant: {path}")
    found = set()
    with path.open("r", encoding="utf-8-sig") as stream:
        for line in stream:
            key, separator, _ = line.partition("=")
            if not separator or not key or key in found:
                raise ValueError(f"Invalid or duplicate key in {path}: {key}")
            found.add(key)
    if found != expected_keys:
        raise ValueError(f"Missing or unexpected keys in {path}")


def make_zip(source, output):
    info = zipfile.ZipInfo(ZIP_ENTRY, (1980, 1, 1, 0, 0, 0))
    info.compress_type = zipfile.ZIP_DEFLATED
    info.external_attr = 0o644 << 16
    with zipfile.ZipFile(output, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
        archive.writestr(info, source.read_bytes(), compress_type=zipfile.ZIP_DEFLATED, compresslevel=9)
    with zipfile.ZipFile(output) as archive:
        if archive.namelist() != [ZIP_ENTRY] or archive.read(ZIP_ENTRY) != source.read_bytes():
            raise ValueError(f"Invalid asset ZIP: {output}")


def build(tag, game_version, expected_build=None):
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", tag):
        raise ValueError("Tag contains unsupported characters")
    if not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", game_version):
        raise ValueError("Game version must have the form major.minor.patch")
    repo = Repo(ROOT)
    if tag in repo.tags:
        raise ValueError(f"Tag already exists: {tag}")
    definition = json.loads((RELEASE_DIR / "variants.json").read_text(encoding="utf-8"))
    variants = definition["variants"]
    if [variant["id"] for variant in variants] != ["standard", "bp", "cd", "all"]:
        raise ValueError("Expected standard, bp, cd, all in release/variants.json")
    original = scini.parser.read_from_source_file(sectioned=False)
    translated = scini.parser.read_from_weblate_file()
    version = scini.getter.get_versioninfo(SC_CHANNEL)
    if "UNKNOWN" in version:
        raise ValueError("Game build is unknown; check the configured channel")
    if expected_build is not None and version != expected_build:
        raise ValueError(f"Expected data pack build {expected_build}, found {version}")
    dataforge = scini.getter.DATACORE_PATH / "archive" / version
    if not dataforge.is_dir():
        raise FileNotFoundError(f"DataForge cache missing for {SC_CHANNEL.value} {version}: {dataforge}")

    with tempfile.TemporaryDirectory() as tmp:
        staging = Path(tmp)
        staged_variants = staging / "variants"
        staged_assets = staging / "assets"
        staged_variants.mkdir()
        staged_assets.mkdir()
        checksums = {}
        for variant in variants:
            name = variant["id"]
            flags = variant["flags"]
            if any(flag not in FIELDS for flag in flags):
                raise ValueError(f"Unknown flags for {name}")
            fields = list(dict.fromkeys(field for flag in flags for field in FIELDS[flag]))
            patches = None
            if fields:
                patches = scini.parser.write_mission_rewards_file(
                    dataforge_dir=dataforge,
                    original_data=original,
                    translated_data=translated,
                    output_path=staging / f"enhancements_{name}.ini",
                    mdf=fields,
                )
            ini = staged_variants / f"global_{name}.ini"
            scini.parser.write_file_for_game(
                target_data=translated,
                fallback_data=original,
                with_english=True,
                bp=patches,
                path=staged_variants,
                filename=ini.name,
            )
            validate_ini(ini, set(original))
            asset = staged_assets / f"sc-ko-{tag}-{name}.zip"
            make_zip(ini, asset)
            checksums[name] = {"ini_sha256": sha256(ini), "asset_sha256": sha256(asset)}

        standard = staged_variants / "global_standard.ini"
        manifest = {
            "tag": tag,
            "target_game_version": game_version,
            "game_channel": SC_CHANNEL.value,
            "game_build": version,
            "source_sha256": sha256(ROOT / "Data/Localization/english/global.ini"),
            "translation_sha256": sha256(ROOT / "Weblate/ko/global.ini"),
            "zip_entry": ZIP_ENTRY,
            "variants": checksums,
        }
        VARIANTS_DIR.mkdir(parents=True, exist_ok=True)
        ASSETS_DIR.mkdir(parents=True, exist_ok=True)
        GAME_FILE.parent.mkdir(parents=True, exist_ok=True)
        for ini in staged_variants.iterdir():
            shutil.copyfile(ini, VARIANTS_DIR / ini.name)
        shutil.copyfile(standard, GAME_FILE)
        if sha256(GAME_FILE) != checksums["standard"]["ini_sha256"]:
            raise ValueError("Default file differs from standard variant")
        for asset in staged_assets.iterdir():
            shutil.copyfile(asset, ASSETS_DIR / asset.name)
        (RELEASE_DIR / "build-manifest.json").write_text(
            json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        notes = [f"# {tag} (스타 시티즌 {game_version})", "", f"- 데이터팩: {SC_CHANNEL.value} {version}", "", "## 번역 변경 사항", "", "- [작성]", "", "## Variant", ""]
        notes.extend(f"- {variant['name']}: {variant['description']}" for variant in variants)
        (ASSETS_DIR / f"sc-ko-{tag}-release-notes.md").write_text("\n".join(notes) + "\n", encoding="utf-8")
        print(json.dumps(manifest, ensure_ascii=False, indent=2))
        print("Release candidate ready. Review files, commit them, tag that commit, then attach the four ZIP assets.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tag", required=True, help="New single release tag")
    parser.add_argument("--game-version", required=True, help="Target game version shown in release notes")
    parser.add_argument("--expected-build", help="Require this exact data pack build before generating assets")
    args = parser.parse_args()
    build(args.tag, args.game_version, args.expected_build)


if __name__ == "__main__":
    main()
