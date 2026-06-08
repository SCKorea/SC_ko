"""Mission reward enhancements for global.ini output.

Adapted from external/smart-citizen/scripts/generate_enhancements_ini.py.
Produces a plain dict of {loc_key: augmented_text} patches that
``parser.write_file_for_game`` applies via its ``bp`` parameter.

Public API:
    build_mission_rewards(dataforge_dir, base_ini) -> dict
    append_enhancements(existing_value, enhancements_block, separator=...) -> str
"""

from ._builder import build_mission_rewards
from ._xml_utils import append_enhancements

__all__ = ["build_mission_rewards", "append_enhancements"]
