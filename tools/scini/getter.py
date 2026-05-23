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
    # result = subprocess.run([unp4k_exe, p4k_windows, "global.ini" ],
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


if __name__ == "__main__":
    get_global()
