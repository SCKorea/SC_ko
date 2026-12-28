"""Top-level orchestrator for mission reward enhancement generation.

``build_mission_rewards(dataforge_dir, base_ini, mdf, section_title, english_ini) -> dict``
is the single public entry point. It phases the work into:

1. **Index**      — XML path index
2. **Lookups**    — scitem, reputation, standings & reputation tracks
3. **Pools**      — Blueprint reward pools
4. **Contracts**  — Scan contract generators
5. **Missions**   — Single-pass scan of pu_missions & legacy mission XMLs
6. **Augment**    — Build title/description suffix patches
7. **Backfill**   — Add XP tags to pu-only missions & orphan cleanup
"""

import logging
import re
from dataclasses import dataclass, field
from pathlib import Path

from lxml import etree as ET

from . import _blueprints as bpools
from . import _contracts as contracts
from . import _entities as ent
from . import _mission_xml as mxml
from . import _spawns as spawns
from . import _xml_utils as X

logger = logging.getLogger(__name__)

# ── Data containers for the builder pattern ─────────────────────────────────────

@dataclass
class _MissionContext:
    """Pre-computed title-level data shared between title + all descriptions."""
    title_key: str
    base_title: str
    has_blueprints: bool
    all_have_bp: bool
    any_variant_has_bp: bool
    bp_partial: bool
    surviving_no_bp_cargo: bool
    unique_xp: list[int]
    desc_keys: list[str]
    seen_tiers: list[tuple]
    personal_cooldown: int = 0
    abandoned_cooldown: int = 0
    all_bp_guaranteed: bool = True
    all_have_ace: bool = False
    any_has_ace: bool = False
    unique_guild_xp: list[int] = field(default_factory=list)


@dataclass
class AggregatedVariantData:
    """Per-description-key variant data, ready to pass to the builder."""
    desc_key: str
    base_desc: str
    flags: list[str]
    spawns: spawns.SpawnBreakdown
    difficulties: list[str]
    tiers: list[tuple]
    bp_variant_names: list[str]
    all_variants_have_bp: bool
    any_variant_has_bp: bool
    variant_bp_chance: float
    desc_variants: list = field(default_factory=list)
    turret_info: str = ""
    personal_cooldown: int | None = None
    abandoned_cooldown: int | None = None
    success_penalties: list[tuple[str, int]] = field(default_factory=list)


@dataclass(frozen=True)
class _ParsedMissionEntry:
    """Pre-extracted fields for one pu_missions / legacy mission XML."""
    key: str
    engagement: str
    flags: tuple[str, ...]
    difficulty: str
    rep_xp: int
    spawns: spawns.SpawnBreakdown
    turret_info: str | None


@dataclass(frozen=True)
class PreparedMissionData:
    """Shared DataForge lookups and parsed mission records reused across mission features."""
    contractgen_missions: dict
    mission_blueprints: dict
    mission_bp_chance: dict
    mission_items: dict
    calc_reward_titles: set[str]
    pu_entries: tuple[_ParsedMissionEntry, ...]
    legacy_entries: tuple[_ParsedMissionEntry, ...]
    spawn_ambiguous_descs: set[str]
    pu_title_to_descs: dict[str, set[str]]
    pu_cargo_delivery_descs: set[str]
    pu_title_xps: dict[str, list[int]]


# ── Short aliases for commonly-accessed config ─────────────────────────────────

_MH_EM = mxml._DEFAULT_MISSION_HEADER_EM_TAG
_HDR_BLUEPRINTS = mxml._DEFAULT_MISSION_HEADERS["blueprints"]
_REP_LABEL = mxml._DEFAULT_REP_XP_LABEL

_TITLE_TAGS = {
    "bp": "[BP]",
    "bp_partial": "[BP?]",
    "ace": "[ACE]",
    "ace_partial": "[ACE?]",
}

_DETAIL_LABELS = {
    "engagement_type": "전투 유형",
    "mission_type": "미션 종류",
    "difficulty": "난이도 (1-7)",
    "ace": "에이스 파일럿",
    "turrets": "터렛",
    "failure_penalty": "실패 패널티",
    "success_penalty": "성공 시 평판 감소",
    "guild_reputation": "길드 평판",
    "bp_chance": "청사진 확률",
    "personal_cooldown": "완수 후 재수행 대기 시간",
    "abandoned_cooldown": "파기 시 재수행 대기 시간",
}

_MISSION_TEXT = {
    "ace_present": "있음",
    "tier_suffix": "단계",
    "on_failure": "실패시",
    "guild": "길드",
    "bp_guaranteed": "확정",
    "bp_some_variants": "일부 버전",
    "bp_limited": "한정",
    "hour": "시간",
    "minute": "분",
    "bp_variant_reward": "버전 임무 보상",
    "bp_partial_note": "일부 버전의 임무만 청사진 보상 존재",
    "default_reward": "보상",
    "set_suffix": "세트",
}


# ────────────────────────────────────────────────────────────────────────────────
# Phase helpers
# ────────────────────────────────────────────────────────────────────────────────

def _build_reputation_lookup(rep_rewards_dir: Path) -> tuple[dict[str, int], set[str]]:
    """Scan all reputation reward XMLs → ({uuid: amount}, guild_reward_uuids)."""
    out: dict[str, int] = {}
    guild_uuids: set[str] = set()
    if not rep_rewards_dir.exists():
        return out, guild_uuids
    for xml_file in rep_rewards_dir.rglob("*.xml"):
        try:
            root = X.parse_xml_file(xml_file)
            uuid = root.get("__ref")
            rep_amount = root.get("reputationAmount")
            if uuid and rep_amount:
                try:
                    out[uuid] = int(float(rep_amount))
                except (ValueError, TypeError, OverflowError):
                    continue
                if (
                    "guildrepreward" in xml_file.parent.name.lower()
                    or "guildrepreward" in xml_file.stem.lower()
                ):
                    guild_uuids.add(uuid)
        except (ET.ParseError, OSError):
            continue
    return out, guild_uuids


def _build_guild_scope_uuids(scopes_dir: Path) -> set[str]:
    """Return UUIDs of guild reputation scope records under reputation/scopes."""
    out: set[str] = set()
    if not scopes_dir.exists():
        return out
    for xml_file in scopes_dir.rglob("*.xml"):
        if xml_file.stem.lower() != "reputationscope_guild":
            continue
        try:
            root = X.parse_xml_file(xml_file)
            uuid = root.get("__ref")
            if uuid:
                out.add(uuid)
        except (ET.ParseError, OSError):
            continue
    return out


def _faction_facts(factions_dir: Path) -> list[tuple[str, str]]:
    """Extract loc-free (uuid, display_name_loc_key) from factions/factionreputation XMLs."""
    facts: list[tuple[str, str]] = []
    if not factions_dir.exists():
        return facts
    for xml_file in sorted(factions_dir.rglob("*.xml")):
        try:
            root = X.parse_xml_file(xml_file)
            uuid = root.get("__ref")
            display_name = root.get("displayName", "")
            if uuid and display_name.startswith("@") and not X.is_sentinel_loc_ref(display_name):
                facts.append((uuid, display_name.lstrip("@")))
        except (ET.ParseError, OSError):
            continue
    return facts


def _render_faction_names(
    facts: list[tuple[str, str]],
    base_ini: dict[str, str],
    english_ini: dict[str, str] | None = None,
) -> dict[str, str]:
    """Resolve {faction_uuid: localized_faction_name} from cached faction facts."""
    out: dict[str, str] = {}
    for uuid, loc_key in facts:
        resolved = X.resolve_loc_key(base_ini, loc_key) or X.resolve_loc_key(english_ini, loc_key)
        if resolved:
            out[uuid] = resolved
    return out


def _standings_facts(standings_dir: Path) -> list[tuple[str, str]]:
    """Extract loc-free (uuid, display_name_loc_key) facts from standings XMLs."""
    facts: list[tuple[str, str]] = []
    if not standings_dir.exists():
        return facts
    for xml_file in sorted(standings_dir.rglob("*.xml")):
        try:
            root = X.parse_xml_file(xml_file)
            uuid = root.get("__ref")
            display_name = root.get("displayName", "")
            if uuid and display_name.startswith("@"):
                facts.append((uuid, display_name.lstrip("@")))
        except (ET.ParseError, OSError):
            continue
    return facts


def _render_standings_lookups(
    facts: list[tuple[str, str]],
    base_ini: dict[str, str],
    english_ini: dict[str, str] | None = None,
) -> tuple[dict[str, str], dict[str, str]]:
    """Resolve (standings_lookup, standing_track_lookup) from cached standing facts."""
    rank_out: dict[str, str] = {}
    track_out: dict[str, str] = {}
    for uuid, loc_key in facts:
        resolved = X.resolve_loc_key(base_ini, loc_key) or X.resolve_loc_key(english_ini, loc_key)
        if resolved:
            rank_out[uuid] = resolved
        m = mxml._REP_TRACK_PREFIX_RE.match(loc_key)
        if m:
            family = m.group(1)
            track_key = f"RepScope_{family}_Name"
            track_name = (
                X.resolve_loc_key(base_ini, track_key)
                or X.resolve_loc_key(english_ini, track_key)
                or family
            )
            track_out[uuid] = track_name
    return rank_out, track_out


def _extract_parsed_mission_entry(
    root: ET.Element,
    key: str,
    reputation_lookup: dict[str, int],
    breakdown: spawns.SpawnBreakdown | None = None,
) -> _ParsedMissionEntry:
    """Extract mission metadata fields once so they can be formatted for any MDF."""
    engagement = mxml.classify_mission_engagement(key)
    flags = tuple(mxml.extract_mission_flags(root))
    difficulty = mxml.extract_difficulty(root)
    rep_xp = mxml.extract_mission_xp(root, reputation_lookup)
    if breakdown is None:
        breakdown = spawns.extract_spawn_counts(root)
    turret_info = spawns.extract_turret_info(root)
    return _ParsedMissionEntry(
        key=key,
        engagement=engagement,
        flags=flags,
        difficulty=difficulty,
        rep_xp=rep_xp,
        spawns=breakdown,
        turret_info=turret_info,
    )


def _scan_pu_missions_raw(
    pu_missions_dir: Path,
    records: Path,
    xml_path_index: dict,
    reputation_lookup: dict[str, int],
) -> tuple[
    list[tuple],
    set[str],
    dict[str, set[str]],
    set[str],
    dict[str, list[int]],
]:
    """Single loc-free pass over pu_missions XMLs (cached per DataForge build)."""
    pu_files: list[Path] = (
        X.index_rglob(xml_path_index, pu_missions_dir, records)
        if pu_missions_dir.exists()
        else []
    )
    desc_host_sigs: dict[str, set] = {}
    raw_entries: list[tuple] = []
    pu_title_to_descs: dict[str, set[str]] = {}
    pu_cargo_delivery_descs: set[str] = set()
    pu_title_xps: dict[str, list[int]] = {}

    for xml_file, raw in X.iter_xml_bytes(pu_files):
        if raw is None:
            continue
        try:
            root = ET.fromstring(raw)
        except ET.ParseError:
            continue

        key = mxml.mission_loc_key(root)
        if key:
            try:
                breakdown = spawns.extract_spawn_counts(root)
                hostiles = breakdown.get(spawns.SPAWN_HOSTILE, {})
                desc_host_sigs.setdefault(key, set()).add(tuple(sorted(hostiles.items())))
            except Exception:
                breakdown = None

            try:
                entry = _extract_parsed_mission_entry(
                    root, key, reputation_lookup, breakdown=breakdown,
                )
                raw_entries.append((
                    entry.key,
                    entry.engagement,
                    entry.flags,
                    entry.difficulty,
                    entry.rep_xp,
                    entry.spawns,
                    entry.turret_info,
                ))
            except Exception:
                pass

        title_attr = root.get("title", "")
        desc_attr = root.get("description", "")
        if not title_attr.startswith("@") or not desc_attr.startswith("@"):
            continue
        if X.is_sentinel_loc_ref(title_attr) or X.is_sentinel_loc_ref(desc_attr):
            continue
        title_key = title_attr.lstrip("@")
        desc_key = desc_attr.lstrip("@")
        pu_title_to_descs.setdefault(title_key, set()).add(desc_key)
        parts = xml_file.parts
        idx = parts.index("pu_missions") if "pu_missions" in parts else -1
        if idx >= 0 and idx + 1 < len(parts) and parts[idx + 1] in ("cargo", "delivery"):
            pu_cargo_delivery_descs.add(desc_key)
        try:
            xp = mxml.extract_mission_xp(root, reputation_lookup)
        except Exception:
            xp = 0
        if xp > 0:
            pu_title_xps.setdefault(title_key, []).append(xp)

    spawn_ambiguous_descs = {k for k, sigs in desc_host_sigs.items() if len(sigs) > 1}
    if spawn_ambiguous_descs:
        logger.info(
            "Suppressing hostiles on %d shared-but-inconsistent pu_missions description(s)",
            len(spawn_ambiguous_descs),
        )

    return (
        raw_entries,
        spawn_ambiguous_descs,
        pu_title_to_descs,
        pu_cargo_delivery_descs,
        pu_title_xps,
    )


def _filter_mission_entries(
    raw_entries: list[tuple],
    base_ini: dict[str, str],
) -> tuple[_ParsedMissionEntry, ...]:
    entries: list[_ParsedMissionEntry] = []
    for row in raw_entries:
        resolved_key = X.resolve_base_key(base_ini, row[0])
        if resolved_key is None:
            continue
        entries.append(_ParsedMissionEntry(resolved_key, *row[1:]))
    return tuple(entries)


def _scan_legacy_missions_raw(
    records: Path,
    xml_path_index: dict,
    reputation_lookup: dict[str, int],
) -> list[tuple]:
    """Single loc-free pass over legacy mission entity XML directories."""
    raw_entries: list[tuple] = []
    for mission_dir in (
        records / "entities" / "missions",
        records / "entities" / "contracts",
        records / "entities" / "jobterminal",
    ):
        if not mission_dir.exists():
            continue
        xml_files = X.index_rglob(xml_path_index, mission_dir, records)
        for _xml_file, raw in X.iter_xml_bytes(xml_files):
            if raw is None:
                continue
            try:
                root = ET.fromstring(raw)
            except ET.ParseError:
                continue
            key = X.loc_key(root)
            if not key:
                continue
            try:
                loc_key = mxml.mission_loc_key(root) or key
                entry = _extract_parsed_mission_entry(root, loc_key, reputation_lookup)
                raw_entries.append((
                    key,
                    entry.engagement,
                    entry.flags,
                    entry.difficulty,
                    entry.rep_xp,
                    entry.spawns,
                    entry.turret_info,
                ))
            except Exception:
                continue
    return raw_entries


# ────────────────────────────────────────────────────────────────────────────────
# Phase 6 helpers — context builder + per-description aggregator
# ────────────────────────────────────────────────────────────────────────────────

def _build_mission_context(
    title_key: str,
    variants: list,
    base_ini: dict,
    mission_blueprints: dict,
    pu_cargo_delivery_descs: set[str],
    pu_title_to_descs: dict[str, set[str]],
    pu_title_xps: dict[str, list[int]] | None = None,
) -> _MissionContext:
    """Compute all shared title-level data for one mission."""
    base_title = base_ini.get(title_key) or base_ini.get(title_key + ",P")
    if not base_title:
        base_title = X.humanize_key(title_key)

    seen_tiers: list[tuple[int, int, str, str, str, str, int]] = []
    for v in variants:
        tier = (
            v.success_xp, v.failure_xp, v.rank_name,
            v.system_name, v.difficulty, getattr(v, "rep_track", ""),
            getattr(v, "guild_xp", 0),
        )
        if tier not in seen_tiers:
            seen_tiers.append(tier)

    unique_xp = sorted(set(sxp for sxp, _, _, _, _, _, _ in seen_tiers))
    unique_guild_xp = sorted(set(gxp for _, _, _, _, _, _, gxp in seen_tiers if gxp > 0))
    if pu_title_xps and title_key in pu_title_xps:
        for xp in pu_title_xps[title_key]:
            if xp not in unique_xp:
                unique_xp.append(xp)
        unique_xp.sort()

    has_blueprints = title_key in mission_blueprints
    bp_variants = [v.has_bp for v in variants]
    all_have_bp = has_blueprints and bool(bp_variants) and all(bp_variants)
    all_bp_guaranteed = all_have_bp and all(
        v.bp_chance >= 1.0 for v in variants if v.has_bp
    )

    cg_desc_keys = {v.desc_key for v in variants if v.desc_key}
    surviving_no_bp_cargo = bool(
        (pu_cargo_delivery_descs & pu_title_to_descs.get(title_key, set()))
        - cg_desc_keys
    )

    any_variant_has_bp = any(bp_variants)
    bp_partial = has_blueprints and any_variant_has_bp and not all_have_bp

    ace_label = spawns._SPAWN_LABELS["ace_pilot"]
    ace_flags = [
        bool((v.spawn_counts or {}).get(spawns.SPAWN_HOSTILE, {}).get(ace_label, 0))
        for v in variants
    ]
    all_have_ace = bool(ace_flags) and all(ace_flags)
    any_has_ace = any(ace_flags)

    unique_desc_keys: list[str] = []
    for v in variants:
        dk = v.desc_key
        # #151: skip desc_key colliding with title_key so body never clobbers title
        if dk and dk != title_key and dk not in unique_desc_keys:
            unique_desc_keys.append(dk)

    personal_cd = 0
    abandoned_cd = 0
    for v in variants:
        if v.personal_cooldown and not personal_cd:
            personal_cd = v.personal_cooldown
        if v.abandoned_cooldown and not abandoned_cd:
            abandoned_cd = v.abandoned_cooldown
        if personal_cd and abandoned_cd:
            break

    return _MissionContext(
        title_key=title_key,
        base_title=base_title,
        has_blueprints=has_blueprints,
        all_have_bp=all_have_bp,
        any_variant_has_bp=any_variant_has_bp,
        bp_partial=bp_partial,
        surviving_no_bp_cargo=surviving_no_bp_cargo,
        unique_xp=unique_xp,
        desc_keys=unique_desc_keys,
        seen_tiers=seen_tiers,
        personal_cooldown=personal_cd,
        abandoned_cooldown=abandoned_cd,
        all_bp_guaranteed=all_bp_guaranteed,
        all_have_ace=all_have_ace,
        any_has_ace=any_has_ace,
        unique_guild_xp=unique_guild_xp,
    )


def _aggregate_variant_data(
    desc_variants: list,
    desc_key: str,
    base_ini: dict,
) -> AggregatedVariantData:
    """Walk desc_variants and collect flags, spawns, difficulties, tiers, BP info."""
    base_desc = base_ini.get(desc_key) or base_ini.get(desc_key + ",P")
    if base_desc is None:
        contract_debug = next(
            (v.bp_variant_name for v in desc_variants if v.bp_variant_name), ""
        )
        if contract_debug:
            base_desc = X.humanize_key(contract_debug)
        else:
            base_desc = X.humanize_key(desc_key)

    all_flags: list[str] = []
    agg_spawns = spawns.empty_spawn_breakdown()
    all_difficulties: list[str] = []
    bp_variant_names: list[str] = []
    all_variants_have_bp = bool(desc_variants)
    any_variant_has_bp = False
    variant_bp_chance = 0.0
    desc_seen_tiers: list[tuple[int, int, str, str, str, str, int]] = []
    success_penalties: list[tuple[str, int]] = []
    turret_info = ""
    personal_cd: int | None = None
    abandoned_cd: int | None = None

    for v in desc_variants:
        for f in v.flags:
            if f not in all_flags:
                all_flags.append(f)
        spawns.merge_spawn_breakdowns_max(agg_spawns, v.spawn_counts)
        if v.difficulty and v.difficulty not in all_difficulties:
            all_difficulties.append(v.difficulty)
        if not turret_info and getattr(v, "turret_info", ""):
            turret_info = v.turret_info
        if personal_cd is None or (personal_cd == 0 and getattr(v, "personal_cooldown", 0)):
            personal_cd = getattr(v, "personal_cooldown", 0)
        if abandoned_cd is None or (abandoned_cd == 0 and getattr(v, "abandoned_cooldown", 0)):
            abandoned_cd = getattr(v, "abandoned_cooldown", 0)
        if v.has_bp:
            any_variant_has_bp = True
            variant_bp_chance = max(variant_bp_chance, v.bp_chance)
            short_name = contracts.variant_label_short(v.bp_variant_name)
            if short_name and short_name not in bp_variant_names:
                bp_variant_names.append(short_name)
        else:
            all_variants_have_bp = False
        tier = (
            v.success_xp, v.failure_xp, v.rank_name,
            v.system_name, v.difficulty, getattr(v, "rep_track", ""),
            getattr(v, "guild_xp", 0),
        )
        if tier not in desc_seen_tiers:
            desc_seen_tiers.append(tier)
        for pen in getattr(v, "success_penalties", ()):
            if pen not in success_penalties:
                success_penalties.append(pen)

    return AggregatedVariantData(
        desc_key=desc_key,
        base_desc=base_desc,
        flags=all_flags,
        spawns=agg_spawns,
        difficulties=all_difficulties,
        tiers=desc_seen_tiers,
        bp_variant_names=bp_variant_names,
        all_variants_have_bp=all_variants_have_bp,
        any_variant_has_bp=any_variant_has_bp,
        variant_bp_chance=variant_bp_chance,
        desc_variants=desc_variants,
        turret_info=turret_info,
        personal_cooldown=personal_cd,
        abandoned_cooldown=abandoned_cd,
        success_penalties=success_penalties,
    )


def _unpack_tier(tier: tuple) -> tuple[int, int, str, str, str, str, int]:
    """Accept legacy 5-tuple, 6-tuple (with rep_track), and 7-tuple (with guild_xp)."""
    if len(tier) >= 7:
        return tier[0], tier[1], tier[2], tier[3], tier[4], tier[5], tier[6]
    if len(tier) >= 6:
        return tier[0], tier[1], tier[2], tier[3], tier[4], tier[5], 0
    sxp, fxp, rn, sys_name, diff = tier[:5]
    return sxp, fxp, rn, sys_name, diff, "", 0


# ────────────────────────────────────────────────────────────────────────────────
# MissionTextBuilder — builds each text section independently
# ────────────────────────────────────────────────────────────────────────────────

class MissionTextBuilder:
    """Builds individual text sections for mission reward enhancements.

    Each method takes pre-parsed data (_MissionContext or AggregatedVariantData)
    and returns a text string (or ""). Methods are pure — they don't mutate state.
    """

    def __init__(self, mdf: set[str], headers: dict[str, str], rep_label: str,
                 em_tag: str = "EM3",
                 mission_blueprints: dict | None = None,
                 mission_items: dict | None = None,
                 section_title: str | None = None):
        self.mdf = mdf
        self.headers = headers
        self.rep_label = rep_label
        self.em_tag = em_tag
        self.mission_blueprints = mission_blueprints or {}
        self.mission_items = mission_items or {}
        self.section_title = section_title

    def show(self, field: str) -> bool:
        return field in self.mdf

    # ── Shared formatting helpers ─────────────────────────────────────────

    def _rep_reward_line(
        self, field_name: str, amount_str: str, track: str = "",
    ) -> str:
        suffix = f" ({track})" if track and track != field_name else ""
        if field_name and field_name != self.rep_label:
            if field_name.startswith("<EM4>"):
                return f"{field_name}: {amount_str} {self.rep_label}{suffix}"
            return f"<EM4>{field_name}:</EM4> {amount_str} {self.rep_label}{suffix}"
        return f"<EM4>{self.rep_label}:</EM4> {amount_str}{suffix}"

    @staticmethod
    def _format_duration(minutes: int) -> str:
        hours, rem = divmod(minutes, 60)
        hour_unit = _MISSION_TEXT["hour"]
        min_unit = _MISSION_TEXT["minute"]
        if hours and rem:
            return f"{hours}{hour_unit} {rem}{min_unit}"
        if hours:
            return f"{hours}{hour_unit}"
        return f"{minutes}{min_unit}"

    def format_xp_tag(
        self,
        unique_xp: list[int],
        unique_guild_xp: list[int] | None = None,
    ) -> str:
        """Format a sorted XP list as ' <EM4>[1,500 평판]</EM4>' or with guild XP."""
        nonzero_xp = [x for x in unique_xp if x > 0]
        nonzero_guild = [x for x in (unique_guild_xp or []) if x > 0]

        xp_part = ""
        if len(nonzero_xp) == 1:
            xp_part = f"{nonzero_xp[0]:,} {self.rep_label}"
        elif len(nonzero_xp) > 1:
            xp_part = f"{min(nonzero_xp):,}-{max(nonzero_xp):,} {self.rep_label}"

        guild_part = ""
        guild_label = _MISSION_TEXT["guild"]
        if len(nonzero_guild) == 1:
            guild_part = f"{guild_label} {nonzero_guild[0]:,}"
        elif len(nonzero_guild) > 1:
            guild_part = f"{guild_label} {min(nonzero_guild):,}-{max(nonzero_guild):,}"

        if xp_part and guild_part:
            return f" <EM4>[{xp_part} / {guild_part}]</EM4>"
        if xp_part:
            return f" <EM4>[{xp_part}]</EM4>"
        if guild_part:
            return f" <EM4>[{guild_part} {self.rep_label}]</EM4>"
        return ""

    # ── Title builders ────────────────────────────────────────────────────

    def build_blueprint_tag(self, ctx: _MissionContext) -> str:
        """Return ' <EM4>[BP]</EM4>' or ' <EM4>[BP?]</EM4>' or ''."""
        if not self.show("blueprint_tag"):
            return ""
        if ctx.all_have_bp and ctx.all_bp_guaranteed and not ctx.surviving_no_bp_cargo:
            return f" <EM4>{_TITLE_TAGS['bp']}</EM4>"
        if ctx.bp_partial or (
            ctx.all_have_bp and (ctx.surviving_no_bp_cargo or not ctx.all_bp_guaranteed)
        ):
            return f" <EM4>{_TITLE_TAGS['bp_partial']}</EM4>"
        return ""

    def build_ace_tag(self, ctx: _MissionContext) -> str:
        """Return ' <EM4>[ACE]</EM4>' or ' <EM4>[ACE?]</EM4>' or ''."""
        if not self.show("ace"):
            return ""
        if ctx.all_have_ace:
            return f" <EM4>{_TITLE_TAGS['ace']}</EM4>"
        if ctx.any_has_ace:
            return f" <EM4>{_TITLE_TAGS['ace_partial']}</EM4>"
        return ""

    def build_reputation_tag(self, ctx: _MissionContext) -> str:
        """Return ' <EM4>[1,500 평판]</EM4>' or range / guild XP form or ''."""
        if not self.show("reputation"):
            return ""
        return self.format_xp_tag(ctx.unique_xp, ctx.unique_guild_xp)

    def build_title(self, ctx: _MissionContext) -> str:
        """Return the title appendix (tags only, no base text)."""
        return (
            self.build_blueprint_tag(ctx)
            + self.build_ace_tag(ctx)
            + self.build_reputation_tag(ctx)
        )

    # ── Core detail line builder (shared by Phase 5 & Phase 6) ────────────

    def _build_core_detail_lines(
        self,
        *,
        engagement: str,
        flags,
        difficulty: str,
        breakdown: spawns.SpawnBreakdown,
        turret_info: str,
    ) -> list[str]:
        lines: list[str] = []
        if self.show("engagement_type"):
            lines.append(f"<EM4>{_DETAIL_LABELS['engagement_type']}:</EM4> {engagement}")
        if self.show("mission_type"):
            flag_str = ", ".join(flags) if flags else mxml._MISSION_FLAGS["normal"]
            lines.append(f"<EM4>{_DETAIL_LABELS['mission_type']}:</EM4> {flag_str}")
        if self.show("difficulty") and difficulty:
            lines.append(f"<EM4>{_DETAIL_LABELS['difficulty']}:</EM4> {difficulty}")
        if self.show("spawns"):
            lines.extend(spawns.format_spawn_lines(breakdown))
        if self.show("ace") and breakdown.get(spawns.SPAWN_HOSTILE, {}).get(
            spawns._SPAWN_LABELS["ace_pilot"], 0
        ):
            lines.append(
                f"<EM4>{_DETAIL_LABELS['ace']}:</EM4> {_MISSION_TEXT['ace_present']}"
            )
        if self.show("turrets") and turret_info:
            lines.append(f"<EM4>{_DETAIL_LABELS['turrets']}:</EM4> {turret_info}")
        return lines

    def build_parsed_entry(
        self, entry: _ParsedMissionEntry, ambiguous: bool = False,
    ) -> str:
        """Format a pre-parsed pu_missions / legacy mission entry with its heading."""
        breakdown = (
            {**entry.spawns, spawns.SPAWN_HOSTILE: {}}
            if ambiguous
            else entry.spawns
        )
        lines = self._build_core_detail_lines(
            engagement=entry.engagement,
            flags=entry.flags,
            difficulty=entry.difficulty,
            breakdown=breakdown,
            turret_info=entry.turret_info or "",
        )
        if self.show("reputation") and entry.rep_xp > 0:
            lines.append(self._rep_reward_line(self.rep_label, f"+{entry.rep_xp:,}"))
        if not lines:
            return ""
        heading = self.section_title or self.headers["details"]
        return f"\\n\\n<{self.em_tag}>{heading}</{self.em_tag}>\\n" + "\\n".join(lines)

    # ── Contractgen-specific detail line builders ─────────────────────────

    def _format_success_penalty_lines(
        self, penalties: list[tuple[str, int]],
    ) -> list[str]:
        label = _DETAIL_LABELS["success_penalty"]
        lines: list[str] = []
        for faction_name, neg_xp in penalties:
            suffix = f" ({faction_name})" if faction_name else ""
            lines.append(f"<EM4>{label}:</EM4> {neg_xp:,}{suffix}")
        return lines

    def _build_reputation_lines(self, agg: AggregatedVariantData) -> list[str]:
        """Single-tier or multi-tier rep lines with reputation track, guild XP & opposing penalty."""
        if not self.show("reputation"):
            return []
        unpacked = [_unpack_tier(t) for t in agg.tiers]
        nonzero_tiers = [t for t in unpacked if t[0] > 0 or t[6] > 0]
        penalties = list(getattr(agg, "success_penalties", ()))
        if not nonzero_tiers:
            return self._format_success_penalty_lines(penalties)

        unique_rewards = {
            (sxp, fxp, rt, gxp)
            for sxp, fxp, _rn, _sys, _diff, rt, gxp in nonzero_tiers
        }
        lines: list[str] = []
        if len(unique_rewards) == 1:
            sxp, fxp, _rn, _sys, _diff, rt, gxp = nonzero_tiers[0]
            if sxp > 0:
                lines.append(self._rep_reward_line(self.rep_label, f"+{sxp:,}", track=rt))
            if gxp > 0:
                lines.append(
                    f"<EM4>{_DETAIL_LABELS['guild_reputation']}:</EM4> +{gxp:,}"
                )
            if fxp < 0:
                lines.append(
                    self._rep_reward_line(
                        f"<EM4>{_DETAIL_LABELS['failure_penalty']}</EM4>", f"{fxp:,}",
                    )
                )
            lines.extend(self._format_success_penalty_lines(penalties))
            return lines

        all_rns = {rn for _, _, rn, _, _, _, _ in nonzero_tiers}
        use_grouping = len(all_rns) == 1 and len(nonzero_tiers) > 1
        lines.append(f"<EM4>{self.headers['reputation']}:</EM4>")

        tier_suffix = _MISSION_TEXT["tier_suffix"]
        on_failure = _MISSION_TEXT["on_failure"]
        guild_label = _MISSION_TEXT["guild"]
        seen: set[tuple[str, int, int, str, int]] = set()
        step_idx = 0
        for sxp, fxp, rn, sys_name, diff, rt, gxp in sorted(
            nonzero_tiers, key=lambda t: (t[0], t[6], t[2], t[3])
        ):
            if use_grouping:
                short_sys = mxml._SYSTEM_NAME.get(sys_name, sys_name or "")
                short_diff = mxml.short_difficulty_label(diff) or diff
                dedup_label = " / ".join(p for p in (short_sys, short_diff) if p)
            else:
                dedup_label = rn
            dedup_key = (dedup_label, sxp, fxp, rt, gxp)
            if dedup_key in seen:
                continue
            seen.add(dedup_key)
            step_idx += 1
            label = dedup_label if dedup_label else f"{step_idx}{tier_suffix}"
            if sxp > 0:
                line = self._rep_reward_line(label, f"+{sxp:,}", track=rt)
                extras: list[str] = []
                if gxp > 0:
                    extras.append(f"{guild_label}: +{gxp:,}")
                if fxp < 0:
                    extras.append(f"{on_failure}: {fxp:,}")
                if extras:
                    line += " (" + ", ".join(extras) + ")"
            else:
                line = self._rep_reward_line(label, f"+{gxp:,}", track=guild_label)
                if fxp < 0:
                    line += f" ({on_failure}: {fxp:,})"
            lines.append(line)

        lines.extend(self._format_success_penalty_lines(penalties))
        return lines

    def _make_bp_header(self, ctx: _MissionContext,
                        agg: AggregatedVariantData) -> str:
        """Build the blueprint chance header line."""
        if not ctx.has_blueprints or not agg.any_variant_has_bp or not self.show("blueprints"):
            return ""
        chance_pct = int(agg.variant_bp_chance * 100)
        label = _DETAIL_LABELS["bp_chance"]
        if agg.all_variants_have_bp:
            if chance_pct < 100:
                return f"<EM4>{label}:</EM4> {chance_pct}%"
            return f"<EM4>{label}:</EM4> {_MISSION_TEXT['bp_guaranteed']}"
        variant_note = (
            ", ".join(agg.bp_variant_names)
            if agg.bp_variant_names
            else _MISSION_TEXT["bp_some_variants"]
        )
        return f"<EM4>{label}:</EM4> {chance_pct}% ({variant_note} {_MISSION_TEXT['bp_limited']})"

    def _build_cooldown_lines(self, ctx: _MissionContext,
                              agg: AggregatedVariantData | None = None) -> list[str]:
        """Cooldown lines for completion and abandonment, gated by show('cooldown')."""
        if not self.show("cooldown"):
            return []
        lines: list[str] = []
        is_non_repeatable = bool(
            agg and (
                mxml._MISSION_FLAGS["tutorial"] in agg.flags
                or mxml._MISSION_FLAGS["once_only"] in agg.flags
            )
        )
        personal_cd = (
            agg.personal_cooldown
            if agg is not None and agg.personal_cooldown is not None
            else ctx.personal_cooldown
        )
        abandoned_cd = (
            agg.abandoned_cooldown
            if agg is not None and agg.abandoned_cooldown is not None
            else ctx.abandoned_cooldown
        )
        if personal_cd and not is_non_repeatable:
            lines.append(
                f"<EM4>{_DETAIL_LABELS['personal_cooldown']}:</EM4> "
                f"{self._format_duration(personal_cd)}"
            )
        if abandoned_cd:
            lines.append(
                f"<EM4>{_DETAIL_LABELS['abandoned_cooldown']}:</EM4> "
                f"{self._format_duration(abandoned_cd)}"
            )
        return lines

    def build_details_section(self, ctx: _MissionContext,
                              agg: AggregatedVariantData,
                              bp_header: str = "") -> str:
        """Assemble the details lines for enabled fields."""
        engagement = (
            mxml.classify_mission_engagement(agg.desc_key or ctx.title_key)
            if self.show("engagement_type")
            else ""
        )
        lines = self._build_core_detail_lines(
            engagement=engagement,
            flags=agg.flags,
            difficulty=agg.difficulties[0] if agg.difficulties else "",
            breakdown=agg.spawns,
            turret_info=agg.turret_info,
        )
        lines.extend(self._build_reputation_lines(agg))
        lines.extend(self._build_cooldown_lines(ctx, agg))

        if bp_header:
            lines.append(bp_header)

        if not lines:
            return ""

        return "\\n".join(lines)

    def build_blueprint_section(self, ctx: _MissionContext,
                                agg: AggregatedVariantData) -> str:
        """Assemble the '청사진 보상' block with deterministic ordering & header disambiguation."""
        if not ctx.has_blueprints or not agg.any_variant_has_bp or not self.show("blueprints"):
            return ""

        pools_by_system = self.mission_blueprints.get(ctx.title_key, {})
        desc_systems = {v.system_name for v in agg.desc_variants if v.has_bp}
        desc_pools = {
            s: by_pool
            for s, by_pool in pools_by_system.items()
            if s in desc_systems
        }
        if not desc_pools:
            desc_pools = pools_by_system

        unique_fps: dict[tuple[str, ...], list[tuple[str, str]]] = {}
        for sys_name, by_pool in desc_pools.items():
            for key_or_label, value in by_pool.items():
                # Support both new {pool_key: (pool_label, items)} and legacy {label: items}
                if isinstance(value, tuple) and len(value) == 2:
                    pool_label, items = value
                else:
                    pool_label, items = key_or_label, value
                fp = tuple(items)
                if not fp:
                    continue
                unique_fps.setdefault(fp, []).append((sys_name, pool_label))

        if not unique_fps:
            return ""

        bp_body_parts = _build_blueprint_body_parts(unique_fps)
        bp_body_separator = "\\n\\n" if len(bp_body_parts) > 1 else "\\n"
        return (
            f"<{self.em_tag}>{self.headers['blueprints']}</{self.em_tag}>\\n"
            + bp_body_separator.join(bp_body_parts)
        )

    def build_items_section(self, ctx: _MissionContext) -> str:
        """Assemble the '아이템 보상' block."""
        if not self.show("items") or not self.mission_items.get(ctx.title_key):
            return ""
        item_list = "\\n".join(
            f"- {name}" for name in self.mission_items[ctx.title_key]
        )
        return f"<{self.em_tag}>{self.headers['items']}</{self.em_tag}>\\n{item_list}"

    def _build_bp_footnote(self, ctx: _MissionContext,
                           agg: AggregatedVariantData) -> str:
        """Build the BP-variant footnote line."""
        if not (
            agg.any_variant_has_bp
            and ctx.has_blueprints
            and not agg.all_variants_have_bp
            and self.show("blueprints")
        ):
            return ""
        if agg.bp_variant_names:
            quoted = ", ".join(agg.bp_variant_names)
            return f"<EM4>? = {quoted} {_MISSION_TEXT['bp_variant_reward']}</EM4>"
        return f"<EM4>{_MISSION_TEXT['bp_partial_note']}</EM4>"

    # ── Description orchestrator ──────────────────────────────────────────

    def build_description(self, ctx: _MissionContext,
                          agg: AggregatedVariantData) -> str:
        """Return the description appendix (sections only, no base text)."""
        sections: list[str] = []

        bp_header = self._make_bp_header(ctx, agg)
        details_section = self.build_details_section(ctx, agg, bp_header)
        if details_section:
            sections.append(details_section)

        items_section = self.build_items_section(ctx)
        if items_section:
            sections.append(items_section)

        bp_section = self.build_blueprint_section(ctx, agg)
        if bp_section:
            sections.append(bp_section)

        footnote = self._build_bp_footnote(ctx, agg)
        if footnote:
            sections.append(footnote)

        if not sections:
            return ""

        title = self.section_title or self.headers["details"]
        header = f"<{self.em_tag}>{title}</{self.em_tag}>"
        if not sections[0].startswith(header):
            sections.insert(0, header)
        return "\\n\\n" + "\\n\\n".join(sections)


def _build_blueprint_body_parts(
    unique_fps: dict[tuple[str, ...], list[tuple[str, str]]],
) -> list[str]:
    """Render blueprint pool fingerprints with deterministic order & colliding-header disambiguation."""
    def _bullets(names) -> str:
        return "\\n".join(f"- {name}" for name in names)

    if len(unique_fps) == 1:
        items = list(next(iter(unique_fps)))
        only_keys = next(iter(unique_fps.values()))
        only_labels = sorted({label for _, label in only_keys if label})
        if only_labels:
            only_systems = sorted({sys_name for sys_name, _ in only_keys})
            header = f"{', '.join(only_systems)}, {', '.join(only_labels)}"
            return [f"<EM4>[{header}]</EM4>\\n" + _bullets(items)]
        return [_bullets(items)]

    header_entries = []
    for fp, keys in unique_fps.items():
        systems = sorted({sys_name for sys_name, _ in keys})
        labels = sorted({label for _, label in keys if label})
        sys_str = ", ".join(systems)
        header = f"{sys_str}, {', '.join(labels)}" if labels else sys_str
        header_entries.append((header, fp, keys))

    # Deterministic order regardless of XML scan order (smart-citizen 913ec9dc).
    header_entries.sort(key=lambda entry: (sorted(entry[2]), entry[0], entry[1]))
    header_pairs = [(header, fp) for header, fp, _keys in header_entries]

    header_counts: dict[str, int] = {}
    for header, _fp in header_pairs:
        header_counts[header] = header_counts.get(header, 0) + 1

    # Pass 1: disambiguate colliding headers by first item name (smart-citizen #360).
    named_entries = []
    for header, fp in header_pairs:
        if header_counts[header] > 1:
            representative = fp[0] if fp else _MISSION_TEXT["default_reward"]
            header = f"{header}, {representative} {_MISSION_TEXT['set_suffix']}"
        named_entries.append((header, fp))

    # Pass 2: numeric suffix if two colliding sets share the same first item.
    named_counts: dict[str, int] = {}
    for header, _fp in named_entries:
        named_counts[header] = named_counts.get(header, 0) + 1
    seen_counts: dict[str, int] = {}
    body_parts: list[str] = []
    for header, fp in named_entries:
        if named_counts[header] > 1:
            seen_counts[header] = seen_counts.get(header, 0) + 1
            header = f"{header} ({seen_counts[header]})"
        body_parts.append(f"<EM4>[{header}]</EM4>\\n" + _bullets(fp))
    return body_parts


# ────────────────────────────────────────────────────────────────────────────────
# Main entry point
# ────────────────────────────────────────────────────────────────────────────────

_PHASE5_FIELDS = frozenset({
    "engagement_type", "mission_type", "difficulty", "reputation", "spawns", "ace", "turrets",
})


def prepare_mission_data(
    dataforge_dir: Path,
    base_ini: dict[str, str],
    english_ini: dict[str, str] | None = None,
) -> PreparedMissionData:
    """Load DataForge lookups and scan contractgen + mission XMLs once for reuse."""
    records = dataforge_dir / "libs" / "foundry" / "records"
    if not records.exists():
        raise FileNotFoundError(
            f"DataForge records not found at {records}. "
            f"Run get_datacore() first."
        )

    tag_loc = english_ini or base_ini

    # ── Phase 1: XML path index ────────────────────────────────────────────
    print("Building XML path index...")
    xml_path_index = X.cached_lookup(
        dataforge_dir, "xml_path_index",
        lambda: X.build_xml_path_index(records),
    )
    print(f"  {sum(len(v) for v in xml_path_index.values()):,} files across "
          f"{len(xml_path_index):,} dirs")

    # ── Phase 2: Lookups ───────────────────────────────────────────────────
    print("Building scitem lookups...")
    _mag_lookup, entity_names, entity_names_by_filename, entity_name_tags = \
        ent.build_scitem_lookups(
            records / "entities" / "scitem", base_ini,
            xml_path_index=xml_path_index, records_dir=records,
            tag_config=None, english_loc=tag_loc, forge_dir=dataforge_dir,
        )
    name_fallback_tags = ent.bare_type_name_tag_lookup(tag_loc, base_ini)
    print(f"  Entity names: {len(entity_names)}, "
          f"filename fallback: {len(entity_names_by_filename)}, "
          f"name-tags: {len(entity_name_tags)}")

    print("Building reputation lookup...")
    rep_rewards_dir = records / "reputation" / "rewards"
    reputation_lookup, guild_reward_uuids = X.cached_lookup(
        dataforge_dir, "reputation",
        lambda: _build_reputation_lookup(rep_rewards_dir),
    )
    rep_scopes_dir = records / "reputation" / "scopes"
    guild_scope_uuids = X.cached_lookup(
        dataforge_dir, "reputation_scopes",
        lambda: _build_guild_scope_uuids(rep_scopes_dir),
    )
    print(f"  {len(reputation_lookup)} reputation reward definitions "
          f"({len(guild_reward_uuids)} guild rewards, {len(guild_scope_uuids)} guild scopes)")

    print("Building standings lookup...")
    standings_dir = records / "reputation" / "standings"
    standings_facts = X.cached_lookup(
        dataforge_dir, "standings",
        lambda: _standings_facts(standings_dir),
    )
    standings_lookup, standing_track_lookup = _render_standings_lookups(
        standings_facts, base_ini, english_ini=tag_loc,
    )
    print(f"  {len(standings_lookup)} reputation standing definitions, "
          f"{len(standing_track_lookup)} track definitions")

    factions_dir = records / "factions" / "factionreputation"
    faction_facts = X.cached_lookup(
        dataforge_dir, "factions",
        lambda: _faction_facts(factions_dir),
    )
    faction_names = _render_faction_names(
        faction_facts, base_ini, english_ini=tag_loc,
    )
    print(f"  {len(faction_names)} faction reputation display names")

    # ── Phase 3: Blueprint pools ───────────────────────────────────────────
    pool_dir = records / "crafting" / "blueprintrewards"
    bp_dir = records / "crafting" / "blueprints" / "crafting"
    blueprint_pools, pool_names = bpools.build_blueprint_pool_lookup(
        pool_dir, bp_dir, entity_names,
        entity_names_by_filename=entity_names_by_filename,
        entity_name_tags=entity_name_tags,
        name_tag_placement="append",
        loc=base_ini,
        name_fallback_tags=name_fallback_tags,
        forge_dir=dataforge_dir,
    )
    logger.info(
        "Blueprint pools built: %d pools, %d pool names",
        len(blueprint_pools), len(pool_names),
    )

    # ── Phase 4: Contract generators ───────────────────────────────────────
    contractgen_dir = records / "contracts" / "contractgenerator"
    calc_reward_titles: set[str] = set()
    contractgen_missions, mission_blueprints, mission_bp_chance, mission_items = \
        contracts.scan_contract_generators(
            contractgen_dir, reputation_lookup, blueprint_pools, entity_names,
            xml_path_index=xml_path_index, records_dir=records,
            pool_names=pool_names, standings_lookup=standings_lookup,
            standing_track_lookup=standing_track_lookup,
            calculated_reward_titles=calc_reward_titles,
            forge_dir=dataforge_dir,
            guild_scope_uuids=guild_scope_uuids,
            guild_reward_uuids=guild_reward_uuids,
            faction_names=faction_names,
        )
    logger.info("Processed %d contract generator mission titles", len(contractgen_missions))

    # ── Phase 5 scan: pu_missions & legacy mission directories ─────────────
    pu_missions_dir = records / "missionbroker" / "pu_missions"
    (
        raw_pu_entries,
        spawn_ambiguous_descs,
        pu_title_to_descs,
        pu_cargo_delivery_descs,
        pu_title_xps,
    ) = X.cached_lookup(
        dataforge_dir, "pu_missions_facts",
        lambda: _scan_pu_missions_raw(
            pu_missions_dir, records, xml_path_index, reputation_lookup,
        ),
    )
    pu_entries = _filter_mission_entries(raw_pu_entries, base_ini)
    raw_legacy_entries = X.cached_lookup(
        dataforge_dir, "legacy_missions_facts",
        lambda: _scan_legacy_missions_raw(records, xml_path_index, reputation_lookup),
    )
    legacy_entries = _filter_mission_entries(raw_legacy_entries, base_ini)

    return PreparedMissionData(
        contractgen_missions=contractgen_missions,
        mission_blueprints=mission_blueprints,
        mission_bp_chance=mission_bp_chance,
        mission_items=mission_items,
        calc_reward_titles=calc_reward_titles,
        pu_entries=pu_entries,
        legacy_entries=legacy_entries,
        spawn_ambiguous_descs=spawn_ambiguous_descs,
        pu_title_to_descs=pu_title_to_descs,
        pu_cargo_delivery_descs=pu_cargo_delivery_descs,
        pu_title_xps=pu_title_xps,
    )


def build_mission_rewards(dataforge_dir: Path, base_ini: dict,
                          mdf: list[str] | None = None,
                          section_title: str | None = None,
                          english_ini: dict[str, str] | None = None,
                          prepared: PreparedMissionData | None = None) -> dict:
    """Return {loc_key: suffix} patches for mission titles and descriptions.

    Reads DataForge entity XMLs from *dataforge_dir*/libs/foundry/records/.
    *base_ini* is the merged translation/fallback lookup (key → text).
    *english_ini* is the optional English source lookup used for English-only
    component tags (Size/Grade/Class/Item Type) and fallback resolution.
    Pass *prepared* from :func:`prepare_mission_data` to reuse parsed XML data
    across multiple independent mission features in one run.
    """
    if mdf is None:
        mdf = ["blueprint_tag", "reputation", "blueprints"]
    mdf_set = set(mdf)

    if prepared is None:
        prepared = prepare_mission_data(dataforge_dir, base_ini, english_ini=english_ini)

    contractgen_missions = prepared.contractgen_missions
    mission_blueprints = prepared.mission_blueprints
    mission_items = prepared.mission_items
    calc_reward_titles = prepared.calc_reward_titles
    spawn_ambiguous_descs = prepared.spawn_ambiguous_descs
    pu_title_to_descs = prepared.pu_title_to_descs
    pu_cargo_delivery_descs = prepared.pu_cargo_delivery_descs
    pu_title_xps = prepared.pu_title_xps

    # ── Phase 5: Render pre-parsed pu_missions & legacy mission entries ────
    print("Generating mission reward enhancements...")
    out: dict[str, str] = {}

    builder = MissionTextBuilder(
        mdf=mdf_set,
        headers=mxml._DEFAULT_MISSION_HEADERS,
        rep_label=_REP_LABEL,
        em_tag=_MH_EM,
        mission_blueprints=mission_blueprints,
        mission_items=mission_items,
        section_title=section_title,
    )

    def _is_ambiguous(key: str) -> bool:
        return (
            key in spawn_ambiguous_descs
            or (key.endswith(",P") and key[:-2] in spawn_ambiguous_descs)
        )

    if mdf_set & _PHASE5_FIELDS:
        for entry in prepared.pu_entries:
            suffix = builder.build_parsed_entry(
                entry, ambiguous=_is_ambiguous(entry.key),
            )
            if suffix:
                out[entry.key] = suffix
        for entry in prepared.legacy_entries:
            suffix = builder.build_parsed_entry(
                entry, ambiguous=_is_ambiguous(entry.key),
            )
            if suffix:
                out[entry.key] = suffix

    logger.info("Finished missions scan (%d entries)", len(out))

    # ── Phase 6: Augment titles + descriptions from contractgen data ───────

    mission_titles_augmented = 0
    contractgen_zero_xp_titles: list[str] = []

    for title_key, variants in contractgen_missions.items():
        resolved_title_key = X.resolve_base_key(base_ini, title_key)
        if title_key.endswith(",P") and resolved_title_key is None:
            continue

        ctx = _build_mission_context(
            title_key, variants, base_ini, mission_blueprints,
            pu_cargo_delivery_descs, pu_title_to_descs, pu_title_xps,
        )

        if (
            builder.show("reputation")
            and not any(x > 0 for x in ctx.unique_xp)
            and not any(x > 0 for x in ctx.unique_guild_xp)
        ):
            contractgen_zero_xp_titles.append(title_key)

        title_appendix = builder.build_title(ctx)
        if title_appendix and resolved_title_key is not None:
            out[resolved_title_key] = title_appendix
            mission_titles_augmented += 1

        for desc_key in ctx.desc_keys:
            resolved_desc_key = X.resolve_base_key(base_ini, desc_key)
            if resolved_desc_key is None:
                continue
            desc_variants = [v for v in variants if v.desc_key == desc_key]
            agg = _aggregate_variant_data(desc_variants, desc_key, base_ini)
            desc_appendix = builder.build_description(ctx, agg)
            if desc_appendix:
                new_has_bp = f"<{_MH_EM}>{_HDR_BLUEPRINTS}</{_MH_EM}>" in desc_appendix
                existing = out.get(resolved_desc_key)
                existing_has_bp = (
                    f"<{_MH_EM}>{_HDR_BLUEPRINTS}</{_MH_EM}>" in existing
                    if existing else False
                )
                if existing is None:
                    out[resolved_desc_key] = desc_appendix
                elif new_has_bp and not existing_has_bp:
                    out[resolved_desc_key] = desc_appendix
                elif not builder.show("blueprints"):
                    out[resolved_desc_key] = desc_appendix
                elif builder.show("blueprints") and ctx.has_blueprints and not existing_has_bp:
                    note = f"<EM4>{_MISSION_TEXT['bp_partial_note']}</EM4>"
                    if note not in desc_appendix:
                        merged = desc_appendix + "\\n\\n" + note
                    else:
                        merged = desc_appendix
                    out[resolved_desc_key] = merged

    # ── Phase 7: Orphan cleanup + Backfill XP for pu-only missions ─────────
    orphans_dropped = 0
    for _title_key, _variants in contractgen_missions.items():
        if not builder.show("blueprints") or _title_key not in mission_blueprints:
            continue
        _cg_descs = {v.desc_key for v in _variants if v.desc_key}
        for _orphan in pu_title_to_descs.get(_title_key, set()) - _cg_descs:
            if _orphan in pu_cargo_delivery_descs:
                continue
            resolved_orphan = X.resolve_base_key(base_ini, _orphan) or _orphan
            if out.pop(resolved_orphan, None) is not None:
                orphans_dropped += 1
    if orphans_dropped:
        logger.info(
            "Dropped %d pu-only orphan desc entries from BP-tagged titles",
            orphans_dropped,
        )

    if builder.show("reputation"):
        xp_tag_re = re.compile(
            r"<EM4>\[\d[\d,]*(?:[–\-]\d[\d,]*)?\s*\w+(?:\s*\([^)]*\))?(?:\s*/\s*[^]]+)?\]</EM4>"
        )
        for title_key, xps in pu_title_xps.items():
            resolved_title_key = X.resolve_base_key(base_ini, title_key)
            if resolved_title_key is None:
                continue
            current = out.get(resolved_title_key, "")
            if xp_tag_re.search(current):
                continue
            unique_xp = sorted(set(xps))
            tag = builder.format_xp_tag(unique_xp)
            if tag:
                out[resolved_title_key] = current + tag
                mission_titles_augmented += 1

    if contractgen_zero_xp_titles:
        dynamic = [t for t in contractgen_zero_xp_titles if t in calc_reward_titles]
        no_reward = [t for t in contractgen_zero_xp_titles if t not in calc_reward_titles]
        if no_reward:
            logger.info("Contractgen titles without static rep reward: %d", len(no_reward))
        if dynamic:
            logger.info("Contractgen titles with dynamic calculated reward: %d", len(dynamic))

    logger.info("Augmented %d mission titles", mission_titles_augmented)
    unknown = out.keys() - base_ini.keys()
    if unknown:
        logger.info("Omitted %s mission keys absent from the source", len(unknown))
    out = {key: value for key, value in out.items() if key in base_ini and value}
    print(f"  {len(out)} mission suffix entries generated")
    return out
