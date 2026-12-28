"""Generic XML helpers and caching infrastructure for mission enhancements."""

import logging
import pickle
import re
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from lxml import etree as ET

logger = logging.getLogger(__name__)

# ── Path helpers ───────────────────────────────────────────────────────────────

ENHANCEMENT_SEPARATOR = "\\n\\n--- STATS ---\\n"

# ── Lookup cache versioning ────────────────────────────────────────────────────

_LOOKUP_VERSIONS: dict[str, str] = {
    "blueprint_pools": "v13",
    "scitem_lookups": "v11",
    "standings": "v3",
    "factions": "v1",
    "reputation": "v2",
    "reputation_scopes": "v1",
    "xml_path_index": "v1",
    "contractgen_facts": "v3",
    "pu_missions_facts": "v1",
    "legacy_missions_facts": "v1",
}


def _dataforge_cache_key(forge_dir: Path) -> str:
    """Return a cache key derived from the version-named directory.

    The directory name is the build version label (e.g. sc-alpha-4.0.2_1234567),
    so a simple directory-exists check serves as both freshness and identity.
    """
    if forge_dir.exists():
        return forge_dir.name
    return "unknown"


def cached_lookup(forge_dir: Path, name: str, builder, extra_key: str = ""):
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


def build_xml_path_index(records_dir: Path) -> dict[str, list[str]]:
    """Single-pass walk of records_dir → {rel_posix_subdir: [sorted_abs_path_str, ...]}."""
    idx: dict[str, list[str]] = defaultdict(list)
    for xml_file in records_dir.rglob("*.xml"):
        key = xml_file.parent.relative_to(records_dir).as_posix()
        idx[key].append(str(xml_file))
    return {k: sorted(v) for k, v in idx.items()}


def index_rglob(xml_path_index: dict, entity_dir: Path, records_dir: Path) -> list[Path]:
    """Return all XML paths under entity_dir using the pre-built index."""
    prefix = entity_dir.relative_to(records_dir).as_posix()
    result: list[Path] = []
    for key, paths in xml_path_index.items():
        if key == prefix or key.startswith(prefix + "/"):
            result.extend(Path(p) for p in paths)
    return result


# ── Generic XML helpers ────────────────────────────────────────────────────────

def poly_type(elem: ET.Element) -> str:
    """Return the effective polymorphic XML type name for *elem*."""
    return elem.get("__polymorphicType") or elem.tag


def parse_xml_file(xml_file: Path) -> ET.Element:
    """Parse an XML file in a single read (faster than ET.parse on Windows/WSL)."""
    return ET.fromstring(xml_file.read_bytes())


def iter_xml_bytes(xml_files, max_workers: int = 8):
    """Yield ``(Path, bytes | None)`` in deterministic input order using threaded I/O.

    Overlapping file reads in a bounded thread pool hides per-file open latency
    on WSL drvfs mounts while keeping all XML parsing on the calling thread.
    """
    paths = list(xml_files)
    if not paths:
        return
    if len(paths) < 32 or max_workers <= 1:
        for path in paths:
            try:
                yield path, path.read_bytes()
            except OSError:
                yield path, None
        return

    def _read_one(path: Path) -> tuple[Path, bytes | None]:
        try:
            return path, path.read_bytes()
        except OSError:
            return path, None

    chunk_size = 256
    with ThreadPoolExecutor(max_workers=min(max_workers, len(paths))) as executor:
        for start in range(0, len(paths), chunk_size):
            batch = paths[start:start + chunk_size]
            yield from executor.map(_read_one, batch)


def resolve_base_key(loc: dict[str, str] | None, key: str | None) -> str | None:
    """Return the actual key present in *loc*, trying ``,P`` placeholder fallback."""
    if not key or not loc:
        return None
    if key in loc:
        return key
    if not key.endswith(",P"):
        p_key = key + ",P"
        if p_key in loc:
            return p_key
    else:
        bare = key[:-2]
        if bare in loc:
            return bare
    return None


def resolve_loc_key(loc: dict[str, str] | None, key: str | None) -> str:
    """Resolve a localization key with two-level ``,P`` placeholder fallback."""
    resolved_key = resolve_base_key(loc, key)
    if resolved_key is None or not loc:
        return ""
    return loc.get(resolved_key) or ""


def find_el(root: ET.Element, tag: str) -> ET.Element | None:
    return root.find(f".//{tag}")


def attr(root: ET.Element, tag: str, attr_name: str, default=None):
    el = find_el(root, tag)
    if el is None:
        return default
    return el.get(attr_name, default)


# ── CIG sentinel loc-key detection ──────────────────────────────────────────────

_SENTINEL_LOC_KEYS = frozenset({
    "LOC_BADSTRING",
    "LOC_BADTOKEN",
    "LOC_DEBUG",
    "LOC_EMPTY",
    "LOC_INVALID",
    "LOC_NOINNERTHOUGHT",
    "LOC_PLACEHOLDER",
    "LOC_UNINITIALIZED",
})

# Additional sentinel @-refs observed in DataForge entity XMLs that are not
# part of CIG's LOC_* system but still carry no real localisation data.
_SENTINEL_EXTRA = frozenset({
    "@_", "@PU_", "@PU_ADMIN", "@PU_ADMIN1",
    "@Placeholder", "@PlaceholderB",
    "@Test", "@Test1", "@test", "@Test_mission_desc",
    "@default", "@Default", "@DEFAULT",
    "@UI_YES", "@UI_NO", "@none", "@None", "@NONE",
    "@null", "@Null", "@NULL", "@empty", "@Empty", "@EMPTY",
    "@na", "@NA", "@n_a", "@N_A",
})


def is_sentinel_loc_ref(ref: str) -> bool:
    """Return True if *ref* is a CIG sentinel ``@…`` value that carries no real loc key.

    Accepts both the raw ``@Name`` form (``@LOC_UNINITIALIZED``) and the
    bare key form (``LOC_UNINITIALIZED``).  An empty / falsy *ref* is
    treated as a sentinel because it carries no useful loc data.
    """
    if not ref:
        return True
    if ref in _SENTINEL_EXTRA:
        return True
    return ref.lstrip("@") in _SENTINEL_LOC_KEYS


def loc_key(root: ET.Element) -> str | None:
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
        if desc.startswith("@") and not is_sentinel_loc_ref(desc):
            return desc.lstrip("@")

    # Fallback 1: <Localization Name="@..." .../>
    for loc in root.findall(".//Localization"):
        name = loc.get("Name", "")
        if name.startswith("@") and not is_sentinel_loc_ref(name):
            return name.lstrip("@")

    # Fallback 2: legacy <localizationParams __ref="@..." />
    loc = root.find(".//localizationParams")
    if loc is not None:
        ref = loc.get("__ref")
        if ref and ref.startswith("@") and not is_sentinel_loc_ref(ref):
            return ref.lstrip("@")
    return None


def loc_name_key(root: ET.Element) -> str | None:
    """Return the display-name localization key from a Localization child.

    CIG's scitem layout:
      <Localization Name=\"@item_...\" ShortName=\"@...\" Description=\"@...\" />
    """
    for loc in root.findall(".//Localization"):
        name = loc.get("Name", "")
        if name.startswith("@") and not is_sentinel_loc_ref(name):
            return name.lstrip("@")

    # Legacy fallback
    loc = root.find(".//localizationParams")
    if loc is not None:
        name = loc.get("Name")
        if name and name.startswith("@") and not is_sentinel_loc_ref(name):
            return name.lstrip("@")
    return None


def humanize_key(key: str) -> str:
    """Best-effort fallback: `Eckhart_Nyx_DefendShip` -> `Eckhart Nyx DefendShip`."""
    return key.replace("_", " ").strip()


def synthesize_description(root: ET.Element, xml_file: Path, key: str) -> str:
    """Synthesize a human-readable description from XML attributes for keys
    missing from base.ini."""
    name = root.get("displayName") or root.get("name") or root.get("Name")
    if name and name.startswith("@"):
        name = None
    if not name:
        name = humanize_key(xml_file.stem)
    cls = attr(root, "SEntityComponentDefaultLoadoutParams", "itemType")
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
