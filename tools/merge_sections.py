import argparse

import scini.parser
import scini.getter

if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="Merge Korean translations into game-ready global.ini")
    ap.add_argument("--bp", action="store_true",
                    help="Apply pre-generated mission reward enhancements from the BP INI file")
    args = ap.parse_args()

    original_data = scini.parser.read_from_source_file(sectioned=False)
    translated_data = scini.parser.read_from_weblate_file()

    if args.bp: #Blueprint release
    # Generate mission-reward BP patch INI from DataForge cache
        scini.parser.write_mission_rewards_file(
            dataforge_dir= scini.getter.DATACORE_PATH / "archive" / scini.getter.get_versioninfo(scini.getter.SC_Channel.LIVE),       # change SC_Channel if you want to generate from other channel
            base_ini_path=scini.parser.PATH_LOC / scini.parser.LANG_LOC_SRC / "global.ini",
        )

        scini.parser.write_file_for_game(
            target_data=translated_data,
            fallback_data=original_data,
            with_english=True,
            bp=scini.parser.BP_INI_PATH,
        )
    else:   # original release
        scini.parser.write_file_for_game(
        target_data=translated_data,
        fallback_data=original_data,
        with_english=True,
        )