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
    personal_cooldown: int = 0
    abandoned_cooldown: int = 0


# ── Template resolution ────────────────────────────────────────────────────────

def _build_template_lookup(templates_dir: Path) -> dict[str, tuple[str, str]]:
    """Map contract template UUID → (title_loc_key, desc_loc_key).

    Some contracts don't carry inline ``ContractStringParam`` elements and
    instead inherit title/description from their template via ``LocID`` children.
    """
    out: dict[str, tuple[str, str]] = {}
    if not templates_dir.exists():
        return out
    for xml_file in templates_dir.rglob("*.xml"):
        try:
            root = ET.parse(xml_file).getroot()
            ref = root.get("__ref")
            if not ref:
                continue
            title_key = ""
            desc_key = ""
            for lid in root.findall(".//LocID"):
                val = lid.get("value", "")
                if not val or not val.startswith("@") or "LOC_EMPTY" in val or "UNINITIALIZED" in val:
                    continue
                key = val.lstrip("@")
                if "_title" in key.lower() and not title_key:
                    title_key = key
                elif "_desc" in key.lower() and not desc_key:
                    desc_key = key
            if title_key:
                out[ref] = (title_key, desc_key)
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

        # Handler types and their contract element names
        handler_configs = [
            ("ContractGeneratorHandler_Career", "CareerContract"),
            ("ContractGeneratorHandler_List", "Contract"),
        ]

        for handler_tag, contract_tag in handler_configs:
            for handler in root.findall(f".//{handler_tag}"):
                if handler.get("notForRelease") == "1":
                    continue

                # ── Handler-level flags ──────────────────────────────────
                # Chain/Unique are on the handler element, NOT on individual
                # contract elements.  Per-contract debugName "Intro" still
                # contributes "Starter" inside _process_contract.
                handler_flags: list[str] = []
                da = handler.find(".//defaultAvailability")
                if da is not None and da.get("onceOnly") == "1":
                    handler_flags.append("일회성")
                if len(handler.findall(".//ContractPrerequisite_CompletedContractTags")) > 0:
                    handler_flags.append("연속")

                # Extract handler-level cooldown from defaultAvailability.
                # hasPersonalCooldown="0" means the game ignores the
                # personalCooldownTime value; treat as 0 in that case.
                handler_personal_cd = 0
                handler_abandoned_cd = 0
                if da is not None:
                    try:
                        if da.get("hasPersonalCooldown", "0") == "1":
                            handler_personal_cd = int(da.get("personalCooldownTime", "0"))
                    except (ValueError, TypeError):
                        pass
                    try:
                        handler_abandoned_cd = int(da.get("abandonedCooldownTime", "0"))
                    except (ValueError, TypeError):
                        pass

                # Extract handler-level spawn breakdown (fallback when a
                # contract has no spawn info of its own).
                handler_spawns = spawnmod.extract_spawn_counts(handler)

                for contract in handler.findall(f".//{contract_tag}"):
                    _process_contract(
                        contract, template_lookup, reputation_lookup, blueprint_pools,
                        entity_names, missions, mission_blueprints, mission_bp_chance,
                        mission_items, pool_names, standings_lookup,
                        xml_file.stem, handler_flags, handler_spawns,
                        handler_personal_cd, handler_abandoned_cd,
                    )

    return missions, mission_blueprints, mission_bp_chance, mission_items


# ── Single-contract processor ──────────────────────────────────────────────────

def _process_contract(
    contract: ET.Element,
    template_lookup: dict[str, tuple[str, str]],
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
    handler_flags: list[str],
    handler_spawns,
    handler_personal_cd: int = 0,
    handler_abandoned_cd: int = 0,
) -> None:
    """Process one CareerContract or Contract element into the mission dicts.

    Builds a ``MissionVariant`` for each variant and stores it keyed by title.
    *handler_flags* and *handler_spawns* come from the enclosing handler element
    and are inherited by contracts that don't carry their own.
    """

    # ── Title and description loc keys ────────────────────────────────────
    title_key = ""
    desc_key = ""

    title_param = contract.find(".//ContractStringParam[@param='Title']")
    desc_param = contract.find(".//ContractStringParam[@param='Description']")

    if title_param is not None:
        title_key = title_param.get("value", "").lstrip("@")
    if desc_param is not None:
        desc_key = desc_param.get("value", "").lstrip("@")

    # Template fallback — for EITHER missing key (not just title).  The
    # template uses ``template`` (not ``templateReference``) and returns a
    # (title_key, desc_key) tuple built from LocID children.
    if not title_key or not desc_key:
        tmpl_uuid = contract.get("template", "")
        if tmpl_uuid and tmpl_uuid in template_lookup:
            tmpl_title, tmpl_desc = template_lookup[tmpl_uuid]
            if not title_key:
                title_key = tmpl_title
            if not desc_key:
                desc_key = tmpl_desc

    # Sentinel filtering — reject CIG system-sentinel loc-keys like
    # ``@LOC_UNINITIALIZED`` that would otherwise corrupt every UI
    # surface that falls back to that sentinel.
    if X.is_sentinel_loc_ref("@" + title_key):
        title_key = ""
    if X.is_sentinel_loc_ref("@" + desc_key):
        desc_key = ""

    if not title_key:
        return

    # ── System name ───────────────────────────────────────────────────────
    system_name = ""
    dn = contract.get("debugName", "") or debug_name
    dn_lower = dn.lower()
    for sys_name, display in mxml._SYSTEM_NAME.items():
        if sys_name.lower() in dn_lower:
            system_name = display
            break

    # ── Reputation XP ─────────────────────────────────────────────────────
    success_xp = 0
    failure_xp = 0

    for legacy_rep in contract.findall(".//ContractResult_LegacyReputation"):
        rep_amount = legacy_rep.find("contractResultReputationAmounts")
        if rep_amount is not None:
            reward_uuid = rep_amount.get("reward", "")
            xp = reputation_lookup.get(reward_uuid, 0)
            if xp > 0 and success_xp == 0:
                success_xp = xp
            elif xp < 0 and failure_xp == 0:
                failure_xp = xp

    # ScenarioProgress fallback
    if success_xp == 0:
        for sp in contract.findall(".//ContractResult_ScenarioProgress"):
            points = sp.get("PointsToAward", "")
            if not points:
                continue
            first_result = sp.find("./missionResults/Bool")
            if first_result is None or first_result.get("value") != "1":
                continue
            try:
                val = int(float(points))
            except (ValueError, TypeError):
                continue
            if val > 0:
                success_xp = val
                break

    # ── Rank name ─────────────────────────────────────────────────────────
    min_standing = contract.get("minStanding", "")
    rank_name = standings_lookup.get(min_standing, "") if min_standing and standings_lookup else ""

    # ── Difficulty & spawns ───────────────────────────────────────────────
    difficulty = mxml.extract_difficulty(contract)
    contract_spawns = spawnmod.extract_spawn_counts(contract)
    spawns_counts = (
        contract_spawns
        if any(contract_spawns.values())
        else handler_spawns
    )

    # ── Flags ─────────────────────────────────────────────────────────────
    # Inherit handler-level flags (Chain, Unique).  Contract generators use
    # different sentinel conventions than mission entity XMLs, so we cannot
    # reuse mxml.extract_mission_flags here.
    flags = list(handler_flags)

    # Per-contract "Starter" detection via debugName "Intro" substring
    contract_debug = contract.get("debugName", "")
    if "Intro" in contract_debug or "intro" in contract_debug:
        if "Starter" not in flags:
            flags.append("튜토리얼")

    if not flags:
        flags.append("일반")

    # ── Blueprint rewards ─────────────────────────────────────────────────
    null_uuid = "00000000-0000-0000-0000-000000000000"
    has_bp = False
    bp_chance = 0.0

    for bp_reward in contract.iter("BlueprintRewards"):
        pool_ref = bp_reward.get("blueprintPool", "")
        if not pool_ref or pool_ref == null_uuid or pool_ref not in blueprint_pools:
            continue
        has_bp = True
        try:
            bp_chance = max(bp_chance, float(bp_reward.get("chance", "1")))
        except (ValueError, TypeError):
            bp_chance = max(bp_chance, 1.0)
        pools_by_label = blueprint_pools[pool_ref]
        title_pools = mission_blueprints.setdefault(title_key, {})
        title_pools.setdefault(system_name or "(unknown)", {}).update(pools_by_label)

    bp_variant_name = contract.get("debugName", "") or debug_name

    # ── Item rewards ──────────────────────────────────────────────────────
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

    # ── Contract-level cooldown overrides (ContractIntParam) ────────────
    # Per-contract intParamOverrides/ContractIntParam can override
    # PersonalCooldownTime and AbandonedCooldownTime from the handler's
    # defaultAvailability.
    # 0 is a meaningful override (explicitly disables cooldown for this
    # contract variant), so we track whether each param was seen.
    effective_personal_cd = handler_personal_cd
    effective_abandoned_cd = handler_abandoned_cd
    for ip in contract.findall(".//ContractIntParam"):
        pname = ip.get("param", "")
        try:
            val = int(ip.get("value", "0"))
        except (ValueError, TypeError):
            continue
        if pname == "PersonalCooldownTime":
            effective_personal_cd = val
        elif pname == "AbandonedCooldownTime":
            effective_abandoned_cd = val

    # ── Build and store the variant ───────────────────────────────────────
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
        personal_cooldown=effective_personal_cd,
        abandoned_cooldown=effective_abandoned_cd,
    )
    missions.setdefault(title_key, []).append(variant)

    # ── Sub-contracts ─────────────────────────────────────────────────────
    for sub in contract.findall(".//subContracts/SubContract"):
        sub_title_el = sub.find(".//ContractStringParam[@param='Title']")
        sub_desc_el = sub.find(".//ContractStringParam[@param='Description']")
        sub_title = sub_title_el.get("value", "").lstrip("@") if sub_title_el is not None else ""
        sub_desc = sub_desc_el.get("value", "").lstrip("@") if sub_desc_el is not None else ""
        if not sub_title or X.is_sentinel_loc_ref("@" + sub_title):
            continue
        if X.is_sentinel_loc_ref("@" + sub_desc):
            sub_desc = ""
        sub_variant = MissionVariant(
            system_name=variant.system_name,
            success_xp=variant.success_xp,
            failure_xp=variant.failure_xp,
            desc_key=sub_desc if sub_desc else variant.desc_key,
            flags=list(variant.flags),
            spawn_counts=variant.spawn_counts,
            difficulty=variant.difficulty,
            has_bp=variant.has_bp,
            bp_chance=variant.bp_chance,
            bp_variant_name=variant.bp_variant_name,
            rank_name=variant.rank_name,
            personal_cooldown=variant.personal_cooldown,
            abandoned_cooldown=variant.abandoned_cooldown,
        )
        missions.setdefault(sub_title, []).append(sub_variant)

        # Copy blueprint pool data for sub-contracts — they inherit the
        # parent contract's blueprint rewards (Smart Citizen lines 3161–3172).
        if has_bp and sub_title != title_key:
            for bp_elem in contract.iter("BlueprintRewards"):
                sub_pool_uuid = bp_elem.get("blueprintPool", "")
                if not sub_pool_uuid or sub_pool_uuid == null_uuid:
                    continue
                if sub_pool_uuid not in blueprint_pools:
                    continue
                sub_pools = mission_blueprints.setdefault(sub_title, {})
                sub_pools.setdefault(system_name or "(unknown)", {}).update(
                    blueprint_pools[sub_pool_uuid]
                )
            mission_bp_chance.setdefault(sub_title, bp_chance)
