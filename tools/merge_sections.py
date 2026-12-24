#!/usr/bin/env python3
"""Generate the base translation; optionally compose features for a local test."""

import argparse
from pathlib import Path

from scini import getter, parser
from scini.features import Catalog, atomic_write, compose_bytes
from scini.feature_generators import (
    GenerationContext,
    generate_features,
    requires_dataforge,
    validate_generators,
)
from sc_config import SC_CHANNEL

ROOT = Path(__file__).resolve().parent.parent
RESERVED_CLI_FLAGS = frozenset({"features", "all", "help"})


def build_arg_parser(catalog: Catalog) -> tuple[argparse.ArgumentParser, list[str]]:
    """Build CLI parser with convenience flags derived dynamically from *catalog*."""
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--features", nargs="*", help="Catalog feature IDs to compose")
    ap.add_argument("--all", action="store_true", help="Compose all catalog features")
    convenience_flags = [
        feature.id for feature in catalog.features if feature.id not in RESERVED_CLI_FLAGS
    ]
    for flag in convenience_flags:
        ap.add_argument(
            f"--{flag}",
            dest=flag,
            action="store_true",
            help=f"Include '{flag}' ({catalog.by_id[flag].name})",
        )
    return ap, convenience_flags


def main():
    catalog = Catalog.from_bytes((ROOT / "release/variants.json").read_bytes())
    validate_generators(catalog)
    ap, convenience_flags = build_arg_parser(catalog)
    args = ap.parse_args()
    identifiers = list(args.features or [])
    identifiers.extend(flag for flag in convenience_flags if getattr(args, flag))
    if args.all:
        identifiers = list(catalog.by_id)
    selected = catalog.ordered_selection(identifiers)
    original = parser.read_from_source_file(sectioned=False)
    translated = parser.read_from_weblate_file()
    base_path = Path(parser.write_file_for_game(translated, original))
    print(f"Base translation: {base_path}")
    if not selected:
        return
    dataforge = (
        ROOT / "Data/Datacore/archive" / getter.get_versioninfo(SC_CHANNEL)
        if requires_dataforge(catalog, selected)
        else None
    )
    parts = generate_features(
        catalog,
        GenerationContext(original, translated, dataforge, repo_root=ROOT),
        selected,
    )
    output = ROOT / "release/local/global.ini"
    atomic_write(output, compose_bytes(base_path.read_bytes(), catalog, parts, selected))
    print(f"Composed {output}: {', '.join(selected)}")


if __name__ == "__main__":
    main()
