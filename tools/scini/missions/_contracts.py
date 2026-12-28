"""Contract generator scanning — walk contract generator XMLs to build a
structured map of mission titles → variants with full metadata.

XML extraction (:func:`contractgen_facts`) is separated from localization and
lookup rendering (:func:`render_contractgen_facts`) so the multi-gigabyte
contractgenerator XML tree is parsed once per DataForge build and cached as
loc-free facts under ``.lookups/contractgen_facts.pkl``.
"""

import logging
import re
from dataclasses import dataclass, field, replace
from pathlib import Path

from lxml import etree as ET

from . import _blueprints as bpools
from . import _mission_xml as mxml
from . import _spawns as spawnmod
from . import _xml_utils as X

logger = logging.getLogger(__name__)

_KNOWN_SYSTEMS = {"Stanton", "Pyro", "Nyx", "Odin", "Castra", "Terra", "Desert", "ArcCorp", "Crusader"}
_REGION_TOKEN_RE = re.compile(r"^Region[A-Z][0-9]*$")
_NULL_UUID = "00000000-0000-0000-0000-000000000000"
_CONTRACT_DEFAULTS = {
    "unknown_system": "(unknown)",
}


class ContractScanFailed(Exception):
    """Raised when more contracts failed than succeeded, or the scan aborted empty."""

    def __init__(self, skipped: int, total: int, first: str):
        super().__init__(
            f"{skipped} of {total} contracts could not be read. The first: {first}"
            if total else f"The contract scan stopped: {first}"
        )
        self.skipped = skipped
        self.total = total
        self.first = first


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
    rep_track: str = ""
    turret_info: str = ""
    guild_xp: int = 0
    success_penalties: tuple[tuple[str, int], ...] = ()


# ── Template resolution ────────────────────────────────────────────────────────

def _build_template_lookup(
    templates_dir: Path,
    xml_path_index: dict | None = None,
    records_dir: Path | None = None,
) -> dict[str, tuple[str, str]]:
    """Map contract template UUID → (title_loc_key, desc_loc_key)."""
    out: dict[str, tuple[str, str]] = {}
    if not templates_dir.exists():
        return out
    xml_files = (
        X.index_rglob(xml_path_index, templates_dir, records_dir)
        if xml_path_index is not None and records_dir is not None
        else templates_dir.rglob("*.xml")
    )
    for xml_file, raw in X.iter_xml_bytes(xml_files):
        if raw is None:
            continue
        try:
            root = ET.fromstring(raw)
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


# ── System & variant label helpers ─────────────────────────────────────────────

def _localize_system_token(token: str) -> str:
    parts = [mxml._SYSTEM_NAME.get(part, part) for part in token.split("/")]
    return "/".join(parts)


def _extract_system(name: str, fallback: str = "") -> str:
    """Pick system token(s) and optional Region marker from *name*, else *fallback*."""
    if not name:
        return fallback
    sys_token = None
    region_token = None
    for token in name.split("_"):
        sub = token.split("/")
        if sub and all(s in _KNOWN_SYSTEMS for s in sub):
            sys_token = _localize_system_token(token)
            region_token = None
        elif sys_token and _REGION_TOKEN_RE.match(token):
            region_token = token
    if sys_token is None:
        dn_lower = name.lower()
        for sys_name, display in mxml._SYSTEM_NAME.items():
            if sys_name.lower() in dn_lower:
                return display
        return fallback
    return f"{sys_token} {region_token}" if region_token else sys_token


def variant_label_short(debug_name: str) -> str:
    """Extract a short, human-readable variant label from a contract debugName."""
    if not debug_name:
        return ""
    for prefix in (
        "BountyHuntersGuild_Bounties_",
        "BountyHuntersGuild_Bounty_",
        "BountyHuntersGuild_",
    ):
        if debug_name.startswith(prefix):
            tail = debug_name[len(prefix):]
            return tail.split("_", 1)[0]
    return debug_name.rsplit("_", 1)[-1]


def _merge_blueprint_pool(
    mission_blueprints: dict,
    title_key: str,
    system_name: str,
    pool_key,
    pool_items: list[str],
    pool_label: str,
) -> None:
    """Store pool items keyed by pool identity rather than label alone (smart-citizen #360)."""
    per_system = mission_blueprints.setdefault(title_key, {})
    per_pool = per_system.setdefault(system_name, {})
    _label, existing_items = per_pool.setdefault(pool_key, (pool_label, []))
    for item in pool_items:
        if item not in existing_items:
            existing_items.append(item)


def _parse_int_attr(value: str, default: int = 0) -> int:
    try:
        return int(value)
    except (ValueError, TypeError):
        pass
    try:
        as_float = float(value)
        if as_float.is_integer():
            return int(as_float)
    except (ValueError, TypeError, OverflowError):
        pass
    return default


def calculated_reward_titles_in(root: ET.Element, titles: set[str]) -> None:
    """Record contract titles using dynamic ContractResult_CalculatedReward."""
    for contract in root.findall(".//CareerContract") + root.findall(".//Contract"):
        if contract.find(".//ContractResult_CalculatedReward") is None:
            continue
        title_param = contract.find(".//ContractStringParam[@param='Title']")
        if title_param is not None:
            titles.add(title_param.get("value", "").lstrip("@"))


# ── Loc-free XML fact extraction (cached per DataForge build) ──────────────────

def _extract_contract_fact(
    contract: ET.Element,
    template_lookup: dict[str, tuple[str, str]],
    handler_debug: str,
    handler_system_name: str,
    handler_flags: list[str],
    handler_spawns: spawnmod.SpawnBreakdown,
    handler_turrets: str,
    handler_personal_cd: int,
    handler_abandoned_cd: int,
    handler_title_key: str = "",
    handler_desc_key: str = "",
    is_intro: bool = False,
) -> tuple | None:
    """Extract pure XML facts (builtins only) for one contract element."""
    title_key = ""
    desc_key = ""

    title_param = contract.find(".//ContractStringParam[@param='Title']")
    desc_param = contract.find(".//ContractStringParam[@param='Description']")

    if title_param is not None:
        val = title_param.get("value", "")
        if not X.is_sentinel_loc_ref(val):
            title_key = val.lstrip("@")
    if desc_param is not None:
        val = desc_param.get("value", "")
        if not X.is_sentinel_loc_ref(val):
            desc_key = val.lstrip("@")

    if not title_key or not desc_key:
        tmpl_uuid = contract.get("template", "")
        if tmpl_uuid and tmpl_uuid in template_lookup:
            tmpl_title, tmpl_desc = template_lookup[tmpl_uuid]
            if not title_key:
                title_key = tmpl_title
            if not desc_key:
                desc_key = tmpl_desc

    if not title_key and handler_title_key:
        title_key = handler_title_key
    if not desc_key and handler_desc_key:
        desc_key = handler_desc_key

    if X.is_sentinel_loc_ref("@" + title_key):
        title_key = ""
    if X.is_sentinel_loc_ref("@" + desc_key):
        desc_key = ""

    if not title_key:
        return None

    contract_debug = contract.get("debugName", "")
    system_name = _extract_system(contract_debug, handler_system_name)

    reward_entries: list[tuple[str, str, str, bool, bool, bool]] = []
    for legacy_rep in contract.findall(".//ContractResult_LegacyReputation"):
        rep_amount = legacy_rep.find("contractResultReputationAmounts")
        if rep_amount is None:
            continue
        reward_uuid = rep_amount.get("reward", "")
        if not reward_uuid:
            continue
        rep_scope = rep_amount.get("reputationScope", "")
        faction_uuid = rep_amount.get("factionReputation", "")
        results = [
            b.get("value", "0")
            for b in legacy_rep.findall("./missionResults/Bool")
        ]
        if not results:
            is_success = True
            explicit_success = False
            is_failure = True
        else:
            explicit_success = results[0] == "1"
            is_success = explicit_success
            is_failure = (len(results) > 2 and results[2] == "1") or (results[0] != "1")
        reward_entries.append(
            (reward_uuid, rep_scope, faction_uuid, is_success, explicit_success, is_failure)
        )

    scenario_xp = 0
    for sp in contract.findall(".//ContractResult_ScenarioProgress"):
        points = sp.get("PointsToAward", "")
        if not points:
            continue
        first_result = sp.find("./missionResults/Bool")
        if first_result is None or first_result.get("value") != "1":
            continue
        try:
            val = int(float(points))
        except (ValueError, TypeError, OverflowError):
            continue
        if val > 0:
            scenario_xp = val
            break

    min_standing = contract.get("minStanding", "")
    difficulty = mxml.extract_difficulty(contract)
    contract_spawns = spawnmod.extract_spawn_counts(contract)
    spawns_counts = (
        contract_spawns
        if any(contract_spawns.values())
        else handler_spawns
    )
    turret_info = spawnmod.extract_turret_info(contract) or handler_turrets or ""

    flags = list(handler_flags)
    if (is_intro or "intro" in contract_debug.lower()) and mxml._MISSION_FLAGS["tutorial"] not in flags:
        flags.append(mxml._MISSION_FLAGS["tutorial"])
    if not flags:
        flags.append(mxml._MISSION_FLAGS["normal"])

    bp_rewards: list[tuple[str, float]] = []
    for bp_reward in contract.iter("BlueprintRewards"):
        pool_ref = bp_reward.get("blueprintPool", "")
        if not pool_ref or pool_ref == _NULL_UUID:
            continue
        try:
            chance_val = float(bp_reward.get("chance", "1"))
        except (ValueError, TypeError):
            chance_val = 1.0
        bp_rewards.append((pool_ref, chance_val))

    bp_variant_name = contract_debug or handler_debug

    item_refs: list[str] = []
    for item_result in contract.findall(".//ContractResult_Item"):
        item_ref = item_result.get("entityClass", "")
        if item_ref and item_ref != _NULL_UUID:
            item_refs.append(item_ref)
    for item_award in contract.findall(".//ItemAwardEntityClass"):
        item_ref = item_award.get("entityClass", "")
        if item_ref and item_ref != _NULL_UUID:
            item_refs.append(item_ref)

    effective_personal_cd = handler_personal_cd
    effective_abandoned_cd = handler_abandoned_cd
    for ip in contract.findall(".//ContractIntParam"):
        pname = ip.get("param", "")
        val = _parse_int_attr(ip.get("value", "0"))
        if pname == "PersonalCooldownTime":
            effective_personal_cd = val
        elif pname == "AbandonedCooldownTime":
            effective_abandoned_cd = val

    sub_contracts: list[tuple[str, str]] = []
    for sub in contract.findall(".//subContracts/SubContract"):
        sub_title_el = sub.find(".//ContractStringParam[@param='Title']")
        sub_desc_el = sub.find(".//ContractStringParam[@param='Description']")
        sub_title = sub_title_el.get("value", "").lstrip("@") if sub_title_el is not None else ""
        sub_desc = sub_desc_el.get("value", "").lstrip("@") if sub_desc_el is not None else ""
        if not sub_title or X.is_sentinel_loc_ref("@" + sub_title):
            continue
        if X.is_sentinel_loc_ref("@" + sub_desc):
            sub_desc = ""
        sub_contracts.append((sub_title, sub_desc))

    return (
        title_key,
        desc_key,
        system_name,
        tuple(reward_entries),
        scenario_xp,
        min_standing,
        difficulty,
        spawns_counts,
        turret_info,
        tuple(flags),
        tuple(bp_rewards),
        bp_variant_name,
        tuple(item_refs),
        effective_personal_cd,
        effective_abandoned_cd,
        tuple(sub_contracts),
    )


def contractgen_facts(
    contractgen_dir: Path,
    xml_path_index: dict | None = None,
    records_dir: Path | None = None,
) -> tuple[list[tuple], set[str]]:
    """Stream-parse contract generator XMLs once into loc-free builtins for caching.

    Parses one file at a time (without batching raw bytes across files) because
    individual contractgenerator XMLs can exceed tens or hundreds of megabytes.
    """
    if not contractgen_dir.exists():
        return [], set()

    templates_dir = contractgen_dir.parent / "contracttemplates"
    template_lookup = _build_template_lookup(
        templates_dir, xml_path_index=xml_path_index, records_dir=records_dir,
    )
    xml_files = (
        X.index_rglob(xml_path_index, contractgen_dir, records_dir)
        if xml_path_index is not None and records_dir is not None
        else sorted(contractgen_dir.rglob("*.xml"))
    )

    records: list[tuple] = []
    calc_reward_titles: set[str] = set()
    walk_error = ""
    skipped_contracts = 0
    built_contracts = 0
    first_skip = ""

    handler_configs = (
        ("ContractGeneratorHandler_Career", "CareerContract", True),
        ("ContractGeneratorHandler_List", "Contract", False),
        ("ContractGeneratorHandler_LinearSeries", "Contract", False),
    )

    try:
        for xml_file in xml_files:
            try:
                root = X.parse_xml_file(xml_file)
            except (ET.ParseError, OSError):
                logger.warning("Failed to parse %s, skipping.", xml_file)
                continue

            calculated_reward_titles_in(root, calc_reward_titles)

            for handler_tag, contract_tag, include_intro_contracts in handler_configs:
                for handler in root.findall(f".//{handler_tag}"):
                    if handler.get("notForRelease") == "1":
                        continue

                    handler_debug = handler.get("debugName", "") or xml_file.stem
                    handler_system_name = _extract_system(handler_debug, "")

                    handler_title_key = ""
                    handler_desc_key = ""
                    h_params = handler.find("contractParams")
                    if h_params is not None:
                        ht_param = h_params.find(".//ContractStringParam[@param='Title']")
                        hd_param = h_params.find(".//ContractStringParam[@param='Description']")
                        if ht_param is not None:
                            val = ht_param.get("value", "")
                            if not X.is_sentinel_loc_ref(val):
                                handler_title_key = val.lstrip("@")
                        if hd_param is not None:
                            val = hd_param.get("value", "")
                            if not X.is_sentinel_loc_ref(val):
                                handler_desc_key = val.lstrip("@")

                    handler_flags: list[str] = []
                    da = handler.find(".//defaultAvailability")
                    if da is not None and da.get("onceOnly") == "1":
                        handler_flags.append(mxml._MISSION_FLAGS["once_only"])
                    if len(handler.findall(".//ContractPrerequisite_CompletedContractTags")) > 0:
                        handler_flags.append(mxml._MISSION_FLAGS["linked"])

                    handler_personal_cd = 0
                    handler_abandoned_cd = 0
                    if da is not None:
                        if da.get("hasPersonalCooldown", "0") == "1":
                            handler_personal_cd = _parse_int_attr(da.get("personalCooldownTime", "0"))
                        handler_abandoned_cd = _parse_int_attr(da.get("abandonedCooldownTime", "0"))

                    try:
                        handler_spawns = spawnmod.extract_spawn_counts(
                            handler, exclude_within=("CareerContract", "Contract"),
                        )
                    except Exception as error:
                        logger.warning(
                            "Skipped shared spawns of handler %s: %s: %s",
                            handler_debug or "?", type(error).__name__, error,
                        )
                        handler_spawns = spawnmod.empty_spawn_breakdown()

                    try:
                        handler_turrets = spawnmod.extract_turret_info(
                            handler, exclude_within=("CareerContract", "Contract"),
                        ) or ""
                    except Exception as error:
                        logger.warning(
                            "Skipped shared turrets of handler %s: %s: %s",
                            handler_debug or "?", type(error).__name__, error,
                        )
                        handler_turrets = ""

                    contract_items: list[tuple[ET.Element, bool]] = []
                    if include_intro_contracts:
                        for intro_c in handler.findall("./introContracts/Contract"):
                            contract_items.append((intro_c, True))
                    for c in handler.findall(f".//{contract_tag}"):
                        contract_items.append((c, False))

                    for contract, is_intro in contract_items:
                        try:
                            if contract.get("notForRelease") == "1":
                                continue
                            fact = _extract_contract_fact(
                                contract, template_lookup, handler_debug,
                                handler_system_name, handler_flags, handler_spawns,
                                handler_turrets, handler_personal_cd, handler_abandoned_cd,
                                handler_title_key=handler_title_key,
                                handler_desc_key=handler_desc_key,
                                is_intro=is_intro,
                            )
                            if fact is not None:
                                records.append(fact)
                                built_contracts += 1
                        except Exception as error:
                            skip = f"{contract.get('debugName', '?')}: {type(error).__name__}: {error}"
                            logger.warning("Skipped contract %s", skip)
                            skipped_contracts += 1
                            first_skip = first_skip or skip
    except Exception as error:
        logger.warning("Error scanning contract generators: %s", error)
        walk_error = f"{type(error).__name__}: {error}"

    if skipped_contracts > built_contracts:
        raise ContractScanFailed(
            skipped_contracts, skipped_contracts + built_contracts, first_skip,
        )
    if walk_error and not built_contracts:
        raise ContractScanFailed(0, 0, walk_error)

    return records, calc_reward_titles


def render_contractgen_facts(
    facts: tuple[list[tuple], set[str]],
    reputation_lookup: dict[str, int],
    blueprint_pools: dict[str, list[str]],
    entity_names: dict[str, str],
    pool_names: dict[str, str] | None = None,
    standings_lookup: dict[str, str] | None = None,
    standing_track_lookup: dict[str, str] | None = None,
    calculated_reward_titles: set[str] | None = None,
    guild_scope_uuids: set[str] | None = None,
    guild_reward_uuids: set[str] | None = None,
    faction_names: dict[str, str] | None = None,
) -> tuple[dict, dict, dict, dict]:
    """Resolve cached contractgen XML facts against current localized lookups."""
    records, cached_calc_titles = facts
    if calculated_reward_titles is not None:
        calculated_reward_titles.update(cached_calc_titles)

    pool_names = pool_names or {}
    standings_lookup = standings_lookup or {}
    standing_track_lookup = standing_track_lookup or {}
    guild_scope_uuids = guild_scope_uuids or set()
    guild_reward_uuids = guild_reward_uuids or set()
    faction_names = faction_names or {}

    missions: dict[str, list[MissionVariant]] = {}
    mission_blueprints: dict[str, dict[str, dict]] = {}
    mission_bp_chance: dict[str, float] = {}
    mission_items: dict[str, list[str]] = {}

    for (
        title_key,
        desc_key,
        system_name,
        reward_entries,
        scenario_xp,
        min_standing,
        difficulty,
        spawns_counts,
        turret_info,
        flags,
        bp_rewards,
        bp_variant_name,
        item_refs,
        personal_cd,
        abandoned_cd,
        sub_contracts,
    ) in records:
        success_xp = 0
        guild_xp = 0
        failure_xp = 0
        success_penalties: list[tuple[str, int]] = []
        for entry in reward_entries:
            if isinstance(entry, tuple) and len(entry) >= 6:
                reward_uuid, rep_scope, faction_uuid, is_success, explicit_success, is_failure = entry[:6]
            elif isinstance(entry, tuple) and len(entry) >= 4:
                reward_uuid, rep_scope, is_success, is_failure = entry[:4]
                faction_uuid = ""
                explicit_success = is_success and not is_failure
            else:
                reward_uuid, rep_scope, faction_uuid = entry, "", ""
                is_success, explicit_success, is_failure = True, False, True
            xp = reputation_lookup.get(reward_uuid, 0)
            if xp > 0 and is_success:
                is_guild = (
                    (rep_scope in guild_scope_uuids)
                    or (reward_uuid in guild_reward_uuids)
                )
                if is_guild:
                    if guild_xp == 0:
                        guild_xp = xp
                elif success_xp == 0:
                    success_xp = xp
            elif xp < 0:
                if explicit_success:
                    pen = (faction_names.get(faction_uuid, ""), xp)
                    if pen not in success_penalties:
                        success_penalties.append(pen)
                elif is_failure and failure_xp == 0:
                    failure_xp = xp
        if success_xp == 0 and scenario_xp > 0:
            success_xp = scenario_xp

        rank_name = standings_lookup.get(min_standing, "") if min_standing else ""
        rep_track = standing_track_lookup.get(min_standing, "") if min_standing else ""

        has_bp = False
        bp_chance = 0.0
        first_bp_chance: float | None = None
        contract_pools_by_label: dict[str, tuple[list[str], list[str]]] = {}
        for pool_ref, chance_val in bp_rewards:
            if pool_ref not in blueprint_pools:
                continue
            has_bp = True
            bp_chance = max(bp_chance, chance_val)
            if first_bp_chance is None:
                first_bp_chance = chance_val
            pool_label = bpools._pool_rank_label(pool_names.get(pool_ref, ""))
            label_uuids, label_items = contract_pools_by_label.setdefault(pool_label, ([], []))
            if pool_ref not in label_uuids:
                label_uuids.append(pool_ref)
            for item in blueprint_pools[pool_ref]:
                if item not in label_items:
                    label_items.append(item)

        items: list[str] = []
        for item_ref in item_refs:
            name = entity_names.get(item_ref)
            if name and name not in items:
                items.append(name)

        variant = MissionVariant(
            system_name=system_name,
            success_xp=success_xp,
            failure_xp=failure_xp,
            desc_key=desc_key,
            flags=list(flags),
            spawn_counts=spawns_counts,
            difficulty=difficulty,
            has_bp=has_bp,
            bp_chance=bp_chance,
            bp_variant_name=bp_variant_name,
            rank_name=rank_name,
            personal_cooldown=personal_cd,
            abandoned_cooldown=abandoned_cd,
            rep_track=rep_track,
            turret_info=turret_info,
            guild_xp=guild_xp,
            success_penalties=tuple(success_penalties),
        )
        missions.setdefault(title_key, []).append(variant)

        sys_key = system_name or _CONTRACT_DEFAULTS["unknown_system"]
        for pool_label, (label_uuids, label_items) in contract_pools_by_label.items():
            _merge_blueprint_pool(
                mission_blueprints, title_key, sys_key,
                tuple(sorted(label_uuids)), label_items, pool_label,
            )
        if first_bp_chance is not None and title_key not in mission_bp_chance:
            mission_bp_chance[title_key] = first_bp_chance
        if items:
            existing = mission_items.setdefault(title_key, [])
            for name in items:
                if name not in existing:
                    existing.append(name)

        for sub_title, sub_desc in sub_contracts:
            sub_variant = replace(
                variant,
                desc_key=sub_desc if sub_desc else variant.desc_key,
                flags=list(variant.flags),
            )
            missions.setdefault(sub_title, []).append(sub_variant)

            if has_bp and sub_title != title_key:
                for pool_label, (label_uuids, label_items) in contract_pools_by_label.items():
                    _merge_blueprint_pool(
                        mission_blueprints, sub_title, sys_key,
                        tuple(sorted(label_uuids)), label_items, pool_label,
                    )
                mission_bp_chance.setdefault(sub_title, bp_chance)

            if items and sub_title != title_key:
                existing = mission_items.setdefault(sub_title, [])
                for name in items:
                    if name not in existing:
                        existing.append(name)

    primary_system = mxml._SYSTEM_NAME["Stanton"]
    for title_key in missions:
        missions[title_key].sort(key=lambda v: (v.system_name != primary_system, v.system_name))

    return missions, mission_blueprints, mission_bp_chance, mission_items


# ── Top-level scanner ──────────────────────────────────────────────────────────

def scan_contract_generators(
    contractgen_dir: Path,
    reputation_lookup: dict[str, int],
    blueprint_pools: dict[str, list[str]],
    entity_names: dict[str, str],
    xml_path_index: dict | None = None,
    records_dir: Path | None = None,
    pool_names: dict[str, str] | None = None,
    standings_lookup: dict[str, str] | None = None,
    standing_track_lookup: dict[str, str] | None = None,
    calculated_reward_titles: set[str] | None = None,
    forge_dir: Path | None = None,
    guild_scope_uuids: set[str] | None = None,
    guild_reward_uuids: set[str] | None = None,
    faction_names: dict[str, str] | None = None,
) -> tuple[dict, dict, dict, dict]:
    """Scan contract generators → (missions_dict, mission_blueprints, bp_chance, items)."""
    if not contractgen_dir.exists():
        return {}, {}, {}, {}

    def _builder():
        return contractgen_facts(
            contractgen_dir, xml_path_index=xml_path_index, records_dir=records_dir,
        )

    facts = (
        X.cached_lookup(forge_dir, "contractgen_facts", _builder)
        if forge_dir is not None
        else _builder()
    )
    return render_contractgen_facts(
        facts,
        reputation_lookup,
        blueprint_pools,
        entity_names,
        pool_names=pool_names,
        standings_lookup=standings_lookup,
        standing_track_lookup=standing_track_lookup,
        calculated_reward_titles=calculated_reward_titles,
        guild_scope_uuids=guild_scope_uuids,
        guild_reward_uuids=guild_reward_uuids,
        faction_names=faction_names,
    )
