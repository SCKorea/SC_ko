"""Contract generator scanning — walk contract generator XMLs to build a
structured map of mission titles → variants with full metadata.

Introduces ``MissionVariant``, a dataclass that replaces the fragile 11-element
tuple previously threaded through ``_process_contract``.
"""

import logging
from dataclasses import dataclass, field
from pathlib import Path

from lxml import etree as ET

from . import _xml_utils as X
from . import _spawns as spawnmod
from . import _mission_xml as mxml

logger = logging.getLogger(__name__)


# ── MissionVariant dataclass ───────────────────────────────────────────────────

@dataclass
class MissionVariant:
    """One variant of a mission contract, carrying all augmentation metadata."""
    system_name: str = ""
    success_xp: int = 0
    failure_xp: int = 0
    desc_key: str = ""
    flags: list[str] = field(default_factory=list)
    spawn_counts: spawnmod.SpawnBreakdown = field(default_factory=spawnmod.empty_spawn_breakdown)
    difficulty: str = ""
    has_bp: bool = False
    bp_chance: float = 0.0
    bp_variant_name: str = ""
    rank_name: str = ""


# ── Template resolution ────────────────────────────────────────────────────────

def _build_template_lookup(templates_dir: Path) -> dict[str, ET.Element]:
    out: dict[str, ET.Element] = {}
    if not templates_dir.exists():
        return out
    for xml_file in templates_dir.rglob("*.xml"):
        try:
            root = ET.parse(xml_file).getroot()
            ref = root.get("__ref")
            if ref:
                out[ref] = root
        except ET.ParseError:
            continue
    return out


# ── Variant label helper ───────────────────────────────────────────────────────

def variant_label_short(debug_name: str) -> str:
    """Extract a short, human-readable variant label from a contract debugName.

    Strips common family prefixes (Bounty Hunters Guild career / bounties /
    elimination) so the region or distinguishing token becomes the label.
    Falls back to the final underscore-separated token for unfamiliar contracts.
    """
    if not debug_name:
        return ""
    for prefix in (
        "BountyHuntersGuild_Bounties_",
        "BountyHuntersGuild_Bounty_",
        "BountyHuntersGuild_",
    ):
        if debug_name.startswith(prefix):
            tail = debug_name[len(prefix):]
            logger.debug(f"Stripped prefix '{prefix}' from debugName '{debug_name}' to '{tail.split('_', 1)[0]}'")
            return tail.split("_", 1)[0]
    logger.debug(f"No known prefix stripped from debugName '{debug_name}' to '{debug_name.rsplit('_', 1)[-1]}', using fallback")
    return debug_name.rsplit("_", 1)[-1]


# ── Top-level scanner ──────────────────────────────────────────────────────────

def scan_contract_generators(
    contractgen_dir: Path,
    reputation_lookup: dict[str, int],
    blueprint_pools: dict[str, dict],
    entity_names: dict[str, str],
    xml_path_index: dict | None = None,
    records_dir: Path | None = None,
    pool_names: dict[str, str] | None = None,
    standings_lookup: dict[str, str] | None = None,
) -> tuple[dict, dict, dict, dict]:
    """Scan contract generators → (missions_dict, mission_blueprints, bp_chance, items).

    *missions_dict* maps title_key → list[MissionVariant].
    """
    if not contractgen_dir.exists():
        return {}, {}, {}, {}

    pool_names = pool_names or {}
    standings_lookup = standings_lookup or {}
    templates_dir = contractgen_dir.parent / "contracttemplates"
    template_lookup = _build_template_lookup(templates_dir)

    xml_files = (
        X.index_rglob(xml_path_index, contractgen_dir, records_dir)
        if xml_path_index is not None and records_dir is not None
        else contractgen_dir.rglob("*.xml")
    )

    missions: dict[str, list[MissionVariant]] = {}
    mission_blueprints: dict[str, dict] = {}
    mission_bp_chance: dict[str, float] = {}
    mission_items: dict[str, list[str]] = {}

    for xml_file in xml_files:
        try:
            root = ET.parse(xml_file).getroot()
        except ET.ParseError:
            logger.error(f"Failed to parse {xml_file}, skipping.")
            continue

        for handler in root.findall(".//ContractGeneratorHandler_Career"):
            career_contracts = handler.findall(".//CareerContract")
            for cc in career_contracts:
                _process_contract(
                    cc, template_lookup, reputation_lookup, blueprint_pools,
                    entity_names, missions, mission_blueprints, mission_bp_chance,
                    mission_items, pool_names, standings_lookup,
                    xml_file.stem, is_career=True,
                )

        for handler in root.findall(".//ContractGeneratorHandler_List"):
            contracts = handler.findall(".//Contract")
            for c in contracts:
                _process_contract(
                    c, template_lookup, reputation_lookup, blueprint_pools,
                    entity_names, missions, mission_blueprints, mission_bp_chance,
                    mission_items, pool_names, standings_lookup,
                    xml_file.stem, is_career=False,
                )

    return missions, mission_blueprints, mission_bp_chance, mission_items


# ── Single-contract processor ──────────────────────────────────────────────────

def _process_contract(
    contract: ET.Element,
    template_lookup: dict[str, ET.Element],
    reputation_lookup: dict[str, int],
    blueprint_pools: dict[str, dict],
    entity_names: dict[str, str],
    missions: dict[str, list],
    mission_blueprints: dict[str, dict],
    mission_bp_chance: dict[str, float],
    mission_items: dict[str, list[str]],
    pool_names: dict[str, str],
    standings_lookup: dict[str, str],
    debug_name: str,
    is_career: bool,
) -> None:
    """Process one CareerContract or Contract element into the mission dicts.

    Builds a ``MissionVariant`` for each variant and stores it keyed by title.
    """

    # Resolve template references
    template_ref = contract.get("templateReference", "")
    if template_ref and template_ref in template_lookup:
        contract = template_lookup[template_ref]

    # Title and description loc keys
    title_key = ""
    desc_key = ""
    for param in contract.findall(".//ContractStringParam"):
        pname = param.get("param", "")
        val = param.get("value", "")
        if pname == "Title" and val.startswith("@"):
            title_key = val.lstrip("@")
        elif pname == "Description" and val.startswith("@"):
            desc_key = val.lstrip("@")

    # Template fallback for title
    if not title_key:
        title_key = contract.get("title", "")
        if title_key.startswith("@"):
            title_key = title_key.lstrip("@")

    if not title_key:
        return

    # System name
    system_name = ""
    dn = contract.get("debugName", "") or debug_name
    dn_lower = dn.lower()
    for sys_name, display in mxml._SYSTEM_NAME.items():
        if sys_name.lower() in dn_lower:
            system_name = display
            break

    # Reputation XP
    success_xp = 0
    failure_xp = 0
    rep_scope = ""
    rank_name = ""

    for rep_result in contract.findall(".//ContractResult_LegacyReputation"):
        outcome = rep_result.get("outcome", "")
        scope = rep_result.get("reputationScope", "")
        reward_uuid = rep_result.get("reward", "")
        xp = reputation_lookup.get(reward_uuid, 0)
        if outcome == "Success" and xp > success_xp:
            success_xp = xp
            rep_scope = scope
        elif outcome == "Failure":
            failure_xp -= xp

    # ScenarioProgress fallback
    if success_xp == 0:
        for sp in contract.findall(".//ContractResult_ScenarioProgress"):
            reward_uuid = sp.get("reward", "")
            xp = reputation_lookup.get(reward_uuid, 0)
            if xp > success_xp:
                success_xp = xp
                rep_scope = sp.get("reputationScope", "")

    # Standing rank name
    if rep_scope and standings_lookup:
        rank_name = standings_lookup.get(rep_scope, "")

    # Difficulty, spawns, flags — use shared helpers from _mission_xml / _spawns
    difficulty = mxml.extract_difficulty(contract)
    spawns_counts = spawnmod.extract_spawn_counts(contract)
    flags = mxml.extract_mission_flags(contract)

    # Detect starter missions via missing minStanding requirement
    # or "Intro" in the contract's debug name.
    contract_debug = contract.get("debugName", "")
    if "Intro" in contract_debug or "intro" in contract_debug:
        if "Starter" not in flags:
            flags.append("Starter")
    if not flags:
        flags.append("Standard")

    # Blueprint rewards
    has_bp = False
    bp_chance = 0.0
    bp_variant_name = ""

    for bp_reward in contract.findall(".//BlueprintRewards"):
        has_bp = True
        pool_ref = bp_reward.get("blueprintPool", "")
        try:
            bp_chance = max(bp_chance, float(bp_reward.get("chance", "1")))
        except (ValueError, TypeError):
            bp_chance = max(bp_chance, 1.0)
        if pool_ref and pool_ref in blueprint_pools:
            pools_by_label = blueprint_pools[pool_ref]
            title_pools = mission_blueprints.setdefault(title_key, {})
            title_pools.setdefault(system_name or "(unknown)", {}).update(pools_by_label)

    bp_variant_name = contract.get("debugName", "") or debug_name

    # Item rewards
    null_uuid = "00000000-0000-0000-0000-000000000000"
    items: list[str] = []
    for item_result in contract.findall(".//ContractResult_Item"):
        item_ref = item_result.get("entityClass", "")
        if item_ref and item_ref != null_uuid and item_ref in entity_names:
            name = entity_names[item_ref]
            if name and name not in items:
                items.append(name)
    for item_award in contract.findall(".//ItemAwardEntityClass"):
        item_ref = item_award.get("entityClass", "")
        if item_ref and item_ref != null_uuid and item_ref in entity_names:
            name = entity_names[item_ref]
            if name and name not in items:
                items.append(name)
    if items:
        existing = mission_items.setdefault(title_key, [])
        for name in items:
            if name not in existing:
                existing.append(name)

    # Build the MissionVariant
    variant = MissionVariant(
        system_name=system_name,
        success_xp=success_xp,
        failure_xp=failure_xp,
        desc_key=desc_key,
        flags=flags,
        spawn_counts=spawns_counts,
        difficulty=difficulty,
        has_bp=has_bp,
        bp_chance=bp_chance,
        bp_variant_name=bp_variant_name,
        rank_name=rank_name,
    )
    missions.setdefault(title_key, []).append(variant)

    # Sub-contracts inherit most data from the parent but override
    # title/desc keys (e.g. bounty chains with per-target sub-contracts).
    for sub in contract.findall(".//subContracts/SubContract"):
        sub_title_el = sub.find(".//ContractStringParam[@param='Title']")
        sub_desc_el = sub.find(".//ContractStringParam[@param='Description']")
        sub_title = sub_title_el.get("value", "").lstrip("@") if sub_title_el is not None else ""
        sub_desc = sub_desc_el.get("value", "").lstrip("@") if sub_desc_el is not None else ""
        if not sub_title or X.is_sentinel_loc_ref("@" + sub_title):
            continue
        if X.is_sentinel_loc_ref("@" + sub_desc):
            sub_desc = ""
        # Sub-contract gets a copy of the variant with overridden desc_key
        sub_variant = MissionVariant(
            system_name=variant.system_name,
            success_xp=variant.success_xp,
            failure_xp=variant.failure_xp,
            desc_key=sub_desc,
            flags=list(variant.flags),
            spawn_counts=variant.spawn_counts,
            difficulty=variant.difficulty,
            has_bp=variant.has_bp,
            bp_chance=variant.bp_chance,
            bp_variant_name=variant.bp_variant_name,
            rank_name=variant.rank_name,
        )
        missions.setdefault(sub_title, []).append(sub_variant)
