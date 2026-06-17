import json
import os
import shutil
from enum import Enum
from pathlib import Path
# from scdatatools.sc import StarCitizen # DEPRICATED: this module is no longer maintained, causing parsing error on p4k. rather use unp4k library.
import subprocess

def wsl_to_windows(wsl_path_str):
    """Convert WSL path (/mnt/c/...) to Windows path (C:\\...)"""
    if isinstance(wsl_path_str, Path):
        wsl_path_str = str(wsl_path_str)
    if wsl_path_str.startswith('/mnt/'):
        parts = wsl_path_str.split('/')
        drive = parts[2].upper()
        rest = '\\'.join(parts[3:])
        return f"{drive}:\\{rest}"
    return wsl_path_str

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

DLL_PATH = Path(__file__).parent.parent / "unp4k/win_release"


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
    unp4k_exe = DLL_PATH / "unp4k.exe"
    
    # Convert to Windows format for exe
    p4k_windows = wsl_to_windows(p4k_file)
    unp4k_windows = wsl_to_windows(unp4k_exe)
    
    print(f"Opening {sc_channel.value} datapack")
    result = subprocess.run([unp4k_exe, p4k_windows, str(INI_PATH) ],
                    capture_output=True, text=True)
    if result.stderr:
        print(f"Error extracting global.ini from {sc_channel.value}:\n{result.stderr}")
        return ""
    else:
        if archive_filepath.is_file():
            print(f"Warning: There is already file named {archive_filepath.name}.",end=" ")
            archive_filepath = archive_filepath.with_name(archive_filepath.stem+"_newer"+archive_filepath.suffix)
            print(f"write file {archive_filepath.name} instead.")
        
        shutil.move(str(INI_PATH), archive_filepath)
        shutil.copy(archive_filepath, locfilepath/"global.ini")
        shutil.rmtree(str(Path(os.getcwd()) / "Data"))
        print(f"Extracted global.ini of {sc_channel.value}. version = {version_label}")
        return str(archive_filepath)


# ── DataForge extraction ───────────────────────────────────────────────────────

DATACORE_PATH = Path("../Data/Datacore")

# Subtrees of unforge's libs/foundry/records/ that missions.py needs.
DATAFORGE_KEEP_SUBPATHS: tuple[str, ...] = (
    "entities/scitem",
    "entities/missions",
    "entities/contracts",
    "entities/jobterminal",
    "contracts/contractgenerator",
    "contracts/contracttemplates",
    "crafting/blueprintrewards",
    "crafting/blueprints/crafting",
    "missionbroker/pu_missions",
    "reputation/rewards/missionrewards_reputation",
    "reputation/standings",
)


def _copy_filtered_records(src_libs: Path, dst_libs: Path) -> tuple[int, int]:
    """Move only DATAFORGE_KEEP_SUBPATHS from src_libs → dst_libs.

    Uses ``shutil.move`` instead of ``shutil.copytree`` so that when
    source and destination are on the same filesystem (the common case)
    only directory-rename syscalls happen — no per-file I/O.

    Returns (moved, skipped).
    """
    records_src = src_libs / "foundry" / "records"
    records_dst = dst_libs / "foundry" / "records"

    if not records_src.exists():
        raise FileNotFoundError(
            f"unforge output missing expected 'foundry/records/' layout at {records_src}"
        )

    records_dst.mkdir(parents=True, exist_ok=True)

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

def get_datacore_raw(sc_channel: SC_Channel = SC_Channel.LIVE, out_dir: Path = DATACORE_PATH / "extracted"):
    """unp4k.exe extracts Game2.dcb from Data.p4k into a out_dir."""

    unp4k_exe = DLL_PATH / "unp4k.exe"
    p4k_file = SC_PATH / sc_channel.value / "Data.p4k"
    p4k_windows = wsl_to_windows(p4k_file)

    # check file existence before running unp4k
    if not p4k_file.exists():
        raise FileNotFoundError(f"Data.p4k not found at: {p4k_file}")
    if not unp4k_exe.exists():
        raise FileNotFoundError(f"unp4k.exe not found at: {unp4k_exe}")

    print(f"Extracting DataForge from {sc_channel.value} Data.p4k...")
    result = subprocess.run(
        [str(unp4k_exe), p4k_windows, ".dcb"],
        cwd=str(out_dir),
        capture_output=True, text=True,
        timeout=600,
    )
    if result.returncode != 0:
        raise RuntimeError(
            f"unp4k.exe failed (code {result.returncode}):\n{result.stderr or result.stdout}"
        )

    dcb_candidates = list(out_dir.glob("Data/Game*.dcb"))
    if not dcb_candidates:
        raise FileNotFoundError(
            "Game*.dcb not found in p4k output — check game install path."
        )
    dcb_path = dcb_candidates[0].resolve()
    print(f"    Found DCB: {dcb_path.name} ({dcb_path.stat().st_size / 1_048_576:.0f} MB)")
    
    return dcb_path

def unforge_datacore(dcb_path: Path) -> None:
    """Run unforge.cli.exe on a DCB file and place the output in the specified directory."""

    # Check unforge.exe existence
    unforge_exe = DLL_PATH / "unforge.cli.exe"
    if not unforge_exe.exists():
        raise FileNotFoundError(f"unforge.cli.exe not found at: {unforge_exe}")

    dcb_windows = wsl_to_windows(dcb_path)
    dcb_parent_windows = wsl_to_windows(dcb_path.parent)

    print("Running unforge.cli.exe...")
    # print(f"    unforge command: {unforge_exe} {dcb_windows}")  # Debug log for command
    result = subprocess.run(
        [str(unforge_exe), dcb_windows],
        cwd=str(dcb_path.parent),
        capture_output=True, text=True,
        timeout=1800,
    )
    if result.returncode != 0:
        raise RuntimeError(
            f"    unforge.cli.exe failed (code {result.returncode}):\n"
            f"{result.stderr or result.stdout or '(no output)'}"
        )

    #NOTE: unforge.cli.exe may write libs/ next to the DCB OR in its CWD. 
    libs_src = dcb_path.parent / "libs"
    
    if not libs_src.exists():
        raise FileNotFoundError(
            "    unforge ran but libs/ directory was not created — "
            "    unexpected output structure.\n"
            f"    stdout: {(result.stdout or '').strip()[:500]}\n"
            f"    stderr: {(result.stderr or '').strip()[:500]}"
        )
    return libs_src

def get_datacore(sc_channel: SC_Channel = SC_Channel.LIVE) -> Path:
    """Extract DataForge entity XMLs from Data.p4k and cache them.

    Pipeline:
      1. unp4k.exe extracts Game2.dcb from Data.p4k into a extracted dir.
      2. unforge.cli.exe converts Game2.dcb → individual XML entity files.
      3. Filtered records are copied to DATACORE_PATH/archive/<version>/ for downstream use.

    The filtered directory is named after the build version (e.g. sc-alpha-4.0.2_1234567)
    so freshness is checked by whether that directory already exists.
    Skips extraction if there are already cached files for this version.
    Returns Processed xml directory path on success.
    """
    version_label = get_versioninfo(sc_channel)
    xml_dir = DATACORE_PATH / "archive" / version_label

    if is_datacore_processed(sc_channel):
        print(f"Datacore@{version_label} is already extracted and processed, skipping extraction.")
        return xml_dir

    p4k_file = SC_PATH / sc_channel.value / "Data.p4k"
    if not p4k_file.exists():
        raise FileNotFoundError(f"Data.p4k not found at: {p4k_file}")


    # Extracted directory is used as a temporary workspace for unp4k
    work_dir = DATACORE_PATH / "extracted"
    if work_dir.exists():
        shutil.rmtree(work_dir)
    work_dir.mkdir(parents=True, exist_ok=True)

    try:
        # Step 1: Extract Game2.dcb from p4k into work_dir
        dcb_path = get_datacore_raw(sc_channel, work_dir)

        # Step 2: unforge — convert DCB to entity XMLs.
        libs_src = unforge_datacore(dcb_path)

        # Step 3: Copy filtered records to persistent cache
        print("    Caching DataForge entity XMLs...")
        
        if xml_dir.exists():
            print(f"    Warning: should not be possible to reach this section, as already filtered at first. check dir: {xml_dir.resolve()}")

        moved, skipped = _copy_filtered_records(libs_src, xml_dir / "libs")
        print(f"    DataForge cache: {moved}/{len(DATAFORGE_KEEP_SUBPATHS)} "
              f"keep-subpaths copied ({skipped} not in this build)")

        print(f"    DataForge extraction complete. Cache at {DATACORE_PATH.resolve()}")

    finally:
        # Clean up work directory regardless of outcome
        # if work_dir.exists():
        #     shutil.rmtree(work_dir)
        print(f"    Work directory retained at {work_dir.resolve()} for inspection.")

    return xml_dir


if __name__ == "__main__":
    get_global()
