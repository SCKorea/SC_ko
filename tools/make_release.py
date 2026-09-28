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


def build(tag, game_version=None, expected_build=None):
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", tag):
        raise ValueError("Tag contains unsupported characters")
    if game_version and not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", game_version):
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
    real_game_version, build_number = version.split("_")
    if game_version is None:    # split the parsed real game version from nnnn to format x.yy.z, or nnnnn to x.yy.zz
        if len(real_game_version) == 4:
            game_version = f"{real_game_version[0]}.{real_game_version[1:3]}.{real_game_version[3]}"
        elif len(real_game_version) == 5:
            game_version = f"{real_game_version[0]}.{real_game_version[1:3]}.{real_game_version[3:]}"
        else:
            raise ValueError(f"Unexpected game version format: {real_game_version}")

    if expected_build is not None and build_number != expected_build:
        raise ValueError(f"Expected data pack build {expected_build}, found {build_number}")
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
            "game_build": build_number,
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
        notes = [
            f"# {tag} ({game_version}-{SC_CHANNEL.value})",
            "",
            f"- {game_version} 버전 ({build_number} 빌드)에 대응하는 한국어 패치 릴리즈입니다.",
            "",
            "# 번역",
            "- 게임 업데이트에 따라 추가/수정된 내용을 반영했습니다.",
            "# 알려진 문제",
            "스타시티즌 원본 게임의 버그로, npc와의 직접 상호작용에 번역된 텍스트가 보이지 않습니다."
            "",
            "# 부가기능 설명",
            """## 쿨다운
            - 미션 설명에 완료시, 실패시 재수행 대기시간을 표시합니다.
            - 표시되는 시간은 개인 재수행 대기시간으로, 서버 상태에 따라 실제 대기시간은 다를 수 있습니다.
            ## 평판
            - 미션 이름에 [xxx 평판] 형태로 표시합니다.  
            - 미션 설명에 자세한 수치, 받을 수 있는 평판 등급을 표시합니다.  
            - 화물 미션과 같이, 미션의 진행 상황에 따라 보상이 다른 경우, 단계별 보상 수치가 표시됩니다.  
            - 미션 완수/실패에 따라 평판의 증가/감소 수치를 표시합니다.  
            ## 청사진 
            - 청사진을 주는 미션 이름에 [BP]를 표시합니다.  
            - 확률 또는 여러 변종이 있는 경우 [BP?]를 표시합니다.  
            - 미션 설명란에 받을 수 있는 청사진 아이템 목록과 확률을 표시합니다.  """
            "# 선택할 수 있는 부가기능 팩",
            ""
            ]
        notes.extend([f"## {variant['name']}", f"{- variant['description']}"] for variant in variants)
        (ASSETS_DIR / f"sc-ko-{tag}-release-notes.md").write_text("\n".join(notes) + "\n", encoding="utf-8")
        print(json.dumps(manifest, ensure_ascii=False, indent=2))
        print("Release candidate ready. Review files, commit them, tag that commit, then attach the four ZIP assets.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tag", required=True, help="New single release tag")
    parser.add_argument("--game-version", help="Target game version shown in release notes")
    parser.add_argument("--expected-build", help="Require this exact data pack build before generating assets")
    args = parser.parse_args()
    build(args.tag, args.game_version, args.expected_build )


if __name__ == "__main__":
    main()
