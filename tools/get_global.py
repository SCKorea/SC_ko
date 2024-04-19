import json
import os
from pathlib import Path
from scdatatools.sc import StarCitizen

SC_PATH = Path('/mnt/e/Games/StarCitizen')
SC_LIVE = 'LIVE'
SC_EPTU = 'EPTU'
SC_PTU  = 'PTU'
SC_TECHPREVIEW  = 'TECH-PREVIEW'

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

sc = StarCitizen(SC_PATH / sc_channel)
print(f"Opening {sc_channel}")
# global_str = sc.add_file_to_extract('/Data/Localization/English/global.ini')
# print(f"Try extracting {global_str}")
# sc.p4k.extract(global_str,save_to=True)
sc.p4k.extractall(members = sc.p4k.search("Data/Localization/english/global.ini"), save_to=True)
os.rename('global.ini',f'global_ref_{get_versioninfo()}.ini')
print(f"Extracted global.ini of {sc_channel}")