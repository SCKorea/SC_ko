"""Top-level orchestrator for mission reward enhancement generation.

``build_mission_rewards(dataforge_dir, base_ini) -> dict`` is the single
public entry point.  It phases the work into:

1. **Index**      — XML path index
2. **Lookups**    — scitem, reputation, standings
3. **Pools**      — Blueprint reward pools
4. **Contracts**  — Scan contract generators
5. **Missions**   — Scan pu_missions & legacy mission XMLs
6. **Augment**    — Build title/description patches
7. **Backfill**   — Add XP tags to pu-only missions
"""

import logging
import re
from dataclasses import dataclass, field
from pathlib import Path

from lxml import etree as ET

from . import _xml_utils as X
from . import _entities as ent
from . import _spawns as spawns
from . import _mission_xml as mxml
from . import _blueprints as bpools
from . import _contracts as contracts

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
    seen_tiers: list[tuple[int, int, str, str, str]]
    personal_cooldown: int = 0
    abandoned_cooldown: int = 0


@dataclass
class AggregatedVariantData:
    """Per-description-key variant data, ready to pass to the builder."""
    desc_key: str
    base_desc: str
    flags: list[str]
    spawns: spawns.SpawnBreakdown
    difficulties: list[str]
    tiers: list[tuple[int, int, str, str]]
    bp_variant_names: list[str]
    all_variants_have_bp: bool
    any_variant_has_bp: bool
    variant_bp_chance: float
    desc_variants: list = field(default_factory=list)


# ── Short aliases for commonly-accessed config ─────────────────────────────────

_MH_EM = mxml._DEFAULT_MISSION_HEADER_EM_TAG
_HDR_DETAILS = mxml._DEFAULT_MISSION_HEADERS["details"]
_HDR_REPUTATION = mxml._DEFAULT_MISSION_HEADERS["reputation"]
_HDR_BLUEPRINTS = mxml._DEFAULT_MISSION_HEADERS["blueprints"]
_HDR_ITEMS = mxml._DEFAULT_MISSION_HEADERS["items"]
_REP_LABEL = mxml._DEFAULT_REP_XP_LABEL


# ────────────────────────────────────────────────────────────────────────────────
# Phase helpers
# ────────────────────────────────────────────────────────────────────────────────

def _build_reputation_lookup(rep_rewards_dir: Path) -> dict[str, int]:
    out: dict[str, int] = {}
    if not rep_rewards_dir.exists():
        return out
    for xml_file in rep_rewards_dir.rglob("*.xml"):
        try:
            root = ET.parse(xml_file).getroot()
            uuid = root.get("__ref")
            rep_amount = root.get("reputationAmount")
            if uuid and rep_amount:
                try:
                    out[uuid] = int(float(rep_amount))
                except (ValueError, TypeError):
                    pass
        except ET.ParseError:
            continue
    return out


def _build_standings_lookup(standings_dir: Path, base_ini: dict) -> dict[str, str]:
    out: dict[str, str] = {}
    if not standings_dir.exists():
        return out
    for xml_file in standings_dir.rglob("*.xml"):
        try:
            root = ET.parse(xml_file).getroot()
            uuid = root.get("__ref")
            display_name = root.get("displayName", "")
            if uuid and display_name.startswith("@"):
                loc_key = display_name.lstrip("@")
                resolved = base_ini.get(loc_key, "")
                if resolved:
                    out[uuid] = resolved
        except ET.ParseError:
            continue
    return out


def _collect_pu_title_info(pu_missions_dir: Path, records: Path,
                           xml_path_index: dict,
                           reputation_lookup: dict[str, int]) -> tuple:
    """Single pass over pu_missions XMLs — collects title→desc mapping,
    cargo/delivery descs, and title→XP for backfill, all in one walk.
    """
    _pu_files: list[Path] = (
        X.index_rglob(xml_path_index, pu_missions_dir, records)
        if pu_missions_dir.exists()
        else []
    )
    pu_title_to_descs: dict[str, set[str]] = {}
    pu_cargo_delivery_descs: set[str] = set()
    pu_title_xps: dict[str, list[int]] = {}

    for xml_file in _pu_files:
        try:
            root = ET.parse(xml_file).getroot()
            title_attr = root.get("title", "")
            desc_attr = root.get("description", "")
            if not title_attr.startswith("@") or not desc_attr.startswith("@"):
                continue
            if X.is_sentinel_loc_ref(title_attr) or X.is_sentinel_loc_ref(desc_attr):
                continue
            title_key = title_attr.lstrip("@")
            desc_key = desc_attr.lstrip("@")
            pu_title_to_descs.setdefault(title_key, set()).add(desc_key)
            _parts = xml_file.parts
            _i = _parts.index("pu_missions") if "pu_missions" in _parts else -1
            if _i >= 0 and _i + 1 < len(_parts) and _parts[_i + 1] in ("cargo", "delivery"):
                pu_cargo_delivery_descs.add(desc_key)
            # XP gathering (for backfill)
            xp = mxml.extract_mission_xp(root, reputation_lookup)
            if xp > 0:
                pu_title_xps.setdefault(title_key, []).append(xp)
        except (ET.ParseError, Exception):
            continue

    return pu_title_to_descs, pu_cargo_delivery_descs, pu_title_xps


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

    seen_tiers: list[tuple[int, int, str]] = []
    for v in variants:
        tier = (v.success_xp, v.failure_xp, v.rank_name, v.system_name, v.difficulty)
        if tier not in seen_tiers:
            seen_tiers.append(tier)

    # Merge XP from contractgen variants AND pu_missions for complete coverage
    unique_xp = sorted(set(sxp for sxp, _, _, _, _ in seen_tiers))
    if pu_title_xps and title_key in pu_title_xps:
        for xp in pu_title_xps[title_key]:
            if xp not in unique_xp:
                unique_xp.append(xp)
        unique_xp.sort()
    has_blueprints = title_key in mission_blueprints
    _bp_variants = [v.has_bp for v in variants]
    _all_have_bp = has_blueprints and all(_bp_variants)

    _cg_desc_keys = {v.desc_key for v in variants if v.desc_key}
    _surviving_no_bp_cargo = bool(
        (pu_cargo_delivery_descs & pu_title_to_descs.get(title_key, set()))
        - _cg_desc_keys
    )

    _any_variant_has_bp = any(_bp_variants)
    # Show [BP?] whenever any variant has BP (not all), regardless of desc-bucket balance
    _bp_partial = (
        has_blueprints and _any_variant_has_bp and not _all_have_bp
    )

    unique_desc_keys: list[str] = []
    for v in variants:
        dk = v.desc_key
        if dk and dk not in unique_desc_keys:
            unique_desc_keys.append(dk)

    # Extract handler-level cooldown (all variants of a mission share the same values)
    _personal_cd = 0
    _abandoned_cd = 0
    for v in variants:
        if v.personal_cooldown and not _personal_cd:
            _personal_cd = v.personal_cooldown
        if v.abandoned_cooldown and not _abandoned_cd:
            _abandoned_cd = v.abandoned_cooldown
        if _personal_cd and _abandoned_cd:
            break

    return _MissionContext(
        title_key=title_key,
        base_title=base_title,
        has_blueprints=has_blueprints,
        all_have_bp=_all_have_bp,
        any_variant_has_bp=_any_variant_has_bp,
        bp_partial=_bp_partial,
        surviving_no_bp_cargo=_surviving_no_bp_cargo,
        unique_xp=unique_xp,
        desc_keys=unique_desc_keys,
        seen_tiers=seen_tiers,
        personal_cooldown=_personal_cd,
        abandoned_cooldown=_abandoned_cd,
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
    all_variants_have_bp = True
    any_variant_has_bp = False
    variant_bp_chance = 0.0
    desc_seen_tiers: list[tuple[int, int, str, str, str]] = []

    for v in desc_variants:
        for f in v.flags:
            if f not in all_flags:
                all_flags.append(f)
        spawns.merge_spawn_breakdowns_max(agg_spawns, v.spawn_counts)
        if v.difficulty and v.difficulty not in all_difficulties:
            all_difficulties.append(v.difficulty)
        if v.has_bp:
            any_variant_has_bp = True
            variant_bp_chance = max(variant_bp_chance, v.bp_chance)
            short_name = contracts.variant_label_short(v.bp_variant_name)
            if short_name and short_name not in bp_variant_names:
                bp_variant_names.append(short_name)
        else:
            all_variants_have_bp = False
        tier = (v.success_xp, v.failure_xp, v.rank_name, v.system_name, v.difficulty)
        if tier not in desc_seen_tiers:
            desc_seen_tiers.append(tier)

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
    )


# ────────────────────────────────────────────────────────────────────────────────
# MissionTextBuilder — builds each text section independently
# ────────────────────────────────────────────────────────────────────────────────

class MissionTextBuilder:
    """Builds individual text sections for mission reward enhancements.

    Each method takes pre-parsed data (_MissionContext or AggregatedVariantData)
    and returns a text string (or \"\").  Methods are pure — they don't mutate state.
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

    # ── Title builders ────────────────────────────────────────────────────

    def build_blueprint_tag(self, ctx: _MissionContext) -> str:
        """Return ' <EM4>[BP]</EM4>' or ' <EM4>[BP?]</EM4>' or ''."""
        if not self.show("blueprint_tag"):
            return ""
        if ctx.all_have_bp and not ctx.surviving_no_bp_cargo:
            return " <EM4>[BP]</EM4>"
        if ctx.bp_partial or (ctx.all_have_bp and ctx.surviving_no_bp_cargo):
            return " <EM4>[BP?]</EM4>"
        return ""

    def build_reputation_tag(self, ctx: _MissionContext) -> str:
        """Return ' <EM4>[1,500 평판]</EM4>' or range form or ''."""
        if not self.show("reputation"):
            return ""
        nonzero_xp = [x for x in ctx.unique_xp if x > 0]
        if len(nonzero_xp) == 1:
            return f" <EM4>[{nonzero_xp[0]:,} {self.rep_label}]</EM4>"
        if len(nonzero_xp) > 1:
            return f" <EM4>[{min(nonzero_xp):,}-{max(nonzero_xp):,} {self.rep_label}]</EM4>"
        return ""

    def build_title(self, ctx: _MissionContext) -> str:
        """Return the title appendix (tags only, no base text)."""
        result = ""
        result += self.build_blueprint_tag(ctx)
        result += self.build_reputation_tag(ctx)
        return result

    # ── Description detail line builders ───────────────────────────────────

    def _build_mission_type_line(self, agg: AggregatedVariantData) -> str:
        """'<EM4>미션 종류 :</EM4> Chain, Starter' or ''."""
        if not self.show("mission_type"):
            return ""
        return f"<EM4>미션 종류 :</EM4> {', '.join(agg.flags) if agg.flags else '일반'}"

    def _build_difficulty_line(self, agg: AggregatedVariantData) -> str:
        """'<EM4>난이도 (1-7):</EM4> Combat 4/7' or ''."""
        if not self.show("difficulty") or not agg.difficulties:
            return ""
        return f"<EM4>난이도 (1-7):</EM4> {agg.difficulties[0]}"

    def _build_spawn_lines(self, agg: AggregatedVariantData) -> list[str]:
        """Delegates to spawns.format_spawn_lines, gated by show('spawns')."""
        if not self.show("spawns"):
            return []
        return spawns.format_spawn_lines(agg.spawns)

    def _build_reputation_lines(self, agg: AggregatedVariantData) -> list[str]:
        """Single-tier or multi-tier rep lines, gated by show("reputation").

        When multiple tiers share the same rank name, labels are derived
        from **system** (first) then **short difficulty** (second) so that
        each line has a unique, human-readable label.  Smart-citizen-style
        variant grouping.

        Duplicate (label, sxp, fxp) tuples are collapsed into a single line
        so that Safe/Unsafe or sub-type variants with identical XP don't
        produce redundant labels.
        """
        if not self.show("reputation"):
            return []
        # (success_xp, failure_xp, rank_name, system_name, difficulty)
        nonzero_tiers = [(s, f, rn, sys, diff)
                         for s, f, rn, sys, diff in agg.tiers if s > 0]
        if not nonzero_tiers:
            return []

        lines: list[str] = []
        if len(nonzero_tiers) == 1:
            sxp, fxp, rn, _sys, _diff = nonzero_tiers[0]
            lines.append(mxml.rep_reward_line(self.rep_label, f"+{sxp:,}", self.rep_label))
            if fxp < 0:
                lines.append(
                    mxml.rep_reward_line("<EM4>실패 패널티</EM4>", f"{fxp:,}", self.rep_label)
                )
            return lines

        # ── Label resolution ──────────────────────────────────────────
        # 1) If every tier has a unique rank name → use rn (original logic).
        # 2) If all tiers share the same rn → use (system → short difficulty)
        #    sequence so each line gets a unique identifier.
        # 3) Fallback: "{i}단계".
        _all_rns = {rn for _, _, rn, _, _ in nonzero_tiers}
        _all_same_rn = len(_all_rns) == 1
        _use_grouping = _all_same_rn and len(nonzero_tiers) > 1
        lines.append(f"<EM4>{self.headers['reputation']}:</EM4>")

        seen: set[tuple[str, int, int]] = set()
        for idx, (sxp, fxp, rn, sys_name, diff) in enumerate(
            sorted(nonzero_tiers, key=lambda t: t[0])
        ):
            if _use_grouping:
                short_sys = mxml._SYSTEM_NAME.get(sys_name, sys_name or "")
                short_diff = mxml.short_difficulty_label(diff) or diff
                label = " / ".join(p for p in (short_sys, short_diff) if p) or f"{idx+1}단계"
            else:
                label = rn if rn else f"{idx+1}단계"
            key = (label, sxp, fxp)
            if key in seen:
                continue
            seen.add(key)
            line = mxml.rep_reward_line(label, f"+{sxp:,}", self.rep_label)
            if fxp < 0:
                line += f" (실패시: {fxp:,})"
            lines.append(line)

        return lines
    def _make_bp_header(self, ctx: _MissionContext,
                        agg: AggregatedVariantData) -> str:
        """Build the blueprint chance header line (for details section)."""
        if not ctx.has_blueprints or not agg.any_variant_has_bp or not self.show("blueprints"):
            return ""
        chance_pct = int(agg.variant_bp_chance * 100)
        if agg.all_variants_have_bp:
            if chance_pct < 100:
                return f"<EM4>청사진 확률:</EM4> {chance_pct}%"
            return "<EM4>청사진 확률:</EM4> 확정"
        elif len(agg.bp_variant_names) > 1:
            variant_note = ", ".join(agg.bp_variant_names)
            return f"<EM4>청사진 확률:</EM4> {chance_pct}% ({variant_note} 한정)"
        return ""

    def _build_cooldown_lines(self, ctx: _MissionContext,
                             agg: AggregatedVariantData | None = None) -> list[str]:
        """Cooldown lines for completion and abandonment, gated by show('cooldown').

        Personal cooldown (완수 후 재수행 대기 시간) is suppressed for
        non-repeatable missions (튜토리얼 / 일회성 flags) since there is
        no meaningful "next time."  Abandon cooldown is always shown.
        """
        if not self.show("cooldown"):
            return []
        lines: list[str] = []
        # Suppress personal cooldown for non-repeatable missions
        is_non_repeatable = bool(
            agg and ("튜토리얼" in agg.flags or "일회성" in agg.flags)
        )
        if ctx.personal_cooldown and not is_non_repeatable:
            minutes = ctx.personal_cooldown
            if minutes >= 60:
                hours = minutes // 60
                rem = minutes % 60
                if rem:
                    lines.append(f"<EM4>완수 후 재수행 대기 시간:</EM4> {hours}시간 {rem}분")
                else:
                    lines.append(f"<EM4>완수 후 재수행 대기 시간:</EM4> {hours}시간")
            else:
                lines.append(f"<EM4>완수 후 재수행 대기 시간:</EM4> {minutes}분")
        if ctx.abandoned_cooldown:
            minutes = ctx.abandoned_cooldown
            if minutes >= 60:
                hours = minutes // 60
                rem = minutes % 60
                if rem:
                    lines.append(f"<EM4>파기 시 재수행 대기 시간:</EM4> {hours}시간 {rem}분")
                else:
                    lines.append(f"<EM4>파기 시 재수행 대기 시간:</EM4> {hours}시간")
            else:
                lines.append(f"<EM4>파기 시 재수행 대기 시간:</EM4> {minutes}분")
        return lines

    def build_details_section(self, ctx: _MissionContext,
                              agg: AggregatedVariantData,
                              bp_header: str = "") -> str:
        """Assemble the full '임무 세부내용' block."""
        lines: list[str] = []

        mt_line = self._build_mission_type_line(agg)
        if mt_line:
            lines.append(mt_line)

        diff_line = self._build_difficulty_line(agg)
        if diff_line:
            lines.append(diff_line)

        lines.extend(self._build_spawn_lines(agg))
        lines.extend(self._build_reputation_lines(agg))
        lines.extend(self._build_cooldown_lines(ctx, agg))

        if bp_header:
            lines.append(bp_header)

        if not lines:
            return ""

        details_block = "\\n".join(lines)
        return details_block

    def build_blueprint_section(self, ctx: _MissionContext,
                                agg: AggregatedVariantData) -> str:
        """Assemble the full '청사진 보상' block."""
        if not ctx.has_blueprints or not agg.any_variant_has_bp or not self.show("blueprints"):
            return ""

        pools_by_system = self.mission_blueprints.get(ctx.title_key, {})
        desc_systems = {v.system_name for v in agg.desc_variants if v.has_bp}
        desc_pools = {
            s: by_label
            for s, by_label in pools_by_system.items()
            if s in desc_systems
        }
        if not desc_pools:
            desc_pools = pools_by_system

        unique_fps: dict = {}
        for sys_name, by_label in desc_pools.items():
            for pool_label, items in by_label.items():
                fp = tuple(items)
                unique_fps.setdefault(fp, []).append((sys_name, pool_label))

        bp_body_parts: list[str] = []
        if len(unique_fps) == 1:
            items = list(next(iter(unique_fps)))
            only_keys = next(iter(unique_fps.values()))
            only_labels = sorted({l for _, l in only_keys if l})
            if only_labels:
                only_systems = sorted({s for s, _ in only_keys})
                header = f"{', '.join(only_systems)}, {', '.join(only_labels)}"
                bp_body_parts.append(
                    f"<EM4>[{header}]</EM4>\\n"
                    + "\\n".join(f"- {name}" for name in items)
                )
            else:
                bp_body_parts.append(
                    "\\n".join(f"- {name}" for name in items)
                )
        else:
            for fp, keys in sorted(unique_fps.items(),
                                   key=lambda kv: sorted(kv[1])):
                systems = sorted({s for s, _ in keys})
                labels = sorted({l for _, l in keys if l})
                sys_str = ", ".join(systems)
                header = (
                    f"{sys_str}, {', '.join(labels)}" if labels else sys_str
                )
                bp_body_parts.append(
                    f"<EM4>[{header}]</EM4>\\n"
                    + "\\n".join(f"- {name}" for name in fp)
                )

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
        if len(agg.bp_variant_names) > 1:
            quoted = ", ".join(agg.bp_variant_names)
            return f"<EM4>? = {quoted} 버전 임무 보상</EM4>"
        elif not len(agg.bp_variant_names):
            return "<EM4>일부 버전의 임무만 청사진 보상 존재</EM4>"
        return ""

    # ── Description orchestrator ──────────────────────────────────────────

    def build_description(self, ctx: _MissionContext,
                          agg: AggregatedVariantData) -> str:
        """Return the description appendix (sections only, no base text).

        Orchestrates: blueprint section → items section →
        details section → BP-variant footnote.  Returns \"\"
        if no sections were added.
        """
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


# ────────────────────────────────────────────────────────────────────────────────
# Main entry point
# ────────────────────────────────────────────────────────────────────────────────

def build_mission_rewards(dataforge_dir: Path, base_ini: dict,
                          mdf: list[str] | None = None,
                          section_title: str | None = None) -> dict:
    """Return {loc_key: suffix} patches for mission titles and descriptions.

    Reads DataForge entity XMLs from *dataforge_dir*/libs/foundry/records/.
    *base_ini* is the merged translation/fallback lookup (key → text).
    """
    records = dataforge_dir / "libs" / "foundry" / "records"
    if not records.exists():
        raise FileNotFoundError(
            f"DataForge records not found at {records}. "
            f"Run get_datacore() first."
        )

    # Resolve MDF (Mission Details Fields) from parameter, with backward-compat default
    if mdf is None:
        mdf = ["blueprint_tag", "reputation", "blueprints"]
    mdf_set = set(mdf)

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
    mag_lookup, entity_names, entity_names_by_filename, entity_name_tags = \
        X.cached_lookup(
            dataforge_dir, "scitem_lookups",
            lambda: ent.build_scitem_lookups(
                records / "entities" / "scitem", base_ini,
                xml_path_index=xml_path_index, records_dir=records,
                tag_config=None,
            ),
        )
    print(f"  Entity names: {len(entity_names)}, "
          f"filename fallback: {len(entity_names_by_filename)}, "
          f"name-tags: {len(entity_name_tags)}")

    print("Building reputation lookup...")
    rep_rewards_dir = records / "reputation" / "rewards" / "missionrewards_reputation"
    reputation_lookup = X.cached_lookup(
        dataforge_dir, "reputation",
        lambda: _build_reputation_lookup(rep_rewards_dir),
    )
    print(f"  {len(reputation_lookup)} reputation reward definitions")

    print("Building standings lookup...")
    standings_dir = records / "reputation" / "standings"
    standings_lookup = X.cached_lookup(
        dataforge_dir, "standings",
        lambda: _build_standings_lookup(standings_dir, base_ini),
    )
    print(f"  {len(standings_lookup)} reputation standing definitions")

    # ── Phase 3: Blueprint pools ───────────────────────────────────────────
    pool_dir = records / "crafting" / "blueprintrewards"
    bp_dir   = records / "crafting" / "blueprints" / "crafting"
    logger.info(f"Blueprint dirs: pool_dir={pool_dir} (exists={pool_dir.exists()}), bp_dir={bp_dir} (exists={bp_dir.exists()})")
    blueprint_pools, pool_names = X.cached_lookup(
        dataforge_dir, "blueprint_pools_v2",
        lambda: bpools.build_blueprint_pool_lookup(
            pool_dir, bp_dir, entity_names,
            entity_names_by_filename=entity_names_by_filename,
            entity_name_tags=entity_name_tags,
            name_tag_placement="append",
            loc=base_ini,
        ),
    )
    logger.info(f"Blueprint pools built: {len(blueprint_pools)} pools, {len(pool_names)} pool names")
    for pool_uuid, pool_data in blueprint_pools.items():
        total_items = sum(len(items) for items in pool_data.values())
        logger.info(f"  Pool {pool_uuid} ({pool_names.get(pool_uuid, 'unknown')}): {len(pool_data)} labels, {total_items} total items")

    # ── Phase 4: Contract generators ───────────────────────────────────────
    contractgen_dir = records / "contracts" / "contractgenerator"
    logger.info(f"Contract generator dir: {contractgen_dir} (exists={contractgen_dir.exists()})")
    contractgen_missions, mission_blueprints, mission_bp_chance, mission_items = \
        contracts.scan_contract_generators(
            contractgen_dir, reputation_lookup, blueprint_pools, entity_names,
            xml_path_index=xml_path_index, records_dir=records,
            pool_names=pool_names, standings_lookup=standings_lookup,
        )
    logger.info(f"Processed {len(contractgen_missions)} contract generator mission variants")
    logger.info(f"Mission blueprints: {len(mission_blueprints)} titles with blueprints")
    for title_key, systems in list(mission_blueprints.items())[:5]:
        for sys_name, labels in systems.items():
            total = sum(len(items) for items in labels.values())
            logger.info(f"  {title_key} @ {sys_name}: {total} blueprint items across {len(labels)} pools")

    # ── Phase 5: Mission entity scanning ───────────────────────────────────
    print("Generating mission reward enhancements...")
    out: dict[str, str] = {}

    def _show(field: str) -> bool:
        return field in mdf_set

    heading = section_title or _HDR_DETAILS
    mission_sep = f"\\n\\n<{_MH_EM}>{heading}</{_MH_EM}>\\n"

    pu_missions_dir = records / "missionbroker" / "pu_missions"
    if pu_missions_dir.exists():
        phase5_out = ent.scan_entity_dir(
            pu_missions_dir,
            lambda root: mxml.enhancements_mission(root, reputation_lookup, rep_xp_label=_REP_LABEL, show_fn=_show),
            loc=base_ini, loc_key_fn=mxml.mission_loc_key,
            separator=mission_sep, capture_all=True, append_only=True,
            xml_path_index=xml_path_index, records_dir=records,
        )
        out.update(phase5_out)

    # Scan legacy mission directories
    for mission_dir in [
        records / "entities" / "missions",
        records / "entities" / "contracts",
        records / "entities" / "jobterminal",
    ]:
        if mission_dir.exists():
            phase5_out = ent.scan_entity_dir(
                mission_dir,
                lambda root: mxml.enhancements_mission(root, reputation_lookup, rep_xp_label=_REP_LABEL, show_fn=_show),
                loc=base_ini, separator=mission_sep, capture_all=True, append_only=True,
                xml_path_index=xml_path_index, records_dir=records,
            )
            out.update(phase5_out)

    logger.info(f"Finished missions scan ({len(out)} entries)")

    # ── Phase 6: Augment titles + descriptions from contractgen data ───────
    # Single-pass pu_missions collection (title→desc, cargo/delivery, XP)
    pu_title_to_descs, pu_cargo_delivery_descs, pu_title_xps = \
        _collect_pu_title_info(pu_missions_dir, records, xml_path_index, reputation_lookup)

    # Instantiate builder with runtime config + lookup data
    builder = MissionTextBuilder(
        mdf=mdf_set,
        headers=mxml._DEFAULT_MISSION_HEADERS,
        rep_label=_REP_LABEL,
        em_tag=_MH_EM,
        mission_blueprints=mission_blueprints,
        mission_items=mission_items,
        section_title=section_title,
    )

    mission_titles_augmented = 0

    for title_key, variants in contractgen_missions.items():
        # ,P placeholder: skip if no text (use two-level lookup matching original)
        _tp_check = base_ini.get(title_key) or base_ini.get(title_key + ",P")
        if title_key.endswith(',P') and _tp_check is None:
            continue

        # ── Phase A: compute shared mission context ──
        ctx = _build_mission_context(
            title_key, variants, base_ini, mission_blueprints,
            pu_cargo_delivery_descs, pu_title_to_descs, pu_title_xps,
        )

        # ── Phase B: build title appendix from context ──
        title_appendix = builder.build_title(ctx)
        if title_appendix:
            out[title_key] = title_appendix
            mission_titles_augmented += 1

        # ── Phase C: build each description appendix ──
        for desc_key in ctx.desc_keys:
            if desc_key.endswith(',P') and not base_ini.get(desc_key):
                continue
            desc_variants = [v for v in variants if v.desc_key == desc_key]
            agg = _aggregate_variant_data(desc_variants, desc_key, base_ini)
            desc_appendix = builder.build_description(ctx, agg)
            if desc_appendix:
                # Merge logic: Phase 6 data from contractgen is more accurate than
                # Phase 5 data from pu_missions scan.  Always use Phase 6 when it
                # has additional sections, preferring BP-bearing entries.
                new_has_bp = f"<{_MH_EM}>{_HDR_BLUEPRINTS}</{_MH_EM}>" in desc_appendix
                existing = out.get(desc_key)
                existing_has_bp = (
                    f"<{_MH_EM}>{_HDR_BLUEPRINTS}</{_MH_EM}>" in existing
                    if existing else False
                )
                if existing is None:
                    out[desc_key] = desc_appendix
                elif new_has_bp and not existing_has_bp:
                    # Phase 6 adds blueprints that Phase 5 lacked — full upgrade
                    logger.debug(
                        f"Upgrading desc_key {desc_key!r} — earlier title wrote "
                        f"without blueprints, title_key {title_key!r} has them"
                    )
                    out[desc_key] = desc_appendix
                elif not builder.show("blueprints"):
                    out[desc_key] = desc_appendix
                elif builder.show("blueprints") and ctx.has_blueprints and not existing_has_bp:
                    # Title offers blueprints but this desc's variants don't
                    # directly list them.  Still use Phase 6 (more accurate
                    # reputation / spawns from contractgen) and add context note.
                    note = "<EM4>일부 버전의 임무만 청사진 보상 존재</EM4>"
                    if note not in desc_appendix:
                        merged = desc_appendix + "\\n\\n" + note
                    else:
                        merged = desc_appendix
                    out[desc_key] = merged

    # ── Phase 7: Backfill XP for pu-only missions ──────────────────────────
    # Clean up orphan pu-only descs from BP-tagged titles
    orphans_dropped = 0
    for _title_key, _variants in contractgen_missions.items():
        if not builder.show("blueprints") or _title_key not in mission_blueprints:
            continue
        _cg_descs = {v.desc_key for v in _variants if v.desc_key}
        for _orphan in pu_title_to_descs.get(_title_key, set()) - _cg_descs:
            if _orphan in pu_cargo_delivery_descs:
                continue
            if out.pop(_orphan, None) is not None:
                orphans_dropped += 1
    if orphans_dropped:
        logger.info(
            f"Dropped {orphans_dropped} pu-only orphan desc entries "
            "from BP-tagged titles"
        )

    # Add XP tags to pu-only titles that contractgen missed
    if builder.show("reputation"):
        xp_tag_re = re.compile(r"<EM4>\[\d[\d,]*(?:[–\-]\d[\d,]*)?\s*\w+\]</EM4>")
        for title_key, xps in pu_title_xps.items():
            base_title = base_ini.get(title_key)
            # ,P placeholder keys: only proceed if there's actual text available
            if title_key.endswith(',P') and base_title is None:
                continue
            if not base_title:
                base_title = X.humanize_key(title_key)
            current = out.get(title_key, "")
            if xp_tag_re.search(current):
                continue
            unique_xp = sorted(set(xps))
            if len(unique_xp) == 1:
                current += f" <EM4>[{unique_xp[0]:,} {_REP_LABEL}]</EM4>"
            else:
                current += f" <EM4>[{min(unique_xp):,}-{max(unique_xp):,} {_REP_LABEL}]</EM4>"
            out[title_key] = current
            mission_titles_augmented += 1

    logger.info(f"Augmented {mission_titles_augmented} mission titles")
    unknown = out.keys() - base_ini.keys()
    if unknown:
        logger.info("Omitted %s mission keys absent from the source", len(unknown))
    out = {key: value for key, value in out.items() if key in base_ini and value}
    print(f"  {len(out)} mission suffix entries generated")
    return out
