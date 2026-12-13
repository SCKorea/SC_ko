#!/usr/bin/env python3
"""Generate the base translation; optionally compose features for a local test."""

import argparse
from pathlib import Path

from scini import getter, parser
from scini.features import Catalog, atomic_write, compose_bytes
from scini.feature_generators import GenerationContext, generate_features
from sc_config import SC_CHANNEL

ROOT = Path(__file__).resolve().parent.parent


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--features", nargs="*", help="Catalog feature IDs to compose")
    ap.add_argument("--all", action="store_true", help="Compose all catalog features")
    for flag in ("bp", "rep", "cd", "detail", "item_reward", "ship_en", "location_en", "comp"):
        ap.add_argument(f"--{flag}", action="store_true")
    args = ap.parse_args()
    catalog = Catalog.from_bytes((ROOT / "release/variants.json").read_bytes())
    identifiers = list(args.features or [])
    identifiers.extend(flag for flag in ("bp", "rep", "cd", "detail", "item_reward", "ship_en", "location_en", "comp")
                       if getattr(args, flag))
    if args.all:
        identifiers = list(catalog.by_id)
    selected = catalog.ordered_selection(identifiers)
    original = parser.read_from_source_file(sectioned=False)
    translated = parser.read_from_weblate_file()
    base_path = Path(parser.write_file_for_game(translated, original))
    print(f"Base translation: {base_path}")
    if not selected:
        return
    dataforge = ROOT / "Data/Datacore/archive" / getter.get_versioninfo(SC_CHANNEL)
    parts = generate_features(catalog, GenerationContext(original, translated, dataforge), selected)
    output = ROOT / "release/local/global.ini"
    atomic_write(output, compose_bytes(base_path.read_bytes(), catalog, parts, selected))
    print(f"Composed {output}: {', '.join(selected)}")


if __name__ == "__main__":
    main()
