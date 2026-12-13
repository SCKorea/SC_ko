"""Mission XML analysis — difficulty, XP, flags, engagement classification, and
shared Korean mission label constants."""

import logging
import re

from lxml import etree as ET

from . import _xml_utils as X

logger = logging.getLogger(__name__)

_REP_TRACK_PREFIX_RE = re.compile(r"^Rep(?:Standing|Scope)_([A-Za-z]+)_")

# ── Default Korean labels ──────────────────────────────────────────────────────

_DEFAULT_MISSION_HEADERS = {
    "details":        "임무 정보",
    "blueprints":     "청사진 보상",
    "items":          "아이템 보상",
    "blueprint_data": "청사진 데이터",
    "reputation":     "평판 보상",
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
    "ArcCorp": "아크콥",
    "Crusader": "크루세이더",
}

# ── Engagement classification ──────────────────────────────────────────────────

_ENGAGEMENT_TYPES = {
    "ship": "Ship",
    "fps": "FPS",
    "fps_and_ship": "FPS & Ship",
}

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
        return _ENGAGEMENT_TYPES["ship"]
    key_lower = loc_key.lower()
    has_fps = any(tok in key_lower for tok in _FPS_TOKENS)
    if not has_fps:
        return _ENGAGEMENT_TYPES["ship"]
    has_transport = any(tok in key_lower for tok in _FPS_PLUS_SHIP_TOKENS)
    if has_transport:
        return _ENGAGEMENT_TYPES["fps_and_ship"]
    return _ENGAGEMENT_TYPES["fps"]


# ── Difficulty ─────────────────────────────────────────────────────────────────

_DIFFICULTY_LABELS = {
    "mechanicalSkill": "전투",
    "mentalLoad": "복잡성",
    "riskOfLoss": "위험도",
    "gameKnowledge": "지식 수준",
}
_COMBAT_DIFFICULTY_RE = re.compile(
    rf"{re.escape(_DIFFICULTY_LABELS['mechanicalSkill'])}\s+(\d+)/7"
)

# Short Korean difficulty labels keyed by combat rating (1–7).
# Used as variant-grouping labels in reputation lines when all
# tiers share the same rank name.
_DIFFICULTY_SHORT: dict[int, str] = {
    1: "매우 쉬움",
    2: "쉬움",
    3: "보통",
    4: "다소 어려움",
    5: "어려움",
    6: "매우 어려움",
    7: "극한",
}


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
        parts = []
        for attr_name, label in _DIFFICULTY_LABELS.items():
            rating = _parse_difficulty_rating(diff_elem.get(attr_name, ""))
            if rating:
                parts.append(f"{label} {rating}/7")
        if parts:
            return " | ".join(parts)
    diff_val = element.get("missionDifficulty", "-1")
    if diff_val and diff_val != "-1":
        try:
            return f"{int(diff_val)}/7"
        except ValueError:
            pass
    return ""


# ── Mission XP ─────────────────────────────────────────────────────────────────

def short_difficulty_label(difficulty_str: str | None) -> str:
    """Return a compact Korean difficulty label from a full difficulty string.

    Maps the combat rating (first number) through ``_DIFFICULTY_SHORT``,
    falling back to the original string when parsing fails.  Returns ""
    for None / empty input.
    """
    if not difficulty_str:
        return ""
    # Extract the first number (combat rating) from strings like
    # "전투 3/7 | 복잡성 3/7 | 위험도 2/7 | 지식 수준 3/7"
    m = _COMBAT_DIFFICULTY_RE.match(difficulty_str)
    if m:
        rating = int(m.group(1))
        return _DIFFICULTY_SHORT.get(rating, difficulty_str)
    return difficulty_str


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

_MISSION_FLAGS = {
    "linked": "연속",
    "tutorial": "튜토리얼",
    "once_only": "일회성",
    "normal": "일반",
}


def extract_mission_flags(root: ET.Element) -> list[str]:
    null_uuid = "00000000-0000-0000-0000-000000000000"
    flags = []
    linked = root.get("linkedMission", null_uuid)
    if linked != null_uuid:
        flags.append(_MISSION_FLAGS["linked"])
    if root.get("tutorial") == "1":
        flags.append(_MISSION_FLAGS["tutorial"])
    if root.get("onceOnly") == "1":
        flags.append(_MISSION_FLAGS["once_only"])
    return flags


# ── Mission loc key extraction ─────────────────────────────────────────────────

def mission_loc_key(root: ET.Element) -> str | None:
    desc = root.get("description", "")
    if desc.startswith("@") and not X.is_sentinel_loc_ref(desc):
        return desc.lstrip("@")
    return None
