#!/usr/bin/env python3
"""Compose a verified local `global.ini` from a release candidate and feature list.

Goal:
    Produce a single playable/inspectable `global.ini` by combining a verified
    candidate's base translation with a chosen subset of independent feature
    suffix files, matching the exact composition order and byte format used by
    the patcher.

Behavior:
    - Loads `release/variants.json` from `--root` and validates the selected
      feature IDs defined in the top-level `SELECTED_FEATURE_IDS` list (edit
      that list to test other combinations; `[]` produces the base translation).
    - Runs `verify_release.verify(..., check_inputs=False, quiet=True)` first
      so corrupted manifests, assets, or suffix files abort before writing.
    - Appends selected suffix files in `(prior, ASCII id)` order via
      `scini.features.compose_bytes`, printing any priority-tie warnings to
      `stderr`.
    - Atomically writes canonical UTF-8 BOM + LF output to `--output`
      (preserving any previous output file if verification or composition fails).
    - Strictly local: never installs into the game directory and never contacts
      GitHub or Weblate.

Parameters (CLI & Configuration):
    SELECTED_FEATURE_IDS (module constant):
        Hardcoded list of catalog feature IDs applied when run as a CLI script
        (default: `["bp", "rep", "cd", "ship_en", "location_en"]`). Set to `[]`
        to emit the feature-free base translation.
    --root <PATH> (optional, default: repository root):
        Candidate root containing `release/variants.json`, `release/build-manifest.json`,
        `release/base/`, `release/features/`, and `release/assets/`.
    --output <PATH> (optional, default: `<root>/release/local/global.ini`):
        Destination path for the composed `global.ini` file.

Examples:
    # Run from NEWTRY/tools inside WSL with ../.venv activated:
    python compose_release.py

    # Compose from an isolated candidate root to a custom output file:
    python compose_release.py --root /tmp/sc-ko-candidate --output /tmp/global.ini
"""

import argparse
from pathlib import Path
import sys

from scini.features import Catalog, atomic_write, compose_bytes
from verify_release import verify

# Edit this list to test another combination. [] produces the base translation.
SELECTED_FEATURE_IDS = ["bp", "rep", "cd", "ship_en", "location_en", "comp", "item_reward"]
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
    parser = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--root", type=Path, default=ROOT)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    compose_release(args.root, args.output)


if __name__ == "__main__":
    main()
