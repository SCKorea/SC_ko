"""Mission XML analysis — difficulty, XP, flags, engagement type, and the
``enhancements_mission`` string builder for individual mission entity XMLs."""

import logging

from lxml import etree as ET

from . import _xml_utils as X
from ._spawns import (
    extract_spawn_counts, format_spawn_lines, extract_turret_info,
)

logger = logging.getLogger(__name__)

# ── Default Korean labels ──────────────────────────────────────────────────────

_DEFAULT_MISSION_HEADERS = {
    "details":        "임무 세부내용",
    "blueprints":     "청사진 보상",
    "items":          "아이템 보상",
    "blueprint_data": "청사진 데이터",
}
_DEFAULT_REP_XP_LABEL = "평판"
_DEFAULT_MISSION_HEADER_EM_TAG = "EM3"

_SYSTEM_NAME = {
    "Stanton": "스탠턴",
    "Pyro": "파이로",
    "Nyx": "닉스",
    "Odin": "오딘",
    "Castra": "카스트라",
    "Terra": "테라",
    "Stanton4a": "칼리오페",
}

# ── Engagement classification ──────────────────────────────────────────────────

_FPS_TOKENS = (
    "_fps_", "fps_", "_fps", "fpsmine",
    "_ugf_", "ugf_", "_ugf",
    "_onfoot_", "onfoot_", "_onfoot",
    "_foot_",
)

_FPS_PLUS_SHIP_TOKENS = (
    "recovercargo", "cargo_recover",
    "salvage", "hauling",
    "freight",
)


def classify_mission_engagement(loc_key: str | None) -> str:
    if not loc_key:
        return "Ship"
    key_lower = loc_key.lower()
    has_fps = any(tok in key_lower for tok in _FPS_TOKENS)
    if not has_fps:
        return "Ship"
    has_transport = any(tok in key_lower for tok in _FPS_PLUS_SHIP_TOKENS)
    if has_transport:
        return "FPS & Ship"
    return "FPS"


# ── Difficulty ─────────────────────────────────────────────────────────────────

def _parse_difficulty_rating(value: str) -> int:
    if not value:
        return 0
    parts = value.rsplit("_", 1)
    if len(parts) == 2 and parts[1].isdigit():
        return int(parts[1])
    return 0


def extract_difficulty(element: ET.Element) -> str:
    diff_elem = element.find(".//ContractDifficulty")
    if diff_elem is not None:
        combat = _parse_difficulty_rating(diff_elem.get("mechanicalSkill", ""))
        complexity = _parse_difficulty_rating(diff_elem.get("mentalLoad", ""))
        risk = _parse_difficulty_rating(diff_elem.get("riskOfLoss", ""))
        knowledge = _parse_difficulty_rating(diff_elem.get("gameKnowledge", ""))
        if any([combat, complexity, risk, knowledge]):
            parts = []
            if combat:
                parts.append(f"Combat {combat}/7")
            if complexity:
                parts.append(f"Complexity {complexity}/7")
            if risk:
                parts.append(f"Risk {risk}/7")
            if knowledge:
                parts.append(f"Knowledge {knowledge}/7")
            return " | ".join(parts)
    diff_val = element.get("missionDifficulty", "-1")
    if diff_val and diff_val != "-1":
        try:
            return f"{int(diff_val)}/7"
        except ValueError:
            pass
    return ""


# ── Mission XP ─────────────────────────────────────────────────────────────────

def extract_mission_xp(root: ET.Element, reputation_lookup: dict[str, int] | None = None) -> int:
    reputation_lookup = reputation_lookup or {}
    total_rep_xp = 0
    rep_lists = root.findall(".//missionResultReputationRewards/SReputationAmountListParams")
    if rep_lists:
        first_outcome = rep_lists[0]
        rep_amounts = first_outcome.findall(".//SReputationAmountParams")
        if rep_amounts:
            primary_scope = rep_amounts[0].get("reputationScope")
            for rep_amount in rep_amounts:
                if rep_amount.get("reputationScope") == primary_scope:
                    reward_uuid = rep_amount.get("reward")
                    if reward_uuid and reward_uuid in reputation_lookup:
                        total_rep_xp += reputation_lookup[reward_uuid]
    return total_rep_xp


# ── Mission type flags ─────────────────────────────────────────────────────────

def extract_mission_flags(root: ET.Element) -> list[str]:
    null_uuid = "00000000-0000-0000-0000-000000000000"
    flags = []
    linked = root.get("linkedMission", null_uuid)
    if linked != null_uuid:
        flags.append("Chain")
    if root.get("tutorial") == "1":
        flags.append("Starter")
    if root.get("onceOnly") == "1":
        flags.append("Unique")
    return flags


# ── Reputation reward line formatting ──────────────────────────────────────────

def rep_reward_line(field_name: str, amount_str: str, rep_xp_label: str) -> str:
    if field_name and field_name != rep_xp_label:
        return f"<EM4>{field_name}:</EM4> {amount_str} {rep_xp_label}"
    return f"<EM4>{rep_xp_label}:</EM4> {amount_str}"


# ── Mission loc key extraction ─────────────────────────────────────────────────

def mission_loc_key(root: ET.Element) -> str | None:
    desc = root.get("description", "")
    if desc.startswith("@") and not X.is_sentinel_loc_ref(desc):
        return desc.lstrip("@")
    return None


# ── Full mission enhancement string ────────────────────────────────────────────

def enhancements_mission(root: ET.Element, reputation_lookup: dict[str, int] | None = None,
                         rep_xp_label: str = _DEFAULT_REP_XP_LABEL,
                         show_fn = None) -> str:
    """Extract mission stats from pu_missions / legacy mission XML roots.

    *show_fn(field_name)* gates each feature line.  When None (default),
    every field is shown.  See ``_mdf`` / ``_show`` in
    ``build_mission_rewards`` for the set of recognised field names.
    """
    def _show(field: str) -> bool:
        return show_fn(field) if show_fn else True

    lines = []
    reputation_lookup = reputation_lookup or {}
    try:
        if _show("engagement_type"):
            loc_key = mission_loc_key(root) or X.loc_key(root)
            lines.append(f"<EM4>Engagement Type:</EM4> {classify_mission_engagement(loc_key)}")
        if _show("mission_type"):
            flags = extract_mission_flags(root)
            lines.append(f"<EM4>Mission Type:</EM4> {', '.join(flags) if flags else 'Standard'}")
        if _show("difficulty"):
            difficulty = extract_difficulty(root)
            if difficulty:
                lines.append(f"<EM4>Difficulty (1-7):</EM4> {difficulty}")
        if _show("reputation"):
            total_rep_xp = extract_mission_xp(root, reputation_lookup)
            if total_rep_xp > 0:
                lines.append(f"<EM4>{rep_xp_label}:</EM4> +{total_rep_xp:,}")
        if _show("spawns"):
            lines.extend(format_spawn_lines(extract_spawn_counts(root)))
        if _show("turrets"):
            turret_info = extract_turret_info(root)
            if turret_info:
                lines.append(f"<EM4>Turrets:</EM4> {turret_info}")
    except Exception:
        pass
    return "\\n".join(lines) if lines else ""
