"""Mission reward enhancements for global.ini output.

Adapted from external/smart-citizen/scripts/generate_enhancements_ini.py.
Produces a plain dict of {loc_key: suffix} entries for an independent feature
file. The feature composer appends these entries to the base translation.

Public API:
    prepare_mission_data(dataforge_dir, base_ini, english_ini=None) -> PreparedMissionData
    build_mission_rewards(dataforge_dir, base_ini, mdf, section_title, english_ini=None, prepared=None) -> dict
    append_enhancements(existing_value, enhancements_block, separator=...) -> str
"""

from ._builder import PreparedMissionData, build_mission_rewards, prepare_mission_data
from ._entities import build_component_labels
from ._xml_utils import append_enhancements

__all__ = [
    "PreparedMissionData",
    "build_component_labels",
    "build_mission_rewards",
    "prepare_mission_data",
    "append_enhancements",
]
