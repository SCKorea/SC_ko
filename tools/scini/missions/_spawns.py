"""Spawn classification system for mission enhancement data.

Categorises spawn groups (ships / NPCs) into hostile / friendly / objective
buckets based on a curated keyword table, then aggregates and formats counts.
"""

import logging
import re

from lxml import etree as ET

logger = logging.getLogger(__name__)

# ── Spawn bucket constants ─────────────────────────────────────────────────────

SPAWN_HOSTILE = "hostile"
SPAWN_FRIENDLY = "friendly"
SPAWN_OBJECTIVE = "objective"
SPAWN_UNKNOWN = "unknown"

_SPAWN_LABELS = {
    "unknown": "알 수 없음",
    "ace_pilot": "에이스 파일럿",
}

_SPAWN_BUCKET_HEADERS = {
    SPAWN_HOSTILE: "적",
    SPAWN_FRIENDLY: "아군",
    SPAWN_OBJECTIVE: "목표",
}

_TURRET_LABELS = {
    "present": "존재",
    "friendly": "아군",
    "hostile": "적",
}

# ── Keyword classification table ───────────────────────────────────────────────
# Each entry: (substring, kind_filter | None, bucket, display_label)

_SPAWN_KEYWORD_TABLE: tuple[tuple[str, str | None, str, str], ...] = (
    ("shiptodefend",     "ship", SPAWN_FRIENDLY,  "보호 대상 함선"),
    ("ship to defend",   "ship", SPAWN_FRIENDLY,  "보호 대상 함선"),
    ("escortship",       "ship", SPAWN_FRIENDLY,  "호위 함선"),
    ("escort ship",      "ship", SPAWN_FRIENDLY,  "호위 함선"),
    ("salvageable",      "ship", SPAWN_FRIENDLY,  "샐비징 대상 함선"),
    ("recipientship",    "ship", SPAWN_FRIENDLY,  "고객 함선"),
    ("recipient",        "ship", SPAWN_FRIENDLY,  "고객 함선"),
    ("friendlyship",     "ship", SPAWN_FRIENDLY,  "아군 함선"),
    ("interdiction",     "ship", SPAWN_HOSTILE,   "요격 함선"),
    ("acepilotship",     "ship", SPAWN_HOSTILE,   _SPAWN_LABELS["ace_pilot"]),
    ("acepilot",         "ship", SPAWN_HOSTILE,   _SPAWN_LABELS["ace_pilot"]),
    ("ace pilot",        "ship", SPAWN_HOSTILE,   _SPAWN_LABELS["ace_pilot"]),
    ("heist",            "ship", SPAWN_HOSTILE,   "하이스트 대상 함선"),
    ("security ships",   "ship", SPAWN_HOSTILE,   "치안 함선"),
    ("security_ships",   "ship", SPAWN_HOSTILE,   "치안 함선"),
    ("initialenemies",   "ship", SPAWN_HOSTILE,   "적 웨이브"),
    ("pirate",           None,   SPAWN_HOSTILE,   "해적"),
    ("bandit",           None,   SPAWN_HOSTILE,   "강도"),
    ("xeno",             "ship", SPAWN_HOSTILE,   "제노쓰렛"),
    ("vulture",          "ship", SPAWN_HOSTILE,   "제노쓰렛"),
    ("ninetails",        None,   SPAWN_HOSTILE,   "나인테일즈"),
    ("nine tails",       None,   SPAWN_HOSTILE,   "나인테일즈"),
    ("nine_tails",       None,   SPAWN_HOSTILE,   "나인테일즈"),
    ("mauler",           "ship", SPAWN_HOSTILE,   "마울러"),
    ("polaris",          "ship", SPAWN_HOSTILE,   "폴라리스"),
    ("prospector",       "ship", SPAWN_HOSTILE,   "프로스펙터"),
    ("kopion",           None,   SPAWN_HOSTILE,   "코피온"),
    ("private security", "npc",  SPAWN_HOSTILE,   "사설 경비"),
    ("privatesecurity",  "npc",  SPAWN_HOSTILE,   "사설 경비"),
    ("privsec",          "npc",  SPAWN_HOSTILE,   "사설 경비"),
    ("civilian",         None,   SPAWN_FRIENDLY,  "민간인"),
    ("civillian",        None,   SPAWN_FRIENDLY,  "민간인"),
    ("civs",             "npc",  SPAWN_FRIENDLY,  "민간인"),
    ("civ",              "npc",  SPAWN_FRIENDLY,  "민간인"),
    ("hostage",          "npc",  SPAWN_FRIENDLY,  "인질"),
    ("probe ",           "ship", SPAWN_OBJECTIVE, "감시기"),
    ("probe1",           "ship", SPAWN_OBJECTIVE, "감시기"),
    ("probe2",           "ship", SPAWN_OBJECTIVE, "감시기"),
    ("probe3",           "ship", SPAWN_OBJECTIVE, "감시기"),
    ("allies",           "ship", SPAWN_HOSTILE,   "적 동료"),
    ("ally",             "ship", SPAWN_HOSTILE,   "적 동료"),
    ("boss",             "npc",  SPAWN_HOSTILE,   "보스"),
    ("backup",           "npc",  SPAWN_HOSTILE,   "지원병력"),
    ("juggernaut",       None,   SPAWN_HOSTILE,   "저거넛"),
    ("sniper",           "npc",  SPAWN_HOSTILE,   "저격수"),
    ("cqc",              "npc",  SPAWN_HOSTILE,   "CQC"),
    ("soldier",          "npc",  SPAWN_HOSTILE,   "병사"),
    ("techie",           "npc",  SPAWN_HOSTILE,   "기술자"),
    ("techi",            "npc",  SPAWN_HOSTILE,   "기술자"),
    ("tech",             "npc",  SPAWN_HOSTILE,   "기술자"),
    ("captain",          "npc",  SPAWN_HOSTILE,   "대장"),
    ("sentry",           "npc",  SPAWN_HOSTILE,   "센트리"),
    ("guard",            "npc",  SPAWN_HOSTILE,   "경비병"),
    ("grunt",            "npc",  SPAWN_HOSTILE,   "그런트"),
    ("attacker",         "npc",  SPAWN_HOSTILE,   "공격병"),
    ("target",           None,   SPAWN_HOSTILE,   "대상"),
    ("reinforcement",    None,   SPAWN_HOSTILE,   "증원"),
    ("reinforcments",    None,   SPAWN_HOSTILE,   "증원"),
    ("enemy",            None,   SPAWN_HOSTILE,   "적"),
    ("enemies",          None,   SPAWN_HOSTILE,   "적"),
    ("hostile",          None,   SPAWN_HOSTILE,   "적"),
    ("defender",         None,   SPAWN_HOSTILE,   "수비병"),
    ("wave",             "ship", SPAWN_HOSTILE,   "적 웨이브"),
    ("level ",           "npc",  SPAWN_HOSTILE,   "적"),
    ("lightspawn",       "npc",  SPAWN_HOSTILE,   "적"),
    ("mediumspawn",      "npc",  SPAWN_HOSTILE,   "적"),
    ("heavyspawn",       "npc",  SPAWN_HOSTILE,   "적"),
    ("basic",            "npc",  SPAWN_HOSTILE,   "적"),
    ("easy",             "npc",  SPAWN_HOSTILE,   "적"),
    ("medium",           "npc",  SPAWN_HOSTILE,   "적"),
    ("hard",             "npc",  SPAWN_HOSTILE,   "적"),
    ("exterior",         "npc",  SPAWN_HOSTILE,   "적"),
    ("defence",          "npc",  SPAWN_HOSTILE,   "적"),
    ("building",         "npc",  SPAWN_HOSTILE,   "적"),
    ("spawncloset",      "npc",  SPAWN_HOSTILE,   "적"),
    ("escort",           None,   SPAWN_FRIENDLY,  "호위"),
    ("friendly",         None,   SPAWN_FRIENDLY,  "아군"),
    ("protect",          None,   SPAWN_FRIENDLY,  "보호 대상"),
)

_WRAPPER_HOSTILE_FALLBACK: tuple[tuple[str, str], ...] = (
    ("hostileshipspawn",   "적"),
    ("hostilespawn",       "적"),
    ("targetspawn",        "목표대상"),
    ("eliminate",          "적"),
    ("boss",               "보스"),
)

# ── Type alias ─────────────────────────────────────────────────────────────────

SpawnBreakdown = dict[str, dict[str, int]]


# ── Classification ─────────────────────────────────────────────────────────────

def classify_spawn_group(name: str, kind: str) -> tuple[str, str]:
    name_lower = name.lower()
    for substring, kind_filter, bucket, label in _SPAWN_KEYWORD_TABLE:
        if kind_filter is not None and kind_filter != kind:
            continue
        if substring in name_lower:
            return bucket, label
    return SPAWN_UNKNOWN, _SPAWN_LABELS["unknown"]


def _wrapper_hostile_fallback(group: ET.Element) -> tuple[str, str] | None:
    node = group.getparent()
    while node is not None:
        if node.tag == "MissionProperty":
            wrapper_name = (node.get("missionVariableName") or "").lower()
            for substring, label in _WRAPPER_HOSTILE_FALLBACK:
                if substring in wrapper_name:
                    return SPAWN_HOSTILE, label
            return None
        node = node.getparent()
    return None


# ── Spawn counting ─────────────────────────────────────────────────────────────

def empty_spawn_breakdown() -> SpawnBreakdown:
    return {
        SPAWN_HOSTILE: {},
        SPAWN_FRIENDLY: {},
        SPAWN_OBJECTIVE: {},
        SPAWN_UNKNOWN: {},
    }


def add_spawn(breakdown: SpawnBreakdown, bucket: str, label: str, count: int) -> None:
    if count <= 0:
        return
    breakdown[bucket][label] = breakdown[bucket].get(label, 0) + count


def within_excluded_subtree(
    node: ET.Element,
    scope: ET.Element,
    exclude_tags: str | tuple[str, ...] | None,
) -> bool:
    """True if *node* has an ancestor tagged one of *exclude_tags* below *scope*."""
    if not exclude_tags:
        return False
    tags = (exclude_tags,) if isinstance(exclude_tags, str) else exclude_tags
    parent = node.getparent()
    while parent is not None and parent is not scope:
        if parent.tag in tags:
            return True
        parent = parent.getparent()
    return False


def _spawn_count(value: str, group: str, attribute: str) -> int:
    """Parse a spawn count as an integer, accepting whole floats like ``"4.0"``."""
    try:
        return int(value)
    except ValueError:
        pass
    try:
        as_float = float(value)
        if as_float.is_integer():
            return int(as_float)
    except (ValueError, OverflowError):
        pass
    logger.warning(
        "Spawn count is not a whole number, counted as 0: %s %s=%r",
        group, attribute, value,
    )
    return 0


def extract_spawn_counts(
    element: ET.Element,
    exclude_within: str | tuple[str, ...] | None = None,
) -> SpawnBreakdown:
    breakdown = empty_spawn_breakdown()
    for sg in element.findall(".//SpawnDescription_ShipGroup"):
        if within_excluded_subtree(sg, element, exclude_within):
            continue
        name = sg.get("Name", "")
        ships = sg.findall(".//SpawnDescription_Ship")
        total = sum(
            _spawn_count(s.get("concurrentAmount", "0"), name, "concurrentAmount")
            for s in ships
        )
        if total <= 0:
            continue
        if "turret" in name.lower():
            continue
        bucket, label = classify_spawn_group(name, "ship")
        if bucket == SPAWN_UNKNOWN:
            fallback = _wrapper_hostile_fallback(sg)
            if fallback is not None:
                bucket, label = fallback
        add_spawn(breakdown, bucket, label, total)
    for ng in element.findall(".//SpawnDescription_NPC_Group"):
        if within_excluded_subtree(ng, element, exclude_within):
            continue
        name = ng.get("Name", "")
        auto_settings = ng.findall(".//autoSpawnSettings")
        total_npcs = 0
        for auto in auto_settings:
            max_spawns = auto.get("maxSpawns", "0")
            if max_spawns != "-1":
                total_npcs += max(_spawn_count(max_spawns, name, "maxSpawns"), 0)
            else:
                max_concurrent = auto.get("maxConcurrentSpawns", "0")
                if max_concurrent != "-1":
                    total_npcs += max(
                        _spawn_count(max_concurrent, name, "maxConcurrentSpawns"), 0
                    )
        if total_npcs <= 0:
            m = re.search(r"x\s*(\d+)", name)
            if m:
                total_npcs = int(m.group(1))
        if total_npcs <= 0:
            continue
        bucket, label = classify_spawn_group(name, "npc")
        if bucket == SPAWN_UNKNOWN:
            fallback = _wrapper_hostile_fallback(ng)
            if fallback is not None:
                bucket, label = fallback
        add_spawn(breakdown, bucket, label, total_npcs)
    return breakdown


# ── Formatting ─────────────────────────────────────────────────────────────────

def format_spawn_lines(breakdown: SpawnBreakdown) -> list[str]:
    lines: list[str] = []
    for bucket, header in _SPAWN_BUCKET_HEADERS.items():
        items = breakdown.get(bucket) or {}
        if not items:
            continue
        parts = [f"{lbl} x{cnt}" for lbl, cnt in sorted(items.items())]
        lines.append(f"<EM4>{header}:</EM4> {', '.join(parts)}")
    return lines


def merge_spawn_breakdowns_max(into: SpawnBreakdown, src: SpawnBreakdown) -> None:
    for bucket, items in src.items():
        target = into.setdefault(bucket, {})
        for label, count in items.items():
            if count > target.get(label, 0):
                target[label] = count


# ── Turret extraction ──────────────────────────────────────────────────────────

def extract_turret_info(
    root: ET.Element,
    exclude_within: str | tuple[str, ...] | None = None,
) -> str | None:
    turret_count = 0
    for sg in root.findall(".//SpawnDescription_ShipGroup"):
        if within_excluded_subtree(sg, root, exclude_within):
            continue
        name = sg.get("Name", "").lower()
        if "turret" not in name:
            continue
        ships = sg.findall(".//SpawnDescription_Ship")
        turret_count += sum(
            _spawn_count(s.get("concurrentAmount", "0"), name, "concurrentAmount")
            for s in ships
        )
    explicit_hostility: bool | None = None
    for prop in root.findall(".//MissionProperty"):
        if within_excluded_subtree(prop, root, exclude_within):
            continue
        if prop.get("missionVariableName") == "OverrideTurretHosility_BP":
            val_el = prop.find(".//MissionPropertyValue_Boolean")
            if val_el is not None:
                explicit_hostility = val_el.get("value") == "1"
            break
    if turret_count == 0 and explicit_hostility is None:
        return None
    count_str = str(turret_count) if turret_count > 0 else _TURRET_LABELS["present"]
    if explicit_hostility is False:
        return f"{count_str} ({_TURRET_LABELS['friendly']})"
    return f"{count_str} ({_TURRET_LABELS['hostile']})"
