"""Entity scanning — scitem lookups, component name tagging, and generic
entity-directory enhancement scanning."""

import logging
import re
from pathlib import Path

from lxml import etree as ET

from . import _xml_utils as X
from ._xml_utils import (
    cached_lookup, index_rglob, humanize_key, synthesize_description,
    append_enhancements, is_sentinel_loc_ref,
)

logger = logging.getLogger(__name__)

# ── Component name tagger ──────────────────────────────────────────────────────

# CIG entity classes we tag with [CLASS-Sx-grade]
_COMPONENT_CLASSES = {
    "Cooler":        "COOL",
    "Shield":        "SHLD",
    "PowerPlant":    "POWR",
    "QuantumDrive":  "QDRV",
    "Radar":         "RADR",
    "MissileLauncher":"MSL",
    "WeaponDefensive":"SHLD",
    "FuelTank":      "FUEL",
    "FuelIntake":    "INTK",
    "WeaponGun":     "GUN",
    "Turret":        "TRT",
    "TurretBase":    "TRT",
    "MiningLaser":   "MIN",
    "SalvageLaser":  "SALV",
    "BombRack":      "BOMB",
    "Bomb":          "BOMB",
    "EMP":           "EMP",
    "TractorBeam":   "TRAC",
    "Seat":          "SEAT",
    "Bed":           "BED",
    "Scanner":       "SCAN",
    "SelfDestruct":  "SD",
}

_SIZE_ABBREV = {
    "0": "S0", "1": "S1", "2": "S2", "3": "S3", "4": "S4",
    "5": "S5", "6": "S6", "7": "S7", "8": "S8", "9": "S9",
}
_GRADE_ABBREV = {"A": "A", "B": "B", "C": "C", "D": "D"}
_SIZE_RE = re.compile(r"Size:\s*(\d+)")
_GRADE_RE = re.compile(r"Grade:\s*([A-Da-d])")
_CLASS_RE = re.compile(r"Class:\s*(\w+)")
_ITEM_TYPE_RE = re.compile(r"Item Type:\s*(\w+)")


def component_name_tag(desc_value: str, _root: ET.Element | None = None,
                       _config=None, component_type: str = "") -> str | None:
    """Parse CIG's structured 'Size:/Grade:/Class:' fields and return '[CLS-Sx-G]'.

    Falls back to Item Type: when Class: is absent (mining heads, salvage tools).
    """
    size_m = _SIZE_RE.search(desc_value)
    grade_m = _GRADE_RE.search(desc_value)
    cls_m = _CLASS_RE.search(desc_value)

    size = _SIZE_ABBREV.get(size_m.group(1)) if size_m else ""
    grade = _GRADE_ABBREV.get(grade_m.group(1).upper()) if grade_m else ""

    cls_raw = cls_m.group(1) if cls_m else ""
    if not cls_raw and component_type:
        cls_raw = component_type
    cls_short = _COMPONENT_CLASSES.get(cls_raw, cls_raw.upper()[:6]) if cls_raw else ""

    if not size and not grade and not cls_short:
        if component_type:
            # mining/salvage tags: try Item Type: +
            # fallback: use component_type as class
            item_m = _ITEM_TYPE_RE.search(desc_value)
            if item_m:
                cls_short = _COMPONENT_CLASSES.get(item_m.group(1), item_m.group(1).upper()[:6])
            if not cls_short:
                cls_short = _COMPONENT_CLASSES.get(component_type, component_type.upper()[:6])
            if cls_short:
                return f"[{cls_short}-{size or 'S?'}-{grade or '?'}]"
        return None

    parts = [p for p in [cls_short, size, grade] if p]
    return f"[{'-'.join(parts)}]"


# ── build_scitem_lookups ───────────────────────────────────────────────────────

def build_scitem_lookups(
    scitem_dir: Path,
    loc: dict[str, str],
    xml_path_index: dict | None = None,
    records_dir: Path | None = None,
    tag_config=None,
) -> tuple:
    """Build (mag_lookup, entity_names, entity_names_by_filename, entity_name_tags)."""
    mag_lookup: dict[str, tuple[str, str]] = {}
    entity_names: dict[str, str] = {}
    entity_names_by_filename: dict[str, str] = {}
    entity_name_tags: dict[str, str] = {}

    if not scitem_dir.exists():
        return mag_lookup, entity_names, entity_names_by_filename, entity_name_tags

    xml_files = (
        index_rglob(xml_path_index, scitem_dir, records_dir)
        if xml_path_index is not None and records_dir is not None
        else scitem_dir.rglob("*.xml")
    )

    # Helper: resolve a loc key with ,P two-level fallback.
    # CIG sometimes puts the display name on the ,P placeholder key while
    # the base key is empty, or vice versa.  Try both before giving up.
    def _resolve_key(key: str | None) -> str:
        if not key:
            return ""
        val = loc.get(key)
        if val:
            return val
        if not key.endswith(",P"):
            val = loc.get(key + ",P")
            if val:
                return val
        else:
            val = loc.get(key[:-2])
            if val:
                return val
        return ""

    for xml_file in xml_files:
        try:
            root = ET.parse(xml_file).getroot()
        except ET.ParseError:
            continue

        ref = root.get("__ref")
        if not ref:
            continue

        # Name — try the loc_name_key with ,P fallback first, then the
        # raw displayName attribute (which may also be a @loc reference).
        name_key = X.loc_name_key(root)
        display_name = _resolve_key(name_key)
        if not display_name:
            raw_dn = root.get("displayName", "")
            if raw_dn.startswith("@") and not is_sentinel_loc_ref(raw_dn):
                display_name = _resolve_key(raw_dn.lstrip("@"))
            elif raw_dn.startswith("@"):
                display_name = ""

        if not display_name:
            display_name = humanize_key(xml_file.stem)

        entity_names[ref] = display_name
        entity_names_by_filename[xml_file.stem] = display_name

        # Magazine lookup
        mag_ref = root.get("ammoContainerRecord", "")
        if mag_ref:
            mag_key = X.loc_key(root)
            mag_name = _resolve_key(mag_key)
            mag_lookup[ref] = (mag_ref, mag_name)

        # Component name tag
        if xml_file.parts and "fps_weapons" in xml_file.parts:
            continue
        desc_key = X.loc_key(root)
        desc_name = _resolve_key(desc_key)
        if desc_name:
            tag = component_name_tag(desc_name, root, _config=tag_config)
            if tag:
                entity_name_tags[ref] = tag

    return mag_lookup, entity_names, entity_names_by_filename, entity_name_tags


# ── scan_entity_dir ────────────────────────────────────────────────────────────

# Moved here from top-level to avoid circular import; kept for backward compat.
MISSION_SEPARATOR = "\\n\\n"


def scan_entity_dir(
    entity_dir: Path,
    enhancement_fn,
    ammo_lookup: dict | None = None,
    loc: dict | None = None,
    loc_key_fn=None,
    separator: str = MISSION_SEPARATOR,
    capture_all: bool = False,
    append_only: bool = False,
    xml_path_index: dict | None = None,
    records_dir: Path | None = None,
) -> dict[str, str]:
    if loc_key_fn is None:
        loc_key_fn = X.loc_key
    out: dict[str, str] = {}
    matched = missed = skipped = discovered = 0

    xml_files = (
        index_rglob(xml_path_index, entity_dir, records_dir)
        if xml_path_index is not None and records_dir is not None
        else entity_dir.rglob("*.xml")
    )
    for xml_file in xml_files:
        try:
            root = ET.parse(xml_file).getroot()
        except ET.ParseError:
            continue

        key = loc_key_fn(root)
        if not key:
            skipped += 1
            continue

        if append_only and key not in (loc or {}):
            skipped += 1
            continue
        base_value = (loc or {}).get(key)
        # ,P placeholder keys: only proceed if there's actual text available
        if key.endswith(',P') and base_value is None:
            skipped += 1
            continue
        is_discovered = base_value is None
        if is_discovered:
            base_value = synthesize_description(root, xml_file, key)
            discovered += 1

        try:
            if ammo_lookup is not None:
                enhancements_block = enhancement_fn(root, ammo_lookup)
            else:
                enhancements_block = enhancement_fn(root)
        except Exception:
            continue

        if enhancements_block:
            out[key] = (separator + enhancements_block if append_only else
                        append_enhancements(base_value, enhancements_block, separator))
            matched += 1
        else:
            missed += 1

    logger.info(
        f"{entity_dir.name}: {matched} matched, {discovered} discovered, "
        f"{missed} no enhancements, {skipped} no loc key"
    )
    return out
