"""Spawn classification system for mission enhancement data.

Categorises spawn groups (ships / NPCs) into hostile / friendly / objective
buckets based on a curated keyword table, then aggregates and formats counts.
"""

import re

from lxml import etree as ET

# ── Spawn bucket constants ─────────────────────────────────────────────────────

SPAWN_HOSTILE = "hostile"
SPAWN_FRIENDLY = "friendly"
SPAWN_OBJECTIVE = "objective"
SPAWN_UNKNOWN = "unknown"

# ── Keyword classification table ───────────────────────────────────────────────
# Each entry: (substring, kind_filter | None, bucket, display_label)

_SPAWN_KEYWORD_TABLE: tuple[tuple[str, str | None, str, str], ...] = (
    ("shiptodefend",     "ship", SPAWN_FRIENDLY,  "Ships to Defend"),
    ("ship to defend",   "ship", SPAWN_FRIENDLY,  "Ships to Defend"),
    ("escortship",       "ship", SPAWN_FRIENDLY,  "Escort Wings"),
    ("escort ship",      "ship", SPAWN_FRIENDLY,  "Escort Wings"),
    ("salvageable",      "ship", SPAWN_FRIENDLY,  "Salvageable Ships"),
    ("recipientship",    "ship", SPAWN_FRIENDLY,  "Recipient"),
    ("recipient",        "ship", SPAWN_FRIENDLY,  "Recipient"),
    ("friendlyship",     "ship", SPAWN_FRIENDLY,  "Friendlies"),
    ("interdiction",     "ship", SPAWN_HOSTILE,   "Interdiction Ships"),
    ("acepilotship",     "ship", SPAWN_HOSTILE,   "Ace Pilots"),
    ("acepilot",         "ship", SPAWN_HOSTILE,   "Ace Pilots"),
    ("ace pilot",        "ship", SPAWN_HOSTILE,   "Ace Pilots"),
    ("heist",            "ship", SPAWN_HOSTILE,   "Heist Target"),
    ("security ships",   "ship", SPAWN_HOSTILE,   "Security Forces"),
    ("security_ships",   "ship", SPAWN_HOSTILE,   "Security Forces"),
    ("initialenemies",   "ship", SPAWN_HOSTILE,   "Hostile Wave"),
    ("pirate",           None,   SPAWN_HOSTILE,   "Pirates"),
    ("bandit",           None,   SPAWN_HOSTILE,   "Bandits"),
    ("xeno",             "ship", SPAWN_HOSTILE,   "Xeno Threat"),
    ("vulture",          "ship", SPAWN_HOSTILE,   "Xeno Threat"),
    ("ninetails",        None,   SPAWN_HOSTILE,   "Nine Tails"),
    ("nine tails",       None,   SPAWN_HOSTILE,   "Nine Tails"),
    ("nine_tails",       None,   SPAWN_HOSTILE,   "Nine Tails"),
    ("mauler",           "ship", SPAWN_HOSTILE,   "Maulers"),
    ("polaris",          "ship", SPAWN_HOSTILE,   "Polaris"),
    ("prospector",       "ship", SPAWN_HOSTILE,   "Prospectors"),
    ("kopion",           None,   SPAWN_HOSTILE,   "Kopions"),
    ("private security", "npc",  SPAWN_HOSTILE,   "Private Security"),
    ("privatesecurity",  "npc",  SPAWN_HOSTILE,   "Private Security"),
    ("privsec",          "npc",  SPAWN_HOSTILE,   "Private Security"),
    ("civilian",         None,   SPAWN_FRIENDLY,  "Civilians"),
    ("civillian",        None,   SPAWN_FRIENDLY,  "Civilians"),
    ("civs",             "npc",  SPAWN_FRIENDLY,  "Civilians"),
    ("civ",              "npc",  SPAWN_FRIENDLY,  "Civilians"),
    ("hostage",          "npc",  SPAWN_FRIENDLY,  "Hostages"),
    ("probe ",           "ship", SPAWN_OBJECTIVE, "Probe"),
    ("probe1",           "ship", SPAWN_OBJECTIVE, "Probe"),
    ("probe2",           "ship", SPAWN_OBJECTIVE, "Probe"),
    ("probe3",           "ship", SPAWN_OBJECTIVE, "Probe"),
    ("allies",           "ship", SPAWN_HOSTILE,   "Hostile Allies"),
    ("ally",             "ship", SPAWN_HOSTILE,   "Hostile Allies"),
    ("boss",             "npc",  SPAWN_HOSTILE,   "Boss"),
    ("backup",           "npc",  SPAWN_HOSTILE,   "Backup"),
    ("juggernaut",       None,   SPAWN_HOSTILE,   "Juggernauts"),
    ("sniper",           "npc",  SPAWN_HOSTILE,   "Snipers"),
    ("cqc",              "npc",  SPAWN_HOSTILE,   "CQC"),
    ("soldier",          "npc",  SPAWN_HOSTILE,   "Soldiers"),
    ("techie",           "npc",  SPAWN_HOSTILE,   "Technicians"),
    ("techi",            "npc",  SPAWN_HOSTILE,   "Technicians"),
    ("tech",             "npc",  SPAWN_HOSTILE,   "Technicians"),
    ("captain",          "npc",  SPAWN_HOSTILE,   "Captain"),
    ("sentry",           "npc",  SPAWN_HOSTILE,   "Sentries"),
    ("guard",            "npc",  SPAWN_HOSTILE,   "Guards"),
    ("grunt",            "npc",  SPAWN_HOSTILE,   "Grunts"),
    ("attacker",         "npc",  SPAWN_HOSTILE,   "Attackers"),
    ("target",           None,   SPAWN_HOSTILE,   "Targets"),
    ("reinforcement",    None,   SPAWN_HOSTILE,   "Reinforcements"),
    ("reinforcments",    None,   SPAWN_HOSTILE,   "Reinforcements"),
    ("enemy",            None,   SPAWN_HOSTILE,   "Hostiles"),
    ("enemies",          None,   SPAWN_HOSTILE,   "Hostiles"),
    ("hostile",          None,   SPAWN_HOSTILE,   "Hostiles"),
    ("defender",         None,   SPAWN_HOSTILE,   "Defenders"),
    ("wave",             "ship", SPAWN_HOSTILE,   "Hostile Wave"),
    ("level ",           "npc",  SPAWN_HOSTILE,   "Hostiles"),
    ("lightspawn",       "npc",  SPAWN_HOSTILE,   "Hostiles"),
    ("mediumspawn",      "npc",  SPAWN_HOSTILE,   "Hostiles"),
    ("heavyspawn",       "npc",  SPAWN_HOSTILE,   "Hostiles"),
    ("basic",            "npc",  SPAWN_HOSTILE,   "Hostiles"),
    ("easy",             "npc",  SPAWN_HOSTILE,   "Hostiles"),
    ("medium",           "npc",  SPAWN_HOSTILE,   "Hostiles"),
    ("hard",             "npc",  SPAWN_HOSTILE,   "Hostiles"),
    ("exterior",         "npc",  SPAWN_HOSTILE,   "Hostiles"),
    ("defence",          "npc",  SPAWN_HOSTILE,   "Hostiles"),
    ("building",         "npc",  SPAWN_HOSTILE,   "Hostiles"),
    ("spawncloset",      "npc",  SPAWN_HOSTILE,   "Hostiles"),
    ("escort",           None,   SPAWN_FRIENDLY,  "Escorts"),
    ("friendly",         None,   SPAWN_FRIENDLY,  "Friendlies"),
    ("protect",          None,   SPAWN_FRIENDLY,  "Protected"),
)

_WRAPPER_HOSTILE_FALLBACK: tuple[tuple[str, str], ...] = (
    ("hostileshipspawn",   "Hostiles"),
    ("hostilespawn",       "Hostiles"),
    ("targetspawn",        "Targets"),
    ("eliminate",          "Hostiles"),
    ("boss",               "Boss"),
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
    return SPAWN_UNKNOWN, "Unknown"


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


def extract_spawn_counts(element: ET.Element) -> SpawnBreakdown:
    breakdown = empty_spawn_breakdown()
    for sg in element.findall(".//SpawnDescription_ShipGroup"):
        name = sg.get("Name", "")
        ships = sg.findall(".//SpawnDescription_Ship")
        total = sum(int(s.get("concurrentAmount", "0")) for s in ships)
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
        name = ng.get("Name", "")
        auto_settings = ng.findall(".//autoSpawnSettings")
        total_npcs = 0
        for auto in auto_settings:
            max_spawns = auto.get("maxSpawns", "0")
            if max_spawns != "-1":
                total_npcs += max(int(max_spawns), 0)
            else:
                max_concurrent = auto.get("maxConcurrentSpawns", "0")
                if max_concurrent != "-1":
                    total_npcs += max(int(max_concurrent), 0)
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
    for bucket, header in (
        (SPAWN_HOSTILE,   "Hostiles"),
        (SPAWN_FRIENDLY,  "Friendlies"),
        (SPAWN_OBJECTIVE, "Objectives"),
    ):
        items = breakdown.get(bucket) or {}
        if not items:
            continue
        parts = [f"{lbl} x{cnt}" for lbl, cnt in sorted(items.items())]
        lines.append(f"<EM4>{header}:</EM4> {', '.join(parts)}")
    unknown = breakdown.get(SPAWN_UNKNOWN) or {}
    unknown_total = sum(unknown.values())
    if unknown_total > 0:
        lines.append(f"<EM4>Unknown:</EM4> {unknown_total}")
    return lines


def merge_spawn_breakdowns_max(into: SpawnBreakdown, src: SpawnBreakdown) -> None:
    for bucket, items in src.items():
        target = into.setdefault(bucket, {})
        for label, count in items.items():
            if count > target.get(label, 0):
                target[label] = count


# ── Turret extraction ──────────────────────────────────────────────────────────

def extract_turret_info(root: ET.Element) -> str | None:
    turret_count = 0
    for sg in root.findall(".//SpawnDescription_ShipGroup"):
        name = sg.get("Name", "").lower()
        if "turret" not in name:
            continue
        ships = sg.findall(".//SpawnDescription_Ship")
        turret_count += sum(int(s.get("concurrentAmount", "0")) for s in ships)
    explicit_hostility: bool | None = None
    for prop in root.findall(".//MissionProperty"):
        if prop.get("missionVariableName") == "OverrideTurretHosility_BP":
            val_el = prop.find(".//MissionPropertyValue_Boolean")
            if val_el is not None:
                explicit_hostility = val_el.get("value") == "1"
            break
    if turret_count == 0 and explicit_hostility is None:
        return None
    count_str = str(turret_count) if turret_count > 0 else "present"
    if explicit_hostility is False:
        return f"{count_str} (friendly)"
    return f"{count_str} (hostile)"
