import json
import os
import shutil
import tempfile
from enum import Enum
from pathlib import Path
# (scdatatools removed — now using StarBreaker for both global.ini and DataForge extraction)
import subprocess


SC_PATH = Path('/mnt/c/Games/StarCitizen')
class SC_Channel(Enum):
    LIVE = 'LIVE'
    EPTU = 'EPTU'
    PTU  = 'PTU'
    TECHPREVIEW  = 'TECH-PREVIEW'
    HOTFIX  = 'HOTFIX'

# TODO: Get path from config
PATH_LOC = Path("../Data/Localization")
LANG_LOC_SRC = "english"
INI_PATH = Path("Data/Localization/english/global.ini") 

STARBREAKER_BIN = Path(__file__).parent.parent / "StarBreaker/target/release/starbreaker"


def get_versioninfo(sc_channel: SC_Channel) -> (str):
    """Got insights from StarFab sources
    Get version and build number string
    """
    TRY_VERSION_FILES = [
    "f_win_game_client_release.id",
    "c_hiload_crash_handler.id",
    "c_hiload_crash_handler.id",
    "build_manifest.id",
    "c_win_shader.id",
    ]

    version_label = f"{sc_channel}-UNKNOWN" # failsafe string
    for ver_file in TRY_VERSION_FILES:
        if (SC_PATH / sc_channel.value / ver_file).is_file():
            with (SC_PATH / sc_channel.value / ver_file).open("r") as f:
                # try to read the version info out of the file
                try:
                    data = json.loads(f.read())["Data"]
                    branch = data.get("Branch", None)       # sc-alpha-x.yy.z
                    version = data.get("RequestedP4ChangeNum", None) # 7 digits number
                    version_label = f"{branch.split('-')[-1].replace('.','')}_{version}"  # better than nothing
                    break
                except Exception as e:  # noqa
                    pass
    else:
        print(f"Warning: Unable to determine version of StarCitizen\n")
    return version_label

def get_global(sc_channel: SC_Channel = SC_Channel.LIVE) -> str:
    locfilepath = PATH_LOC/LANG_LOC_SRC
    version_label = get_versioninfo(sc_channel)
    archive_filepath = locfilepath/f'archive/global_ref_{version_label}.ini'

    p4k_file = SC_PATH / sc_channel.value / "Data.p4k"

    if not STARBREAKER_BIN.exists():
        raise FileNotFoundError(f"starbreaker binary not found at: {STARBREAKER_BIN}")

    print(f"Opening {sc_channel.value} datapack with StarBreaker")
    with tempfile.TemporaryDirectory() as tmpdir:
        result = subprocess.run(
            [str(STARBREAKER_BIN), "p4k", "extract",
             "-o", tmpdir,
             "--p4k", str(p4k_file),
             "--filter", "Data/Localization/english/global.ini"],
            capture_output=True, text=True, timeout=120
        )
        if result.returncode != 0:
            print(f"Error extracting global.ini from {sc_channel.value}:\n{result.stderr or result.stdout}")
            return ""

        extracted = Path(tmpdir) / "Data" / "Localization" / "english" / "global.ini"
        if not extracted.is_file():
            print(f"Error: global.ini not found in StarBreaker output at {extracted}")
            return ""

        if archive_filepath.is_file():
            print(f"Warning: There is already file named {archive_filepath.name}.", end=" ")
            archive_filepath = archive_filepath.with_name(archive_filepath.stem + "_newer" + archive_filepath.suffix)
            print(f"write file {archive_filepath.name} instead.")

        shutil.copy(str(extracted), archive_filepath)
        shutil.copy(archive_filepath, locfilepath / "global.ini")
        print(f"Extracted global.ini of {sc_channel.value}. version = {version_label}")
        return str(archive_filepath)


# ── DataForge extraction ───────────────────────────────────────────────────────

DATACORE_PATH = Path("../Data/Datacore")

# Subtrees of DataForge records that missions.py needs (filtered from starbreaker dcb extract output).
DATAFORGE_KEEP_SUBPATHS: tuple[str, ...] = (
    "entities/scitem",
    # "entities/missions",
    # "entities/contracts",
    # "entities/jobterminal",
    "contracts/contractgenerator",
    "contracts/contracttemplates",
    "crafting/blueprintrewards",
    "crafting/blueprints/crafting",
    "factions/factionreputation",
    "missionbroker/pu_missions",
    "reputation/rewards",
    "reputation/scopes",
    "reputation/standings",
)


def _copy_filtered_records(extract_dir: Path, archive_dir: Path) -> tuple[int, int]:
    """Move DATAFORGE_KEEP_SUBPATHS from StarBreaker DCB extract → archive.

    StarBreaker ``dcb extract`` outputs files using the record's ``__path``
    (e.g. ``libs/foundry/records/entities/scitem/foo.xml``).  We move matching
    subtrees from there into
    ``archive_dir/libs/foundry/records/`` so the downstream missions code
    finds them at the expected path.

    Returns (moved, skipped).
    """
    records_dst = archive_dir / "libs" / "foundry" / "records"
    records_dst.mkdir(parents=True, exist_ok=True)

    records_src = extract_dir / "libs" / "foundry" / "records"

    moved = 0
    skipped = 0
    for rel in DATAFORGE_KEEP_SUBPATHS:
        src = records_src / rel
        dst = records_dst / rel
        if not src.exists():
            print(f"    DataForge keep-path not in this build, skipping: {rel}")
            skipped += 1
            continue
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(src), str(dst))
        moved += 1

    return moved, skipped


def is_datacore_processed(sc_channel: SC_Channel = SC_Channel.LIVE) -> bool:
    """Return True if cached Datacore XMLs are up-to-date with current build version."""
    version_archive_dir = DATACORE_PATH / "archive" / get_versioninfo(sc_channel)
    if version_archive_dir.exists():
        return True
    return False

def get_datacore(sc_channel: SC_Channel = SC_Channel.LIVE) -> Path:
    """Extract DataForge entity XMLs from Data.p4k and cache them.

    Pipeline:
      1. StarBreaker reads Game2.dcb from Data.p4k and exports matching
         records as unp4k-compatible XML into DATACORE_PATH/extracted/.
      2. Filtered records are moved to DATACORE_PATH/archive/<version>/
         for downstream use.

    Skips extraction if there are already cached files for this version.
    Returns cached xml directory path on success.
    """
    version_label = get_versioninfo(sc_channel)
    xml_dir = DATACORE_PATH / "archive" / version_label

    if is_datacore_processed(sc_channel):
        print(f"Datacore@{version_label} is already extracted and processed, skipping extraction.")
        return xml_dir

    p4k_file = SC_PATH / sc_channel.value / "Data.p4k"
    if not p4k_file.exists():
        raise FileNotFoundError(f"Data.p4k not found at: {p4k_file}")

    if not STARBREAKER_BIN.exists():
        raise FileNotFoundError(f"starbreaker binary not found at: {STARBREAKER_BIN}")

    extract_dir = DATACORE_PATH / "extracted"
    if extract_dir.exists():
        print(f"    Removing previous extraction at {extract_dir}...")
        shutil.rmtree(str(extract_dir))
    extract_dir.mkdir(parents=True, exist_ok=True)

    print(f"Extracting DataForge records from {sc_channel.value} Data.p4k via StarBreaker...")
    result = subprocess.run(
        [str(STARBREAKER_BIN), "dcb", "extract",
         "--p4k", str(p4k_file),
         "--format", "unp4k",
         "-o", str(extract_dir)],
        capture_output=True, text=True, timeout=1800
    )
    if result.returncode != 0:
        raise RuntimeError(
            f"starbreaker dcb extract failed (code {result.returncode}):\n"
            f"{result.stderr or result.stdout or '(no output)'}"
        )
    # StarBreaker prints progress to stderr; collect it
    for line in (result.stderr or "").splitlines():
        if line.strip():
            print(f"    {line.strip()}")

    print("    Caching DataForge entity XMLs...")
    moved, skipped = _copy_filtered_records(extract_dir, xml_dir)
    print(f"    DataForge cache: {moved}/{len(DATAFORGE_KEEP_SUBPATHS)} "
          f"keep-subpaths copied ({skipped} not in this build)")

    print(f"    DataForge extraction complete. Cache at {DATACORE_PATH.resolve()}")

    return xml_dir


if __name__ == "__main__":
    get_global()
