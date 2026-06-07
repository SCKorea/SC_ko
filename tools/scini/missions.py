"""Mission reward enhancements for global.ini output.

Adapted from external/smart-citizen/scripts/generate_enhancements_ini.py.
Produces a plain dict of {loc_key: augmented_text} patches that
``parser.write_file_for_game`` applies via its ``bp`` parameter.

All logic is self-contained — no imports from smart-citizen.
"""
import logging
import pickle
import re
from collections import defaultdict
from pathlib import Path

from lxml import etree as ET

logger = logging.getLogger(__name__)
logging.basicConfig(
    format='%(asctime)s %(levelname)-8s [%(filename)s:%(lineno)d] %(message)s',
    datefmt='%Y-%m-%dT%H:%M:%S',
    level=logging.DEBUG, filename="missions_py.log", filemode="w")

# ── Path helpers ───────────────────────────────────────────────────────────────

ENHANCEMENT_SEPARATOR = "\\n\\n--- STATS ---\\n"
# MISSION_SEPARATOR = "\\n\\n<EM3>임무 세부내용</EM3>\\n"
MISSION_SEPARATOR = "\\n\\n"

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

# ── Lookup cache versioning ────────────────────────────────────────────────────

_LOOKUP_VERSIONS: dict[str, str] = {
    "blueprint_pools": "v12",
    "scitem_lookups": "v9",
    "standings": "v2",
}


def _dataforge_cache_key(forge_dir: Path) -> str:
    """Return a cache key derived from the version-named directory.

    The directory name is the build version label (e.g. sc-alpha-4.0.2_1234567),
    so a simple directory-exists check serves as both freshness and identity.
    """
    if forge_dir.exists():
        return forge_dir.name
    return "unknown"


def _cached_lookup(forge_dir: Path, name: str, builder, extra_key: str = ""):
    """Memoize *builder* output to cache/dataforge/.lookups/{name}.pkl."""
    cache_dir = forge_dir / ".lookups"
    cache_file = cache_dir / f"{name}.pkl"
    builder_version = _LOOKUP_VERSIONS.get(name, "v1")
    key = f"{builder_version}:{_dataforge_cache_key(forge_dir)}"
    if extra_key:
        key = f"{key}:{extra_key}"

    if cache_file.exists():
        try:
            with cache_file.open("rb") as f:
                stored_key, value = pickle.load(f)
            if stored_key == key:
                logger.info(f"Lookup cache hit: {name} ({builder_version})")
                return value
            else:
                logger.info(
                    f"Lookup cache invalidated: {name} "
                    f"(stored={stored_key!r}, expected={key!r})"
                )
        except (pickle.PickleError, OSError, EOFError, ValueError):
            pass

    value = builder()
    try:
        cache_dir.mkdir(parents=True, exist_ok=True)
        with cache_file.open("wb") as f:
            pickle.dump((key, value), f, protocol=pickle.HIGHEST_PROTOCOL)
    except (pickle.PickleError, OSError) as e:
        logger.debug(f"Could not write lookup cache {name}: {e}")
    return value


def _build_xml_path_index(records_dir: Path) -> dict[str, list[str]]:
    """Single-pass walk of records_dir → {rel_posix_subdir: [sorted_abs_path_str, ...]}."""
    idx: dict[str, list[str]] = defaultdict(list)
    for xml_file in records_dir.rglob("*.xml"):
        key = xml_file.parent.relative_to(records_dir).as_posix()
        idx[key].append(str(xml_file))
    return {k: sorted(v) for k, v in idx.items()}


def _index_rglob(xml_path_index: dict, entity_dir: Path, records_dir: Path) -> list[Path]:
    """Return all XML paths under entity_dir using the pre-built index."""
    prefix = entity_dir.relative_to(records_dir).as_posix()
    result: list[Path] = []
    for key, paths in xml_path_index.items():
        if key == prefix or key.startswith(prefix + "/"):
            result.extend(Path(p) for p in paths)
    return result


# ── Generic XML helpers ────────────────────────────────────────────────────────

def _find(root: ET.Element, tag: str) -> ET.Element | None:
    return root.find(f".//{tag}")


def _attr(root: ET.Element, tag: str, attr: str, default=None):
    el = _find(root, tag)
    if el is None:
        return default
    return el.get(attr, default)


def _is_sentinel_loc_ref(ref: str) -> bool:
    """Return True if *ref* is a CIG sentinel '@…' value that carries no real loc key."""
    return ref in ("@_", "@PU_", "@PU_ADMIN", "@PU_ADMIN1",
                   "@Placeholder", "@PlaceholderB",
                   "@LOC_PLACEHOLDER", "@LOC_EMPTY", "@LOC_UNINITIALIZED",
                   "@Test", "@Test1", "@test", "@Test_mission_desc",
                   "@default", "@Default", "@DEFAULT",
                   "@UI_YES", "@UI_NO", "@none", "@None", "@NONE",
                   "@null", "@Null", "@NULL", "@empty", "@Empty", "@EMPTY",
                   "@na", "@NA", "@n_a", "@N_A")


def _loc_key(root: ET.Element) -> str | None:
    """Return the localization key stored in a Localization child element.

    CIG uses two patterns:
    1. ``<Localization Name=\"@...\" Description=\"@...\" />`` (scitem entities)
    2. ``<localizationParams __ref=\"@...\" />``  (legacy, now absent)

    Strategy: try Localization/Description first (the common pattern for
    component descriptions with Size:/Grade:/Class: info), then
    Localization/Name, then fall back to the legacy pattern.
    """
    # Primary pattern: <Localization Description="@..." .../>
    for loc in root.findall(".//Localization"):
        desc = loc.get("Description", "")
        if desc.startswith("@") and not _is_sentinel_loc_ref(desc):
            return desc.lstrip("@")

    # Fallback 1: <Localization Name="@..." .../>
    for loc in root.findall(".//Localization"):
        name = loc.get("Name", "")
        if name.startswith("@") and not _is_sentinel_loc_ref(name):
            return name.lstrip("@")

    # Fallback 2: legacy <localizationParams __ref="@..." />
    loc = root.find(".//localizationParams")
    if loc is not None:
        ref = loc.get("__ref")
        if ref and ref.startswith("@") and not _is_sentinel_loc_ref(ref):
            return ref.lstrip("@")
    return None


def _loc_name_key(root: ET.Element) -> str | None:
    """Return the display-name localization key from a Localization child.

    CIG's scitem layout:
      <Localization Name=\"@item_...\" ShortName=\"@...\" Description=\"@...\" />
    """
    for loc in root.findall(".//Localization"):
        name = loc.get("Name", "")
        if name.startswith("@") and not _is_sentinel_loc_ref(name):
            return name.lstrip("@")

    # Legacy fallback
    loc = root.find(".//localizationParams")
    if loc is not None:
        name = loc.get("Name")
        if name and name.startswith("@") and not _is_sentinel_loc_ref(name):
            return name.lstrip("@")
    return None


def _humanize_key(key: str) -> str:
    """Best-effort fallback: `Eckhart_Nyx_DefendShip` -> `Eckhart Nyx DefendShip`."""
    return key.replace("_", " ").strip()


def _synthesize_description(root: ET.Element, xml_file: Path, key: str) -> str:
    """Synthesize a human-readable description from XML attributes for keys
    missing from base.ini."""
    name = root.get("displayName") or root.get("name") or root.get("Name")
    if name and name.startswith("@"):
        name = None
    if not name:
        name = _humanize_key(xml_file.stem)
    cls = _attr(root, "SEntityComponentDefaultLoadoutParams", "itemType")
    if cls:
        return f"{name} ({cls})"
    return name or key


def append_enhancements(existing_value: str, enhancements_block: str,
                        separator: str = ENHANCEMENT_SEPARATOR) -> str:
    if existing_value is None:
        existing_value = ""
    if not enhancements_block:
        return existing_value
    for marker in ("\\n\\n--- STATS ---", "\\n\\n<EM3>STATS</EM3>",
                   "\\n\\n<EM3>임무 세부내용</EM3>",
                   "\\n\\n<EM3>== Stats ==</EM3>", "\\n\\n<EM3>== 임무 세부내용 ==</EM3>",
                   "\\n\\n== Stats ==", "\\n\\n== 임무 세부내용 =="):
        if marker in existing_value:
            existing_value = existing_value[:existing_value.index(marker)]
            break
    return existing_value + separator + enhancements_block


# ── Component name tagger (needed by build_scitem_lookups) ─────────────────────

# CIG entity classes we tag with [CLASS-Sx-grade]
_COMPONENT_CLASSES = {
    "Cooler":        "COOL",
    "Shield":        "SHLD",
    "PowerPlant":    "POWR",
    "QuantumDrive":  "QDRV",
    "QuantumDrive":  "QDRV",
    "Radar":         "RADR",
    "MissileLauncher":"MSL",
    "WeaponDefensive":"SHLD",
    "FuelTank":      "FUEL",
    "FuelIntake":    "INTK",
    "WeaponGun":     "GUN",
    "Turret":        "TRT",
    "TurretBase":    "TRT",
    "MiningLaser":   "MIN",
    "SalvageLaser":  "SALV",
    "BombRack":      "BOMB",
    "Bomb":          "BOMB",
    "EMP":           "EMP",
    "TractorBeam":   "TRAC",
    "Seat":          "SEAT",
    "Bed":           "BED",
    "Scanner":       "SCAN",
    "SelfDestruct":  "SD",
}

_SIZE_ABBREV = {
    "0": "S0", "1": "S1", "2": "S2", "3": "S3", "4": "S4",
    "5": "S5", "6": "S6", "7": "S7", "8": "S8", "9": "S9",
}
_GRADE_ABBREV = {"A": "A", "B": "B", "C": "C", "D": "D"}
_SIZE_RE = re.compile(r"Size:\s*(\d+)")
_GRADE_RE = re.compile(r"Grade:\s*([A-Da-d])")
_CLASS_RE = re.compile(r"Class:\s*(\w+)")
_ITEM_TYPE_RE = re.compile(r"Item Type:\s*(\w+)")


def _component_name_tag(desc_value: str, _root: ET.Element | None = None,
                         _config=None, component_type: str = "") -> str | None:
    """Parse CIG's structured 'Size:/Grade:/Class:' fields and return '[CLS-Sx-G]'.

    Falls back to Item Type: when Class: is absent (mining heads, salvage tools).
    """
    size_m = _SIZE_RE.search(desc_value)
    grade_m = _GRADE_RE.search(desc_value)
    cls_m = _CLASS_RE.search(desc_value)

    size = _SIZE_ABBREV.get(size_m.group(1)) if size_m else ""
    grade = _GRADE_ABBREV.get(grade_m.group(1).upper()) if grade_m else ""

    cls_raw = cls_m.group(1) if cls_m else ""
    if not cls_raw and component_type:
        cls_raw = component_type
    cls_short = _COMPONENT_CLASSES.get(cls_raw, cls_raw.upper()[:6]) if cls_raw else ""

    if not size and not grade and not cls_short:
        if component_type:
            # mining/salvage tags: try Item Type: +
            # fallback: use component_type as class
            item_m = _ITEM_TYPE_RE.search(desc_value)
            if item_m:
                cls_short = _COMPONENT_CLASSES.get(item_m.group(1), item_m.group(1).upper()[:6])
            if not cls_short:
                cls_short = _COMPONENT_CLASSES.get(component_type, component_type.upper()[:6])
            if cls_short:
                return f"[{cls_short}-{size or 'S?'}-{grade or '?'}]"
        return None

    parts = [p for p in [cls_short, size, grade] if p]
    return f"[{'-'.join(parts)}]"


# ── Mission helper functions ───────────────────────────────────────────────────

def _mission_loc_key(root: ET.Element) -> str | None:
    desc = root.get("description", "")
    if desc.startswith("@") and not _is_sentinel_loc_ref(desc):
        return desc.lstrip("@")
    return None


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


def _classify_mission_engagement(loc_key: str | None) -> str:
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


def _parse_difficulty_rating(value: str) -> int:
    if not value:
        return 0
    parts = value.rsplit("_", 1)
    if len(parts) == 2 and parts[1].isdigit():
        return int(parts[1])
    return 0


def _extract_difficulty(element: ET.Element) -> str:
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


def _extract_mission_xp(root: ET.Element, reputation_lookup: dict[str, int] | None = None) -> int:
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


def _extract_mission_flags(root: ET.Element) -> list[str]:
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


def _rep_reward_line(field_name: str, amount_str: str, rep_xp_label: str) -> str:
    if field_name and field_name != rep_xp_label:
        return f"<EM4>{field_name}:</EM4> {amount_str} {rep_xp_label}"
    return f"<EM4>{rep_xp_label}:</EM4> {amount_str}"


# ── Spawn classification ───────────────────────────────────────────────────────

SPAWN_HOSTILE = "hostile"
SPAWN_FRIENDLY = "friendly"
SPAWN_OBJECTIVE = "objective"
SPAWN_UNKNOWN = "unknown"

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


SpawnBreakdown = dict[str, dict[str, int]]


def _empty_spawn_breakdown() -> SpawnBreakdown:
    return {
        SPAWN_HOSTILE: {},
        SPAWN_FRIENDLY: {},
        SPAWN_OBJECTIVE: {},
        SPAWN_UNKNOWN: {},
    }


def _add_spawn(breakdown: SpawnBreakdown, bucket: str, label: str, count: int) -> None:
    if count <= 0:
        return
    breakdown[bucket][label] = breakdown[bucket].get(label, 0) + count


def _extract_spawn_counts(element: ET.Element) -> SpawnBreakdown:
    breakdown = _empty_spawn_breakdown()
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
        _add_spawn(breakdown, bucket, label, total)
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
        _add_spawn(breakdown, bucket, label, total_npcs)
    return breakdown


def _format_spawn_lines(breakdown: SpawnBreakdown) -> list[str]:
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


def _merge_spawn_breakdowns_max(into: SpawnBreakdown, src: SpawnBreakdown) -> None:
    for bucket, items in src.items():
        target = into.setdefault(bucket, {})
        for label, count in items.items():
            if count > target.get(label, 0):
                target[label] = count


def _extract_turret_info(root: ET.Element) -> str | None:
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
            loc_key = _mission_loc_key(root) or _loc_key(root)
            lines.append(f"<EM4>Engagement Type:</EM4> {_classify_mission_engagement(loc_key)}")
        if _show("mission_type"):
            flags = _extract_mission_flags(root)
            lines.append(f"<EM4>Mission Type:</EM4> {', '.join(flags) if flags else 'Standard'}")
        if _show("difficulty"):
            difficulty = _extract_difficulty(root)
            if difficulty:
                lines.append(f"<EM4>Difficulty (1-7):</EM4> {difficulty}")
        if _show("reputation"):
            total_rep_xp = _extract_mission_xp(root, reputation_lookup)
            if total_rep_xp > 0:
                lines.append(f"<EM4>{rep_xp_label}:</EM4> +{total_rep_xp:,}")
        if _show("spawns"):
            lines.extend(_format_spawn_lines(_extract_spawn_counts(root)))
        if _show("turrets"):
            turret_info = _extract_turret_info(root)
            if turret_info:
                lines.append(f"<EM4>Turrets:</EM4> {turret_info}")
    except Exception:
        pass
    return "\\n".join(lines) if lines else ""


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
                        if display_name.startswith("@") and not _is_sentinel_loc_ref(display_name):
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


# ── Contract generator scanner ─────────────────────────────────────────────────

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


def _variant_label_short(debug_name: str) -> str:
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
            logger.debug(f"Stripped prefix '{prefix}' from debugName '{debug_name}' to '{tail.split("_", 1)[0]}'")
            return tail.split("_", 1)[0]
    logger.debug(f"No known prefix stripped from debugName '{debug_name}' to '{debug_name.rsplit("_", 1)[-1]}', using fallback")
    return debug_name.rsplit("_", 1)[-1]


def scan_contract_generators(
    contractgen_dir: Path,
    reputation_lookup: dict[str, int],
    blueprint_pools: dict[str, dict],
    entity_names: dict[str, str],
    xml_path_index: dict | None = None,
    records_dir: Path | None = None,
    pool_names: dict[str, str] | None = None,
    standings_lookup: dict[str, str] | None = None,
) -> tuple:
    """Scan contract generators → (missions_dict, mission_blueprints, bp_chance, items)."""
    if not contractgen_dir.exists():
        return {}, {}, {}, {}

    pool_names = pool_names or {}
    standings_lookup = standings_lookup or {}
    templates_dir = contractgen_dir.parent / "contracttemplates"
    template_lookup = _build_template_lookup(templates_dir)

    xml_files = (
        _index_rglob(xml_path_index, contractgen_dir, records_dir)
        if xml_path_index is not None and records_dir is not None
        else contractgen_dir.rglob("*.xml")
    )

    missions: dict[str, list[tuple]] = {}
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
    """Process one CareerContract or Contract element into the mission dicts."""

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
    for sys_name in _SYSTEM_NAME:
        if sys_name.lower() in dn_lower:
            system_name = _SYSTEM_NAME[sys_name]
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

    # Difficulty
    difficulty = _extract_difficulty(contract)

    # Spawns
    spawns = _extract_spawn_counts(contract)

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

    # Flags
    flags: list[str] = []
    if contract.get("linkedMission", ""):
        flags.append("Chain")
    if contract.get("tutorial") == "1":
        flags.append("Starter")
    # Detect starter missions via missing minStanding requirement
    # or "Intro" in the contract's debug name.
    contract_debug = contract.get("debugName", "")
    if "Intro" in contract_debug or "intro" in contract_debug:
        if "Starter" not in flags:
            flags.append("Starter")
    if contract.get("onceOnly") == "1":
        flags.append("Unique")
    if not flags:
        flags.append("Standard")

    variant = (
        system_name, success_xp, failure_xp, desc_key,
        flags, spawns, difficulty, has_bp, bp_chance,
        bp_variant_name, rank_name,
    )
    missions.setdefault(title_key, []).append(variant)

    # Sub-contracts inherit most data from the parent but override
    # title/desc keys (e.g. bounty chains with per-target sub-contracts).
    for sub in contract.findall(".//subContracts/SubContract"):
        sub_title_el = sub.find(".//ContractStringParam[@param='Title']")
        sub_desc_el = sub.find(".//ContractStringParam[@param='Description']")
        sub_title = sub_title_el.get("value", "").lstrip("@") if sub_title_el is not None else ""
        sub_desc = sub_desc_el.get("value", "").lstrip("@") if sub_desc_el is not None else ""
        if not sub_title or _is_sentinel_loc_ref("@" + sub_title):
            continue
        if _is_sentinel_loc_ref("@" + sub_desc):
            sub_desc = ""
        if sub_title not in missions:
            missions[sub_title] = []
        missions[sub_title].append(variant)
        if sub_desc:
            last_v = missions[sub_title][-1]
            missions[sub_title][-1] = (
                last_v[0], last_v[1], last_v[2], sub_desc,
                last_v[4], last_v[5], last_v[6], last_v[7],
                last_v[8], last_v[9], last_v[10],
            )


# ── build_scitem_lookups ───────────────────────────────────────────────────────

def build_scitem_lookups(
    scitem_dir: Path,
    loc: dict[str, str],
    xml_path_index: dict | None = None,
    records_dir: Path | None = None,
    tag_config=None,
) -> tuple:
    """Build (mag_lookup, entity_names, entity_names_by_filename, entity_name_tags)."""
    mag_lookup: dict[str, tuple[str, str]] = {}
    entity_names: dict[str, str] = {}
    entity_names_by_filename: dict[str, str] = {}
    entity_name_tags: dict[str, str] = {}

    if not scitem_dir.exists():
        return mag_lookup, entity_names, entity_names_by_filename, entity_name_tags

    xml_files = (
        _index_rglob(xml_path_index, scitem_dir, records_dir)
        if xml_path_index is not None and records_dir is not None
        else scitem_dir.rglob("*.xml")
    )

    for xml_file in xml_files:
        try:
            root = ET.parse(xml_file).getroot()
        except ET.ParseError:
            continue

        ref = root.get("__ref")
        if not ref:
            continue

        # Name
        name_key = _loc_name_key(root)
        if name_key and name_key in loc:
            display_name = loc[name_key]
            # logger.debug(f"Found name for {ref} via name key: {name_key} → {display_name}")
        else:
            # logger.debug(f"Not Found name for {ref} via name key: {name_key}, trying displayName attribute")
            display_name = root.get("displayName", "")
            if display_name.startswith("@") and not _is_sentinel_loc_ref(display_name):
                ref_key = display_name.lstrip("@")
                logger.debug(f"{display_name} has with '@': {ref_key}")
                display_name = loc.get(ref_key, "")
            elif display_name.startswith("@"):
                # logger.debug(f"Skipping sentinel displayName for {ref}: {display_name}")
                display_name = ""

        if not display_name:
            display_name = _humanize_key(xml_file.stem)
            # logger.debug(f"No displayName for {ref}, using humanized filename: {display_name}")

        entity_names[ref] = display_name
        entity_names_by_filename[xml_file.stem] = display_name

        # Magazine lookup
        mag_ref = root.get("ammoContainerRecord", "")
        if mag_ref:
            mag_key = _loc_key(root)
            mag_name = loc.get(mag_key, "") if mag_key else ""
            mag_lookup[ref] = (mag_ref, mag_name)

        # Component name tag
        if xml_file.parts and "fps_weapons" in xml_file.parts:
            continue
        desc_key = _loc_key(root)
        if desc_key and desc_key in loc:
            tag = _component_name_tag(loc[desc_key], root, _config=tag_config)
            if tag:
                entity_name_tags[ref] = tag

    return mag_lookup, entity_names, entity_names_by_filename, entity_name_tags


# ── scan_entity_dir ────────────────────────────────────────────────────────────

def scan_entity_dir(
    entity_dir: Path,
    enhancement_fn,
    ammo_lookup: dict | None = None,
    loc: dict | None = None,
    loc_key_fn=None,
    separator: str = MISSION_SEPARATOR,
    capture_all: bool = False,
    xml_path_index: dict | None = None,
    records_dir: Path | None = None,
) -> dict[str, str]:
    if loc_key_fn is None:
        loc_key_fn = _loc_key
    out: dict[str, str] = {}
    matched = missed = skipped = discovered = 0

    xml_files = (
        _index_rglob(xml_path_index, entity_dir, records_dir)
        if xml_path_index is not None and records_dir is not None
        else entity_dir.rglob("*.xml")
    )
    for xml_file in xml_files:
        try:
            root = ET.parse(xml_file).getroot()
        except ET.ParseError:
            continue

        key = loc_key_fn(root)
        if not key:
            skipped += 1
            continue

        base_value = (loc or {}).get(key)
        # ,P placeholder keys: only proceed if there's actual text available
        if key.endswith(',P') and base_value is None:
            skipped += 1
            continue
        is_discovered = base_value is None
        if is_discovered:
            base_value = _synthesize_description(root, xml_file, key)
            discovered += 1

        try:
            if ammo_lookup is not None:
                enhancements_block = enhancement_fn(root, ammo_lookup)
            else:
                enhancements_block = enhancement_fn(root)
        except Exception:
            continue

        if enhancements_block:
            out[key] = append_enhancements(base_value, enhancements_block, separator)
            matched += 1
        else:
            missed += 1

    logger.info(
        f"{entity_dir.name}: {matched} matched, {discovered} discovered, "
        f"{missed} no enhancements, {skipped} no loc key"
    )
    return out


# ── Top-level entry point ──────────────────────────────────────────────────────

def build_mission_rewards(dataforge_dir: Path, base_ini: dict) -> dict:
    """Return {loc_key: augmented_text} patches for mission titles and descriptions.

    Reads DataForge entity XMLs from *dataforge_dir*/raw/libs/foundry/records/.
    *base_ini* is the flat English source dict (key → text).
    """
    _mdf = ["blueprint_tag", "reputation", "blueprints"]
    # _mdf = ["blueprint_tag", "engagement_type", "mission_type", "difficulty", "spawns", "turrets", "reputation", "blueprints"]

    records = dataforge_dir / "libs" / "foundry" / "records"
    if not records.exists():
        raise FileNotFoundError(
            f"DataForge records not found at {records}. "
            f"Run get_datacore() first."
        )

    # ── XML path index ─────────────────────────────────────────────────────
    print("Building XML path index...")
    xml_path_index = _cached_lookup(
        dataforge_dir, "xml_path_index",
        lambda: _build_xml_path_index(records),
    )
    print(f"  {sum(len(v) for v in xml_path_index.values()):,} files across "
          f"{len(xml_path_index):,} dirs")

    # ── scitem lookups ─────────────────────────────────────────────────────
    print("Building scitem lookups...")
    mag_lookup, entity_names, entity_names_by_filename, entity_name_tags = \
        _cached_lookup(
            dataforge_dir, "scitem_lookups",
            lambda: build_scitem_lookups(
                records / "entities" / "scitem", base_ini,
                xml_path_index=xml_path_index, records_dir=records,
                tag_config=None,
            ),
        )
    print(f"  Entity names: {len(entity_names)}, "
          f"filename fallback: {len(entity_names_by_filename)}, "
          f"name-tags: {len(entity_name_tags)}")

    # ── Reputation lookup ──────────────────────────────────────────────────
    print("Building reputation lookup...")
    rep_rewards_dir = records / "reputation" / "rewards" / "missionrewards_reputation"

    def _build_reputation() -> dict[str, int]:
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

    reputation_lookup = _cached_lookup(
        dataforge_dir, "reputation", _build_reputation,
    )
    print(f"  {len(reputation_lookup)} reputation reward definitions")

    # ── Standings lookup ───────────────────────────────────────────────────
    print("Building standings lookup...")
    standings_dir = records / "reputation" / "standings"

    def _build_standings() -> dict[str, str]:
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

    standings_lookup = _cached_lookup(
        dataforge_dir, "standings", _build_standings,
    )
    print(f"  {len(standings_lookup)} reputation standing definitions")

    # ── Generate mission rewards ───────────────────────────────────────────
    print("Generating mission reward enhancements...")
    out: dict[str, str] = {}

    def _show(field: str) -> bool:
        return True if field in _mdf else False

    mh_em = _DEFAULT_MISSION_HEADER_EM_TAG
    hdr_details = _DEFAULT_MISSION_HEADERS["details"]
    hdr_blueprints = _DEFAULT_MISSION_HEADERS["blueprints"]
    hdr_items = _DEFAULT_MISSION_HEADERS["items"]
    rep_xp_label = _DEFAULT_REP_XP_LABEL
    mission_sep = f"\\n\\n<{mh_em}>{hdr_details}</{mh_em}>\\n"

    # Scan pu_missions
    pu_missions_dir = records / "missionbroker" / "pu_missions"
    if pu_missions_dir.exists():
        out.update(scan_entity_dir(
            pu_missions_dir,
            lambda root: enhancements_mission(root, reputation_lookup, rep_xp_label=rep_xp_label, show_fn=_show),
            loc=base_ini, loc_key_fn=_mission_loc_key,
            separator=mission_sep, capture_all=True,
            xml_path_index=xml_path_index, records_dir=records,
        ))

    # Scan legacy mission directories
    for mission_dir in [
        records / "entities" / "missions",
        records / "entities" / "contracts",
        records / "entities" / "jobterminal",
    ]:
        if mission_dir.exists():
            out.update(scan_entity_dir(
                mission_dir,
                lambda root: enhancements_mission(root, reputation_lookup, rep_xp_label=rep_xp_label, show_fn=_show),
                loc=base_ini, separator=mission_sep, capture_all=True,
                xml_path_index=xml_path_index, records_dir=records,
            ))

    logger.info(f"Finished missions scan ({len(out)} entries)")

    # ── Blueprint pools ────────────────────────────────────────────────────
    pool_dir = records / "crafting" / "blueprintrewards"
    bp_dir   = records / "crafting" / "blueprints" / "crafting"
    logger.info(f"Blueprint dirs: pool_dir={pool_dir} (exists={pool_dir.exists()}), bp_dir={bp_dir} (exists={bp_dir.exists()})")
    blueprint_pools, pool_names = _cached_lookup(
        dataforge_dir, "blueprint_pools",
        lambda: build_blueprint_pool_lookup(
            pool_dir, bp_dir, entity_names,
            entity_names_by_filename=entity_names_by_filename,
            entity_name_tags=entity_name_tags,
            name_tag_placement="append",
        ),
    )
    logger.info(f"Blueprint pools built: {len(blueprint_pools)} pools, {len(pool_names)} pool names")
    for pool_uuid, pool_data in blueprint_pools.items():
        total_items = sum(len(items) for items in pool_data.values())
        logger.info(f"  Pool {pool_uuid} ({pool_names.get(pool_uuid, 'unknown')}): {len(pool_data)} labels, {total_items} total items")

    # ── Contract generators ────────────────────────────────────────────────
    contractgen_dir = records / "contracts" / "contractgenerator"
    logger.info(f"Contract generator dir: {contractgen_dir} (exists={contractgen_dir.exists()})")
    contractgen_missions, mission_blueprints, mission_bp_chance, mission_items = \
        scan_contract_generators(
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

    # ── pu_missions title-to-desc mapping ──────────────────────────────────
    _pu_files: list[Path] = (
        _index_rglob(xml_path_index, pu_missions_dir, records)
        if xml_path_index is not None and pu_missions_dir.exists()
        else (list(pu_missions_dir.rglob("*.xml")) if pu_missions_dir.exists() else [])
    )
    pu_title_to_descs: dict[str, set[str]] = {}
    pu_cargo_delivery_descs: set[str] = set()
    if pu_missions_dir.exists():
        for xml_file in _pu_files:
            try:
                root = ET.parse(xml_file).getroot()
                title_attr = root.get("title", "")
                desc_attr  = root.get("description", "")
                if not title_attr.startswith("@") or not desc_attr.startswith("@"):
                    continue
                if _is_sentinel_loc_ref(title_attr) or _is_sentinel_loc_ref(desc_attr):
                    continue
                title_key = title_attr.lstrip("@")
                desc_key  = desc_attr.lstrip("@")
                pu_title_to_descs.setdefault(title_key, set()).add(desc_key)
                _parts = xml_file.parts
                _i = _parts.index("pu_missions") if "pu_missions" in _parts else -1
                if _i >= 0 and _i + 1 < len(_parts) and _parts[_i + 1] in ("cargo", "delivery"):
                    pu_cargo_delivery_descs.add(desc_key)
            except (ET.ParseError, Exception):
                continue

    # ── Augment titles + descriptions ──────────────────────────────────────
    mission_titles_augmented = 0
    for title_key, variants in contractgen_missions.items():
        base_title = base_ini.get(title_key) or base_ini.get(title_key + ",P")
        # ,P placeholder keys: only proceed if there's actual text available
        if title_key.endswith(',P') and base_title is None:
            continue
        is_discovered_title = not base_title
        if is_discovered_title:
            base_title = _humanize_key(title_key)

        seen_tiers: list[tuple[int, int, str]] = []
        for _, sxp, fxp, _, _, _, _, _, _, _, rname in variants:
            tier = (sxp, fxp, rname)
            if tier not in seen_tiers:
                seen_tiers.append(tier)

        unique_xp = sorted(set(sxp for sxp, _, _ in seen_tiers))
        has_blueprints = title_key in mission_blueprints
        _bp_variants = [v[7] for v in variants]
        _all_have_bp = has_blueprints and all(_bp_variants)

        _cg_desc_keys = {v[3] for v in variants if v[3]}
        _surviving_no_bp_cargo = bool(
            (pu_cargo_delivery_descs & pu_title_to_descs.get(title_key, set()))
            - _cg_desc_keys
        )

        desc_bucket_has_bp: dict[str, bool] = {}
        desc_bucket_count: dict[str, int] = {}
        for v in variants:
            dk = v[3]
            if not dk:
                continue
            desc_bucket_has_bp[dk] = desc_bucket_has_bp.get(dk, False) or v[7]
            desc_bucket_count[dk] = desc_bucket_count.get(dk, 0) + 1
        _total_bucketed = sum(desc_bucket_count.values())
        _any_variant_has_bp = any(_bp_variants)
        _has_dominant_no_bp_bucket = _total_bucketed > 0 and any(
            not desc_bucket_has_bp[dk]
            and desc_bucket_count[dk] / _total_bucketed > 0.5
            for dk in desc_bucket_has_bp
        )
        _bp_partial = (
            has_blueprints and _any_variant_has_bp and not _has_dominant_no_bp_bucket
        )
        augmented_title = base_title
        if _show("blueprint_tag"):
            if _all_have_bp and not _surviving_no_bp_cargo:
                augmented_title += " <EM4>[BP]</EM4>"
            elif _bp_partial or (_all_have_bp and _surviving_no_bp_cargo):
                augmented_title += " <EM4>[BP?]</EM4>"
        nonzero_xp = [x for x in unique_xp if x > 0]
        if len(nonzero_xp) == 1:
            augmented_title += f" <EM4>[{nonzero_xp[0]:,} {rep_xp_label}]</EM4>"
        elif len(nonzero_xp) > 1:
            augmented_title += f" <EM4>[{min(nonzero_xp):,}-{max(nonzero_xp):,} {rep_xp_label}]</EM4>"
        if augmented_title != base_title:
            out[title_key] = augmented_title
            mission_titles_augmented += 1

        # Unique description keys
        unique_desc_keys: list[str] = []
        for v in variants:
            dk = v[3]
            if dk and dk not in unique_desc_keys:
                unique_desc_keys.append(dk)

        for desc_key in unique_desc_keys:
            base_desc = base_ini.get(desc_key)
            # ,P placeholder keys: only proceed if there's actual text available
            if desc_key.endswith(',P') and base_desc is None:
                continue
            desc_variants = [v for v in variants if v[3] == desc_key]
            base_desc = base_ini.get(desc_key) or base_ini.get(desc_key + ",P")
            if base_desc is None:
                contract_debug = next(
                    (v[9] for v in desc_variants if v[9]), ""
                )
                if contract_debug:
                    base_desc = _humanize_key(contract_debug)
                else:
                    base_desc = _humanize_key(desc_key)
            all_flags: list[str] = []
            agg_spawns = _empty_spawn_breakdown()
            all_difficulties: list[str] = []
            bp_variant_names: list[str] = []
            all_variants_have_bp = True
            any_variant_has_bp = False
            variant_bp_chance = 0.0
            desc_seen_tiers: list[tuple[int, int, str]] = []
            for _, vsxp, vfxp, _, vflags, vspawns, vdiff, vhas_bp, vbp_chance, vbp_variant, vrname in desc_variants:
                for f in vflags:
                    if f not in all_flags:
                        all_flags.append(f)
                _merge_spawn_breakdowns_max(agg_spawns, vspawns)
                if vdiff and vdiff not in all_difficulties:
                    all_difficulties.append(vdiff)
                if vhas_bp:
                    any_variant_has_bp = True
                    variant_bp_chance = max(variant_bp_chance, vbp_chance)
                    short_name = _variant_label_short(vbp_variant)
                    if short_name and short_name not in bp_variant_names:
                        bp_variant_names.append(short_name)
                else:
                    all_variants_have_bp = False
                tier = (vsxp, vfxp, vrname)
                if tier not in desc_seen_tiers:
                    desc_seen_tiers.append(tier)

            details_lines = []
            if _show("mission_type"):
                details_lines.append(f"<EM4>미션 종류 :</EM4> {', '.join(all_flags) if all_flags else '일반'}")
            if _show("difficulty") and all_difficulties:
                details_lines.append(f"<EM4>난이도 (1-7):</EM4> {all_difficulties[0]}")
            if _show("spawns"):
                details_lines.extend(_format_spawn_lines(agg_spawns))
            nonzero_tiers = [(s, f, rn) for s, f, rn in desc_seen_tiers if s > 0]
            if _show("reputation"):
                if len(nonzero_tiers) == 1:
                    sxp, fxp, rn = nonzero_tiers[0]
                    details_lines.append(_rep_reward_line(rn, f"+{sxp:,}", rep_xp_label))
                    if fxp < 0:
                        details_lines.append(
                            _rep_reward_line("실패 패널티", f"{fxp:,}", rep_xp_label)
                        )
                elif len(nonzero_tiers) > 1:
                    for i, (sxp, fxp, rn) in enumerate(sorted(nonzero_tiers, key=lambda t: t[0]), 1):
                        line = _rep_reward_line(rn if rn else f"Tier {i}", f"+{sxp:,}", rep_xp_label)
                        if fxp < 0:
                            line += f" (실패: {fxp:,})"
                        details_lines.append(line)

            sections: list[str] = [base_desc]
            if any_variant_has_bp and has_blueprints and _show("blueprints"):
                chance_pct = int(variant_bp_chance * 100)
                if all_variants_have_bp:
                    bp_header = (
                        f"<EM4>청사진 확률:</EM4> {chance_pct}%"
                        if chance_pct < 100 else "<EM4>청사진 확률:</EM4> 확정"
                    )
                elif len(bp_variant_names) > 1:
                    variant_note = ", ".join(bp_variant_names)
                    bp_header = f"<EM4>청사진 확률:</EM4> {chance_pct}% ({variant_note} 한정)"
                if bp_header:
                    details_lines.append(bp_header)

                pools_by_system = mission_blueprints.get(title_key, {})
                desc_systems = {v[0] for v in desc_variants if v[7]}
                desc_pools = {s: by_label for s, by_label in pools_by_system.items() if s in desc_systems}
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
                            f"<EM4>[{header}]</EM4>\\n" + "\\n".join(f"- {name}" for name in items)
                        )
                    else:
                        bp_body_parts.append("\\n".join(f"- {name}" for name in items))
                else:
                    for fp, keys in sorted(unique_fps.items(), key=lambda kv: sorted(kv[1])):
                        systems = sorted({s for s, _ in keys})
                        labels = sorted({l for _, l in keys if l})
                        sys_str = ", ".join(systems)
                        header = f"{sys_str}, {', '.join(labels)}" if labels else sys_str
                        bp_body_parts.append(
                            f"<EM4>[{header}]</EM4>\\n" + "\\n".join(f"- {name}" for name in fp)
                        )
                bp_body_separator = "\\n\\n" if len(bp_body_parts) > 1 else "\\n"
                sections.append(f"<{mh_em}>{hdr_blueprints}</{mh_em}>\\n" + bp_body_separator.join(bp_body_parts))

            if title_key in mission_items:
                item_list = "\\n".join(f"- {name}" for name in mission_items[title_key])
                sections.append(f"<{mh_em}>{hdr_items}</{mh_em}>\\n{item_list}")

            details_block = "\\n".join(details_lines)
            if details_block:
                sections.append(f"<{mh_em}>{hdr_details}</{mh_em}>\\n{details_block}")

            if any_variant_has_bp and has_blueprints and not all_variants_have_bp and _show("blueprints"):
                if len(bp_variant_names) > 1:
                    quoted = ", ".join(bp_variant_names)
                    sections.append(
                        f"<EM4>? = {quoted} 버전 임무 보상</EM4>"
                    )
                elif not len(bp_variant_names):
                    sections.append("<EM4>일부 버전의 임무만 청사진 보상 존재</EM4>")

            if len(sections) > 1:       # exclude base description-only case
                new_text = "\\n\\n".join(sections)
                new_has_bp = f"<{mh_em}>{hdr_blueprints}</{mh_em}>" in new_text
                existing = out.get(desc_key)
                if existing is None:
                    out[desc_key] = new_text
                elif new_has_bp and f"<{mh_em}>{hdr_blueprints}</{mh_em}>" not in existing:
                    logger.debug(
                        f"Upgrading desc_key {desc_key!r} — earlier title wrote "
                        f"without blueprints, title_key {title_key!r} has them"
                    )
                    out[desc_key] = new_text

    # ── Orphan pu-only desc cleanup ────────────────────────────────────────
    orphans_dropped = 0
    for _title_key, _variants in contractgen_missions.items():
        if _title_key not in mission_blueprints:
            continue
        _cg_descs = {v[3] for v in _variants if v[3]}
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

    # ── Second pu_missions pass: XP for titles contractgen missed ──────────
    pu_title_xps: dict[str, list[int]] = {}
    if pu_missions_dir.exists():
        for xml_file in _pu_files:
            try:
                root = ET.parse(xml_file).getroot()
                title_attr = root.get("title", "")
                desc_attr  = root.get("description", "")
                if not title_attr.startswith("@") or not desc_attr.startswith("@"):
                    continue
                if _is_sentinel_loc_ref(title_attr) or _is_sentinel_loc_ref(desc_attr):
                    continue
                title_key = title_attr.lstrip("@")
                xp = _extract_mission_xp(root, reputation_lookup)
                if xp > 0:
                    pu_title_xps.setdefault(title_key, []).append(xp)
            except (ET.ParseError, Exception):
                continue

    xp_tag_re = re.compile(r"<EM4>\[\d[\d,]*(?:[–\-]\d[\d,]*)?\s*\w+\]</EM4>")
    for title_key, xps in pu_title_xps.items():
        base_title = base_ini.get(title_key)
        # ,P placeholder keys: only proceed if there's actual text available
        if title_key.endswith(',P') and base_title is None:
            continue
        if not base_title:
            base_title = _humanize_key(title_key)
        current = out.get(title_key, base_title)
        if xp_tag_re.search(current):
            continue
        unique_xp = sorted(set(xps))
        if len(unique_xp) == 1:
            current += f" <EM4>[{unique_xp[0]:,} {rep_xp_label}]</EM4>"
        else:
            current += f" <EM4>[{min(unique_xp):,}-{max(unique_xp):,} {rep_xp_label}]</EM4>"
        out[title_key] = current
        mission_titles_augmented += 1

    logger.info(f"Augmented {mission_titles_augmented} mission titles")
    print(f"  {len(out)} mission entries generated")
    return out