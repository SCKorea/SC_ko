"""Blueprint pool lookups — resolve blueprint reward pools into sorted
display-name lists for mission description augmentation."""

import logging
import re
from pathlib import Path

from lxml import etree as ET

from ._xml_utils import is_sentinel_loc_ref

logger = logging.getLogger(__name__)

# ── Blueprint pool helpers ─────────────────────────────────────────────────────

_CIG_SIZE_PREFIX_RE = re.compile(r"^S(\d+)\s+")
_MAX_CIG_SIZE = 20


def _strip_cig_size_prefix(name: str) -> str:
    m = _CIG_SIZE_PREFIX_RE.match(name)
    if m and int(m.group(1)) <= _MAX_CIG_SIZE:
        return name[m.end():]
    return name


def _pool_rank_label(pool_name: str) -> str:
    m = re.search(r"rank\s?(\d+)to(\d+)", pool_name.lower())
    if m:
        lo, hi = int(m.group(1)), int(m.group(2))
        return f"Rank {lo}-{hi}"
    m = re.search(r"rank\s?(\d+)", pool_name.lower())
    if m:
        return f"Rank {int(m.group(1))}"
    return ""


def _name_from_blueprint_filename(bp_xml: Path) -> str:
    raw = bp_xml.stem.replace("_", " ").strip()
    return re.sub(r"\s+", " ", raw)


def build_blueprint_pool_lookup(
    pool_dir: Path,
    bp_dir: Path,
    entity_names: dict[str, str],
    entity_names_by_filename: dict[str, str] | None = None,
    entity_name_tags: dict[str, str] | None = None,
    name_tag_placement: str = "append",
) -> tuple[dict[str, dict[str, list[str]]], dict[str, str]]:
    """Build {pool_uuid: {pool_label: [item_display_name, ...]}}."""
    entity_names_by_filename = entity_names_by_filename or {}
    entity_name_tags = entity_name_tags or {}
    pools: dict[str, dict] = {}
    pool_names: dict[str, str] = {}

    if not pool_dir.exists() or not bp_dir.exists():
        logger.warning(f"Blueprint pool dir missing: pool_dir={pool_dir.exists()}, bp_dir={bp_dir.exists()}")
        return pools, pool_names

    # Build index of blueprint UUID -> path for faster lookup.
    # Blueprint filenames are descriptive (e.g. bp_craft_grin_tractorbeam_s1.xml);
    # the actual UUID is the __ref attribute on the root element.
    bp_path_index: dict[str, Path] = {}
    for bp_xml in bp_dir.rglob("*.xml"):
        try:
            bp_root = ET.parse(bp_xml).getroot()
            bp_ref = bp_root.get("__ref")
            if bp_ref:
                bp_path_index[bp_ref] = bp_xml
        except ET.ParseError:
            continue

    logger.info(f"Blueprint pool dir: {len(list(pool_dir.rglob('*.xml')))} pool files, {len(bp_path_index)} blueprint files")

    for pool_xml in pool_dir.rglob("*.xml"):
        try:
            root = ET.parse(pool_xml).getroot()
        except ET.ParseError:
            continue

        pool_uuid = root.get("__ref")
        if not pool_uuid:
            continue

        pool_names[pool_uuid] = pool_xml.stem

        items: list[str] = []
        bp_refs = root.findall(".//BlueprintReward")
        logger.debug(f"Pool {pool_uuid} ({pool_xml.stem}): {len(bp_refs)} BlueprintReward(s)")
        for ref_el in bp_refs:
            bp_uuid = ref_el.get("blueprintRecord")
            if not bp_uuid:
                continue
            # Lookup blueprint XML by UUID (search recursively)
            bp_path = bp_path_index.get(bp_uuid)
            name = entity_names.get(bp_uuid)
            if not name and bp_path is not None:
                try:
                    bp_root = ET.parse(bp_path).getroot()
                    # entityClass lives on CraftingProcess_Creation child,
                    # not on the root element.
                    entity_class = bp_root.get("entityClass", "")
                    if not entity_class:
                        creation = bp_root.find(".//CraftingProcess_Creation")
                        if creation is not None:
                            entity_class = creation.get("entityClass", "")
                    name = entity_names.get(entity_class)
                    if not name:
                        # Try displayName on blueprint root
                        display_name = bp_root.get("displayName", "")
                        if display_name.startswith("@") and not is_sentinel_loc_ref(display_name):
                            name = display_name.lstrip("@")
                        elif display_name and not display_name.startswith("@"):
                            name = display_name
                except ET.ParseError:
                    pass
            if not name and bp_uuid in entity_names_by_filename:
                name = entity_names_by_filename[bp_uuid]
            if not name and bp_path is not None:
                name = _name_from_blueprint_filename(bp_path)
            if name:
                name = _strip_cig_size_prefix(name)
                tag = entity_name_tags.get(bp_uuid, "")
                if tag:
                    if name_tag_placement == "append":
                        name = f"{name} {tag}"
                    else:
                        name = f"{tag} {name}"
                items.append(name)
                logger.debug(f"  Blueprint {bp_uuid} -> {name}")
            else:
                logger.debug(f"  Blueprint {bp_uuid} -> NO NAME FOUND (bp_path={bp_path})")
        if items:
            items.sort()
            label = _pool_rank_label(pool_xml.stem)
            pools.setdefault(pool_uuid, {})[label] = items
            logger.info(f"Pool {pool_uuid} ({label}): {len(items)} items")
        else:
            logger.warning(f"Pool {pool_uuid} ({pool_xml.stem}): EMPTY - no items resolved")

    return pools, pool_names
