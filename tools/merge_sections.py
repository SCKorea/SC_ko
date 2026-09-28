import argparse

import scini.parser
import scini.getter
from sc_config import SC_CHANNEL

if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="Merge Korean translations into game-ready global.ini")
    ap.add_argument("--bp", action="store_true",
                    help="Add blueprint reward tags and lists")
    ap.add_argument("--rep", action="store_true",
                    help="Add reputation XP tags")
    ap.add_argument("--detail", action="store_true",
                    help="Add engagement type, mission type, difficulty, spawns, and turrets")
    ap.add_argument("--cd", action="store_true",
                    help="Add mission cooldown information")
    ap.add_argument("--all", action="store_true",
                    help="Enable all mission detail fields")
    args = ap.parse_args()

    original_data = scini.parser.read_from_source_file(sectioned=False)
    translated_data = scini.parser.read_from_weblate_file()

    # Build MDF (Mission Details Fields) list from CLI flags
    mdf = []
    if args.bp:
        mdf.extend(["blueprint_tag", "blueprints"])
    if args.rep:
        mdf.append("reputation")
    if args.detail:
        mdf.extend(["engagement_type", "mission_type", "difficulty", "spawns", "turrets"])
    if args.cd:
        mdf.append("cooldown")
    if args.all:
        mdf = ["blueprint_tag", "engagement_type", "mission_type",
               "difficulty", "spawns", "turrets", "reputation", "blueprints", "cooldown"]

    if args.bp or args.rep or args.detail or args.cd or args.all:
        # Generate mission-reward BP patches from DataForge cache, using Korean base text
        mission_patch_data = scini.parser.write_mission_rewards_file(
            dataforge_dir=scini.getter.DATACORE_PATH / "archive" / scini.getter.get_versioninfo(SC_CHANNEL),
            original_data=original_data,
            translated_data=translated_data,
            mdf=mdf,
        )

        scini.parser.write_file_for_game(
            target_data=translated_data,
            fallback_data=original_data,
            with_english=True,
            bp=mission_patch_data,
            filename="global_BP.ini",
        )
        scini.parser.write_file_for_game(
        target_data=translated_data,
        fallback_data=original_data,
        with_english=True,
        )
    else:   # original release
        scini.parser.write_file_for_game(
        target_data=translated_data,
        fallback_data=original_data,
        with_english=True,
        )
