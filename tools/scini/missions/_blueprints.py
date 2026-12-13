"""Blueprint pool lookups — resolve blueprint reward pools into sorted
display-name lists for mission description augmentation."""

import logging
import re
from pathlib import Path

from lxml import etree as ET

from ._xml_utils import (
    cached_lookup, is_sentinel_loc_ref, iter_xml_bytes, poly_type, resolve_loc_key,
)

logger = logging.getLogger(__name__)

# ── Blueprint pool helpers ─────────────────────────────────────────────────────

_CIG_SIZE_PREFIX_RE = re.compile(r"^S(\d+)\s+")
_MAX_CIG_SIZE = 20

_POOL_RANK_RANGE_RE = re.compile(r"(?i)rank\s*(\d+)to(\d+)")
_POOL_RANK_SINGLE_RE = re.compile(r"(?i)rank\s*(\d+)(?!\d|to)")
_POOL_LABELS = {
    "rank_prefix": "Rank",
}

# Known CIG fuel-nozzle filename-fallback aliases (smart-citizen #281).
_BLUEPRINT_FILENAME_FALLBACK_ALIASES = {
    "Nozzle Fuelgiver Grin Nozzlefast": "Norfield",
    "Nozzle Fuelgiver Grin Nozzlesecure": "Marlin",
    "Nozzle Fuelgiver Grin Nozzleveryfast": "Lindstrom",
    "Nozzle Fuelgiver Grin Nozzleverysecure": "Harkin",
    "Nozzle Fuelgiver Misc Nozzlestandard": "RN-7s",
    "Nozzle Fuelgiver Shin Nozzleexpensivefast": "Bendix",
    "Nozzle Fuelgiver Shin Nozzleexpensivesecure": "Torrez",
    "Nozzle Fuelgiver Shin Nozzlemostexpensive": "Ezra",
}


def _strip_cig_size_prefix(name: str) -> str:
    m = _CIG_SIZE_PREFIX_RE.match(name)
    if m and int(m.group(1)) <= _MAX_CIG_SIZE:
        return name[m.end():]
    return name


def strip_raw_blueprint_filename_prefix(stem: str) -> tuple[str, bool]:
    """Strip known CIG blueprint filename prefixes case-insensitively."""
    lower = stem.lower()
    for prefix in ("bp_craft_", "bp_rewards_", "bp_"):
        if lower.startswith(prefix):
            return stem[len(prefix):], True
    return stem, False


def _pool_rank_label(pool_name: str) -> str:
    if not pool_name:
        return ""
    prefix = _POOL_LABELS["rank_prefix"]
    m = _POOL_RANK_RANGE_RE.search(pool_name)
    if m:
        lo, hi = int(m.group(1)), int(m.group(2))
        return f"{prefix} {lo}-{hi}"
    m = _POOL_RANK_SINGLE_RE.search(pool_name)
    if m:
        return f"{prefix} {int(m.group(1))}"
    return ""


def _name_from_blueprint_filename(bp_xml: Path) -> str:
    stem, _matched = strip_raw_blueprint_filename_prefix(bp_xml.stem)
    raw = re.sub(r"\s+", " ", stem.replace("_", " ").replace("-", " ")).strip().title()
    return _BLUEPRINT_FILENAME_FALLBACK_ALIASES.get(raw, raw)


def blueprint_pool_facts(pool_dir: Path, bp_dir: Path) -> list:
    """Extract loc-free XML facts for blueprint pools so they can be cached per build.

    Returns ``[(pool_uuid, pool_stem, rewards), ...]`` where each reward is
    ``(bp_uuid, entity_class, entity_stem_lower, bp_display_name, filename_fallback)``.
    """
    bp_facts: dict[str, tuple[str, str, str, str, str]] = {}
    for bp_xml, raw in iter_xml_bytes(sorted(bp_dir.rglob("*.xml"))):
        if raw is None:
            continue
        try:
            bp_root = ET.fromstring(raw)
        except ET.ParseError:
            continue
        bp_ref = bp_root.get("__ref", "")
        if not bp_ref:
            continue
        entity_class = bp_root.get("entityClass", "")
        if not entity_class:
            for elem in bp_root.iter():
                if poly_type(elem) == "CraftingProcess_Creation":
                    entity_class = elem.get("entityClass", "")
                    if entity_class:
                        break
        display_name = bp_root.get("displayName", "")
        stem, _ = strip_raw_blueprint_filename_prefix(bp_xml.stem)
        bp_facts[bp_ref] = (
            bp_ref,
            entity_class,
            stem.lower(),
            display_name,
            _name_from_blueprint_filename(bp_xml),
        )

    pools: list[tuple[str, str, list[tuple[str, str, str, str, str]]]] = []
    for pool_xml, raw in iter_xml_bytes(sorted(pool_dir.rglob("*.xml"))):
        if raw is None:
            continue
        try:
            root = ET.fromstring(raw)
        except ET.ParseError:
            continue
        pool_uuid = root.get("__ref", "")
        if not pool_uuid:
            continue
        rewards: list[tuple[str, str, str, str, str]] = []
        for ref_el in root.iter("BlueprintReward"):
            bp_uuid = ref_el.get("blueprintRecord", "")
            if not bp_uuid:
                continue
            fact = bp_facts.get(bp_uuid)
            if fact is not None:
                rewards.append(fact)
            else:
                rewards.append((bp_uuid, "", "", "", ""))
        pool_stem, _ = strip_raw_blueprint_filename_prefix(pool_xml.stem)
        pools.append((pool_uuid, pool_stem.lower(), rewards))

    logger.info(
        "Blueprint pool facts: %d pool files, %d blueprint files",
        len(pools), len(bp_facts),
    )
    return pools


def build_blueprint_pool_lookup(
    pool_dir: Path,
    bp_dir: Path,
    entity_names: dict[str, str],
    entity_names_by_filename: dict[str, str] | None = None,
    entity_name_tags: dict[str, str] | None = None,
    name_tag_placement: str = "append",
    loc: dict[str, str] | None = None,
    name_fallback_tags: dict[str, str] | None = None,
    forge_dir: Path | None = None,
) -> tuple[dict[str, list[str]], dict[str, str]]:
    """Build ``({pool_uuid: [item_display_name, ...]}, {pool_uuid: pool_stem})``."""
    entity_names_by_filename = entity_names_by_filename or {}
    entity_name_tags = entity_name_tags or {}
    name_fallback_tags = name_fallback_tags or {}
    loc = loc or {}
    pools: dict[str, list[str]] = {}
    pool_names: dict[str, str] = {}

    if not pool_dir.exists() or not bp_dir.exists():
        logger.warning(
            "Blueprint pool dir missing: pool_dir=%s, bp_dir=%s",
            pool_dir.exists(), bp_dir.exists(),
        )
        return pools, pool_names

    def _builder():
        return blueprint_pool_facts(pool_dir, bp_dir)

    raw_pools = (
        cached_lookup(forge_dir, "blueprint_pools", _builder)
        if forge_dir is not None
        else _builder()
    )

    for pool_uuid, pool_stem, rewards in raw_pools:
        items: list[str] = []
        for bp_uuid, entity_class, entity_stem, display_name, filename_fallback in rewards:
            name = ""
            if entity_class and entity_class in entity_names:
                name = entity_names[entity_class]
            elif bp_uuid in entity_names:
                name = entity_names[bp_uuid]
            elif display_name:
                if display_name.startswith("@") and not is_sentinel_loc_ref(display_name):
                    name = resolve_loc_key(loc, display_name.lstrip("@"))
                elif not display_name.startswith("@"):
                    name = display_name

            if not name and entity_stem:
                name = entity_names_by_filename.get(entity_stem, "")
                if not name:
                    name = resolve_loc_key(loc, f"item_Name_{entity_stem}")

            if not name and filename_fallback:
                name = filename_fallback

            if not name:
                continue

            name = _strip_cig_size_prefix(name)
            tag = (
                entity_name_tags.get(entity_class)
                or entity_name_tags.get(bp_uuid)
                or name_fallback_tags.get(name)
                or ""
            )
            if tag:
                if name_tag_placement == "append":
                    name = f"{name} {tag}"
                else:
                    name = f"{tag} {name}"
            if name not in items:
                items.append(name)

        if items:
            items.sort()
            pools[pool_uuid] = items
            pool_names[pool_uuid] = pool_stem
        else:
            logger.warning("Pool %s (%s): EMPTY - no items resolved", pool_uuid, pool_stem)

    return pools, pool_names
