import json
import os
import shutil
from pathlib import Path
from scdatatools.sc import StarCitizen

SC_PATH = Path('/mnt/e/Games/StarCitizen')
SC_LIVE = 'LIVE'
SC_EPTU = 'EPTU'
SC_PTU  = 'PTU'
SC_TECHPREVIEW  = 'TECH-PREVIEW'

# TODO: Get path from config
PATH_LOC = Path("../Data/Localization")
LANG_LOC_SRC = "english"

sc_channel = SC_EPTU


def get_versioninfo() -> (str):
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
        if (Path(SC_PATH) / sc_channel / ver_file).is_file():
            with (SC_PATH / sc_channel / ver_file).open("r") as f:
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

def get_global():
    locfilepath = PATH_LOC/LANG_LOC_SRC
    version_label = get_versioninfo()
    archive_filepath = locfilepath/f'archive/global_ref_{version_label}.ini'

    sc = StarCitizen(SC_PATH / sc_channel)
    print(f"Opening {sc_channel} datapack")
    sc.p4k.extractall(members = sc.p4k.search("Data/Localization/english/global.ini"), save_to=True, path = locfilepath)
    if not archive_filepath.parent.is_dir():
        Path.mkdir(archive_filepath.parent)
    if archive_filepath.is_file():
        print(f"Warning: There is already file named {archive_filepath.name}.",end=" ")
        archive_filepath = archive_filepath.with_name(archive_filepath.stem+"_newer"+archive_filepath.suffix)
        print(f"write file {archive_filepath.name} instead.")
        shutil.copy(locfilepath/"global.ini",archive_filepath)
    else:
        shutil.copy(locfilepath/"global.ini",archive_filepath)
    print(f"Extracted global.ini of {sc_channel}. version = {version_label}")

if __name__ == "__main__":
    get_global()
