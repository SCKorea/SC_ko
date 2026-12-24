"""Ship component class/size/grade label suffix generator (``component_labels``)."""

from __future__ import annotations

from pathlib import Path
import re

from ..component_metadata import (
    CLASS_RE,
    COMPONENT_CLASSES,
    GRADE_ABBREV,
    GRADE_RE,
    ITEM_TYPE_RE,
    SIZE_ABBREV,
    SIZE_RE,
)
from ..features import Feature
from .base import FeatureSpec, GenerationContext

COMPONENT_LABEL_FLAGS = frozenset({"comp"})
_DESC_KEY_RE = re.compile(r"^(item_desc)(.*)$", re.IGNORECASE)
_SCITEM_COMP_TYPES = ("COOL", "SHLD", "POWR", "QDRV", "RADR")


def _resolve_loc_key(loc: dict[str, str], key: str | None) -> str:
    if not key:
        return ""
    value = loc.get(key)
    if value:
        return value
    if not key.endswith(",P"):
        return loc.get(key + ",P") or ""
    return loc.get(key[:-2]) or ""


def component_label_tag(
    desc_value: str,
    component_type: str = "",
    *,
    mining_laser: bool = False,
    separator: str = "/",
) -> tuple[str | None, bool]:
    """Parse structured English component metadata and return ``('[클래스/Sx/G]', is_strict)``.

    Uses ``COMPONENT_CLASSES`` to map Class/Type names (e.g. ``Military`` -> ``군용``)
    and joins non-empty parts with *separator* (default ``'/'`` -> ``[군용/S2/A]``).
    Requires a Size field so size-less items and generic placeholders are excluded,
    and rejects unrecognized ``Class:`` values (such as weapon classes).
    """
    if not desc_value:
        return None, False

    size_m = SIZE_RE.search(desc_value)
    if not size_m:
        return None, False

    raw_size = size_m.group(1)
    size = SIZE_ABBREV.get(raw_size, f"S{raw_size}")
    grade_m = GRADE_RE.search(desc_value)
    grade = GRADE_ABBREV.get(grade_m.group(1).upper(), "") if grade_m else ""
    cls_m = CLASS_RE.search(desc_value)

    is_strict = False
    if cls_m:
        cls_raw = cls_m.group(1)
        if cls_raw not in COMPONENT_CLASSES:
            return None, False
        cls_label = COMPONENT_CLASSES[cls_raw]
        is_strict = True
    elif mining_laser:
        cls_label = COMPONENT_CLASSES["MiningLaser"]
    elif component_type:
        cls_label = COMPONENT_CLASSES.get(component_type, component_type)
    else:
        item_m = ITEM_TYPE_RE.search(desc_value)
        if item_m and item_m.group(1).strip().lower() == "mining laser" and grade:
            cls_label = COMPONENT_CLASSES["MiningLaser"]
        else:
            return None, False

    parts = [p for p in (cls_label, size, grade) if p]
    return f"[{separator.join(parts)}]", is_strict


def _mirror_component_label_siblings(
    patches: dict[str, str],
    english_loc: dict[str, str],
    en_key_by_lower: dict[str, str],
) -> None:
    """Propagate component suffixes to _SCItem, legacy underscore, and _short sibling keys."""
    for _ in range(2):
        for key, suffix in list(patches.items()):
            targets: list[str] = []
            if key.endswith("_SCItem"):
                base = key[: -len("_SCItem")]
                targets.append(base)
                if base.startswith("item_name"):
                    targets.append("item_Name" + base[len("item_name") :])
                for ct in _SCITEM_COMP_TYPES:
                    for prefix in (f"item_name{ct}_", f"item_Name{ct}_"):
                        if base.startswith(prefix):
                            targets.append(f"item_Name_{ct}_{base[len(prefix):]}")
            for prefix_with, prefix_without in (
                ("item_Name_", "item_Name"),
                ("item_name_", "item_name"),
            ):
                if key.startswith(prefix_with):
                    rest = key[len(prefix_with) :]
                    if "_" in rest and rest.split("_", 1)[0] in _SCITEM_COMP_TYPES:
                        targets.append(prefix_without + rest)
            for target in targets:
                if target in english_loc and english_loc[target].strip() and target not in patches:
                    patches[target] = suffix

    for key, suffix in list(patches.items()):
        short_key = en_key_by_lower.get(f"{key}_short".lower())
        if short_key and english_loc[short_key].strip() and short_key not in patches:
            patches[short_key] = suffix


def _resolve_matching_name_key(
    desc_key: str,
    english_loc: dict[str, str],
    en_key_by_lower: dict[str, str],
) -> str | None:
    """Map ``item_Desc*`` (any casing) to its matching ``item_Name*`` key in *english_loc*."""
    m = _DESC_KEY_RE.match(desc_key)
    if not m:
        return None
    prefix, rest = m.group(1), m.group(2)
    name_prefix = {
        "item_Desc": "item_Name",
        "item_desc": "item_name",
        "Item_Desc": "Item_Name",
        "Item_desc": "Item_name",
    }.get(prefix, "item_Name")
    candidate = name_prefix + rest
    if candidate in english_loc:
        return candidate
    return en_key_by_lower.get(("item_name" + rest).lower())


def build_component_labels(
    english_loc: dict[str, str],
    dataforge_dir: Path | None = None,
    *,
    xml_path_index: dict | None = None,
    scitem_facts_data: tuple | None = None,
    separator: str = "/",
) -> dict[str, str]:
    """Build ``{name_loc_key: ' [클래스/Sx/G]'}`` append-only suffixes for ship components."""
    en_key_by_lower = {k.lower(): k for k in english_loc}
    patches: dict[str, str] = {}
    strict_flags: dict[str, bool] = {}

    def _record(name_key: str, tag: str, is_strict: bool) -> None:
        if name_key not in english_loc or not english_loc[name_key].strip():
            return
        if name_key not in patches or (is_strict and not strict_flags.get(name_key)):
            patches[name_key] = f" {tag}"
            strict_flags[name_key] = is_strict

    facts = scitem_facts_data
    if facts is None and dataforge_dir is not None:
        records = dataforge_dir / "libs" / "foundry" / "records"
        scitem_dir = records / "entities" / "scitem"
        if scitem_dir.exists():
            # Lazy import so importing this module does not require lxml.
            from ..missions import _entities as mission_entities
            from ..missions import _xml_utils as xml_utils

            if xml_path_index is None:
                xml_path_index = xml_utils.cached_lookup(
                    dataforge_dir,
                    "xml_path_index",
                    lambda: xml_utils.build_xml_path_index(records),
                )
            facts = xml_utils.cached_lookup(
                dataforge_dir,
                "scitem_lookups",
                lambda: mission_entities.scitem_facts(
                    scitem_dir, xml_path_index=xml_path_index, records_dir=records
                ),
            )

    if facts is not None:
        _mag_facts, name_facts, tag_candidates = facts
        ref_to_name_key = {ref: nk for ref, _stem, nk, _fb in name_facts if ref and nk}
        for ref, desc_key, comp_type, mining_stem in tag_candidates:
            raw_name_key = ref_to_name_key.get(ref)
            if not raw_name_key:
                continue
            name_key = (
                raw_name_key
                if raw_name_key in english_loc
                else en_key_by_lower.get(raw_name_key.lower())
            )
            if not name_key:
                continue
            desc_text = _resolve_loc_key(english_loc, desc_key)
            if not desc_text:
                continue
            tag, is_strict = component_label_tag(
                desc_text,
                component_type=comp_type,
                mining_laser=(mining_stem is not None),
                separator=separator,
            )
            if tag:
                _record(name_key, tag, is_strict)

    for desc_key, desc_text in english_loc.items():
        if not desc_text:
            continue
        name_key = _resolve_matching_name_key(desc_key, english_loc, en_key_by_lower)
        if not name_key:
            continue
        tag, is_strict = component_label_tag(desc_text, separator=separator)
        if tag:
            _record(name_key, tag, is_strict)

    _mirror_component_label_siblings(patches, english_loc, en_key_by_lower)
    return patches


def generate_component_labels(feature: Feature, context: GenerationContext) -> dict[str, str]:
    """Emit `` [클래스/Sx/G]`` suffixes for ship component names.

    ``COMPONENT_LABELS_SPEC.requires_dataforge`` is ``True`` so release and CLI
    builds ensure DataForge XMLs are available for full SCItem coverage, while
    direct calls with ``dataforge_dir=None`` still fall back to ``item_Desc*``/
    ``item_Name*`` pairing.
    """
    if "comp" not in feature.flags:
        return {}
    return build_component_labels(context.original, dataforge_dir=context.dataforge_dir)


COMPONENT_LABELS_SPEC = FeatureSpec(
    name="component_labels",
    generate=generate_component_labels,
    requires_dataforge=True,
    allowed_flags=COMPONENT_LABEL_FLAGS,
    requires_flags=True,
)
