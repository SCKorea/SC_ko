#!/usr/bin/env python3
"""Compose a verified local release using the hardcoded feature IDs below."""

import argparse
from pathlib import Path
import sys

from scini.features import Catalog, atomic_write, compose_bytes
from verify_release import verify

# Edit this list to test another combination. [] produces the base translation.
SELECTED_FEATURE_IDS = ["bp", "rep", "cd", "ship_en", "location_en"]
ROOT = Path(__file__).resolve().parent.parent


def compose_release(root=ROOT, output=None, identifiers=None):
    root = Path(root)
    release = root / "release"
    identifiers = SELECTED_FEATURE_IDS if identifiers is None else identifiers
    catalog = Catalog.from_bytes((release / "variants.json").read_bytes())
    selected = catalog.ordered_selection(identifiers)
    manifest = verify(root, check_inputs=False, quiet=True)
    base = (release / manifest["base"]["path"]).read_bytes()
    parts = {
        identifier: (release / manifest["features"][identifier]["path"]).read_bytes()
        for identifier in selected
    }
    data = compose_bytes(base, catalog, parts, selected,
                         warning_sink=lambda message: print(f"경고: {message}", file=sys.stderr))
    output = Path(output or root / "release/local/global.ini")
    atomic_write(output, data)
    print(f"Applied features: {', '.join(selected) or '(base only)'}")
    print(f"Composed {output}")
    return output


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=ROOT)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    compose_release(args.root, args.output)


if __name__ == "__main__":
    main()
