"""Entity scanning — scitem lookups, component name tagging, and generic
entity-directory enhancement scanning."""

import logging
import re
from pathlib import Path

from lxml import etree as ET

from . import _xml_utils as X
from ._xml_utils import (
    cached_lookup, index_rglob, humanize_key, synthesize_description,
    append_enhancements, is_sentinel_loc_ref, iter_xml_bytes, resolve_loc_key,
)

logger = logging.getLogger(__name__)

# ── Component name tagger ──────────────────────────────────────────────────────

# CIG entity classes we tag with [CLASS-Sx-grade]
_COMPONENT_CLASSES = {
    "Military":      "MIL",
    "Industrial":    "IND",
    "Civilian":      "CIV",
    "Competition":   "COMP",
    "Stealth":       "STL",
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
    "00": "S00",
    "0": "S0", "1": "S1", "2": "S2", "3": "S3", "4": "S4",
    "5": "S5", "6": "S6", "7": "S7", "8": "S8", "9": "S9",
}
_GRADE_ABBREV = {"A": "A", "B": "B", "C": "C", "D": "D"}
_SIZE_RE = re.compile(r"Size:\s*S?(\d+)")
_GRADE_RE = re.compile(r"Grade:\s*([A-Da-d])")
_CLASS_RE = re.compile(r"Class:\s*(\w+)")
_ITEM_TYPE_RE = re.compile(r"Item Type:\s*([^\r\n\\]+)")
_TYPELESS_COMPONENT_TAG_RE = re.compile(r"^\[S\d+(?:-[A-D])?\]$")
_SUBDIR_TO_TYPE = {
    "cooler": "Cooler",
    "coolers": "Cooler",
    "shieldgenerator": "Shield",
    "shieldgenerators": "Shield",
    "powerplant": "PowerPlant",
    "powerplants": "PowerPlant",
    "quantumdrive": "QuantumDrive",
    "quantumdrives": "QuantumDrive",
    "radar": "Radar",
    "radars": "Radar",
    "mining": "MiningLaser",
    "salvage": "SalvageLaser",
}
_BARE_ITEM_TYPE_TAGS = {
    "fuel nozzle": "[FN]",
}


def bare_type_tag_from_desc(desc_value: str) -> str | None:
    """Return a bare Type-only tag (e.g. ``[FN]`` for Fuel Nozzle) from English desc text."""
    if not desc_value:
        return None
    item_m = _ITEM_TYPE_RE.search(desc_value)
    if not item_m:
        return None
    item_type = item_m.group(1).strip().lower()
    return _BARE_ITEM_TYPE_TAGS.get(item_type)


def bare_type_name_tag_lookup(
    english_loc: dict[str, str] | None,
    localized_loc: dict[str, str] | None = None,
) -> dict[str, str]:
    """Build display-name → bare-type tag fallback from English Name/Desc pairs."""
    if not english_loc:
        return {}
    localized_loc = localized_loc or english_loc
    out: dict[str, str] = {}
    for key, desc_val in english_loc.items():
        if not key.startswith("item_Desc"):
            continue
        tag = bare_type_tag_from_desc(desc_val)
        if not tag:
            continue
        name_key = "item_Name" + key[len("item_Desc"):]
        en_name = resolve_loc_key(english_loc, name_key)
        ko_name = resolve_loc_key(localized_loc, name_key)
        if en_name:
            out.setdefault(en_name, tag)
        if ko_name:
            out.setdefault(ko_name, tag)
    return out


def _mining_laser_tag(desc_value: str, name_attr: str) -> str | None:
    label = _COMPONENT_CLASSES["MiningLaser"]
    size_m = _SIZE_RE.search(desc_value)
    if size_m:
        size = _SIZE_ABBREV.get(size_m.group(1), f"S{size_m.group(1)}")
        return f"[{label}-{size}]"
    name_size = re.search(r"_s(\d+)(?:_|$)", name_attr.lower())
    if name_size:
        size = _SIZE_ABBREV.get(name_size.group(1), f"S{name_size.group(1)}")
        return f"[{label}-{size}]"
    return None


def component_name_tag(desc_value: str, _root: ET.Element | None = None,
                       _config=None, component_type: str = "") -> str | None:
    """Parse CIG's structured 'Size:/Grade:/Class:' fields and return '[CLS-Sx-G]'.

    Falls back to bare Type tags (Fuel Nozzle -> '[FN]') when Size/Grade/Class
    are absent, and suppresses typeless '[Sx-G]' tags on non-component gear.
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

    if not cls_short:
        bare = bare_type_tag_from_desc(desc_value)
        if bare:
            return bare
        return None

    parts = [p for p in [cls_short, size, grade] if p]
    tag = f"[{'-'.join(parts)}]"
    if _TYPELESS_COMPONENT_TAG_RE.match(tag):
        return None
    return tag


# ── build_scitem_lookups ───────────────────────────────────────────────────────

def scitem_facts(
    scitem_dir: Path,
    xml_path_index: dict | None = None,
    records_dir: Path | None = None,
) -> tuple:
    """Extract loc-free XML facts from entities/scitem so they can be cached per build."""
    mag_facts: list[tuple[str, str, str | None]] = []
    name_facts: list[tuple[str, str, str | None, str]] = []
    tag_candidates: list[tuple[str, str, str, str | None]] = []

    if not scitem_dir.exists():
        return mag_facts, name_facts, tag_candidates

    xml_files = (
        index_rglob(xml_path_index, scitem_dir, records_dir)
        if xml_path_index is not None and records_dir is not None
        else scitem_dir.rglob("*.xml")
    )

    for xml_file, raw in iter_xml_bytes(xml_files):
        if raw is None:
            continue
        try:
            root = ET.fromstring(raw)
        except ET.ParseError:
            continue

        ref = root.get("__ref") or ""
        name_key = X.loc_name_key(root)
        if not name_key:
            raw_dn = root.get("displayName", "")
            if raw_dn.startswith("@") and not is_sentinel_loc_ref(raw_dn):
                name_key = raw_dn.lstrip("@")
        if not name_key:
            for elem in root.iter():
                raw_name = elem.get("Name", "")
                if raw_name.startswith("@") and not is_sentinel_loc_ref(raw_name):
                    name_key = raw_name.lstrip("@")
                    break

        stem = xml_file.stem
        if ref or name_key:
            name_facts.append((ref, stem, name_key, humanize_key(stem)))

        if ref:
            mag_ref = root.get("ammoContainerRecord", "")
            if mag_ref:
                mag_facts.append((ref, mag_ref, X.loc_key(root)))

            desc_key = X.loc_key(root)
            if desc_key:
                parts_lower = {p.lower() for p in xml_file.parts}
                if "weapons" in parts_lower:
                    if X.find_el(root, "SEntityComponentMiningLaserParams") is not None:
                        tag_candidates.append((ref, desc_key, "", stem))
                else:
                    comp_type = next(
                        (ctype for subdir, ctype in _SUBDIR_TO_TYPE.items() if subdir in parts_lower),
                        "",
                    )
                    tag_candidates.append((ref, desc_key, comp_type, None))

    return mag_facts, name_facts, tag_candidates


def render_scitem_lookups(
    facts: tuple,
    loc: dict[str, str],
    english_loc: dict[str, str] | None = None,
    tag_config=None,
) -> tuple:
    """Render (mag_lookup, entity_names, entity_names_by_filename, entity_name_tags) from cached XML facts."""
    mag_facts, name_facts, tag_candidates = facts
    tag_loc = english_loc or loc

    mag_lookup: dict[str, tuple[str, str]] = {}
    entity_names: dict[str, str] = {}
    entity_names_by_filename: dict[str, str] = {}
    entity_name_tags: dict[str, str] = {}

    for ref, stem, name_key, fallback_name in name_facts:
        display_name = resolve_loc_key(loc, name_key) or fallback_name
        if ref:
            entity_names[ref] = display_name
        entity_names_by_filename[stem] = display_name
        entity_names_by_filename[stem.lower()] = display_name

    for ref, mag_ref, mag_key in mag_facts:
        mag_lookup[ref] = (mag_ref, resolve_loc_key(loc, mag_key))

    for ref, desc_key, comp_type, mining_stem in tag_candidates:
        desc_text = resolve_loc_key(tag_loc, desc_key) or resolve_loc_key(loc, desc_key)
        if not desc_text:
            continue
        if mining_stem is not None:
            tag = _mining_laser_tag(desc_text, mining_stem)
        else:
            tag = component_name_tag(desc_text, _config=tag_config, component_type=comp_type)
        if tag and not _TYPELESS_COMPONENT_TAG_RE.match(tag):
            entity_name_tags[ref] = tag

    return mag_lookup, entity_names, entity_names_by_filename, entity_name_tags


def build_scitem_lookups(
    scitem_dir: Path,
    loc: dict[str, str],
    xml_path_index: dict | None = None,
    records_dir: Path | None = None,
    tag_config=None,
    english_loc: dict[str, str] | None = None,
    forge_dir: Path | None = None,
) -> tuple:
    """Build (mag_lookup, entity_names, entity_names_by_filename, entity_name_tags)."""
    if not scitem_dir.exists():
        return {}, {}, {}, {}

    def _builder():
        return scitem_facts(scitem_dir, xml_path_index=xml_path_index, records_dir=records_dir)

    facts = (
        cached_lookup(forge_dir, "scitem_lookups", _builder)
        if forge_dir is not None
        else _builder()
    )
    return render_scitem_lookups(facts, loc, english_loc=english_loc, tag_config=tag_config)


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
