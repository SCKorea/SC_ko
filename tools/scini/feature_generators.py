"""Generate feature suffixes independently of the base translation."""

from dataclasses import dataclass, field
from pathlib import Path

from .features import Catalog, Feature, ini_bytes

TOOLS_DIR = Path(__file__).resolve().parent.parent
LOCATION_FILENAME = TOOLS_DIR / "locations.txt"
FIELDS = {
    "bp": ("blueprint_tag", "blueprints"),
    "rep": ("reputation",),
    "cd": ("cooldown",),
    "detail": ("engagement_type", "mission_type", "difficulty", "spawns", "turrets", "ace"),
    "item_reward": ("items",),
}
COMPONENT_LABEL_FLAGS = ("comp",)


@dataclass(frozen=True)
class GenerationContext:
    original: dict[str, str]
    translated: dict[str, str]
    dataforge_dir: Path | None = None
    locations_path: Path = LOCATION_FILENAME
    _mission_state: dict = field(default_factory=dict, init=False, repr=False, compare=False)


def _is_shipname(context: str) -> bool:
    for prefix in ("vehicle_Name", "vehicle_name", "VehicleName"):
        if (context.startswith(prefix) and not context.endswith(("_short", "_Short"))) or (
                context.startswith("TheCollector_ShipMod") and prefix in context
                and not context.endswith(("Short", "short"))):
            return True
    return False


def _ship_names(feature: Feature, context: GenerationContext):
    result = {}
    for key, english in context.original.items():
        if not _is_shipname(key) or not context.translated.get(key):
            continue
        english = english.strip().replace("\\n", "")
        if english:
            result[key] = f" [{english}]"
    return result


def _location_names(feature: Feature, context: GenerationContext):
    result = {}
    with context.locations_path.open("r", encoding="utf-8-sig") as stream:
        for line in stream:
            line = line.rstrip("\r\n")
            if not line.strip() or line.lstrip().startswith("#"):
                continue
            key, separator, override = line.partition("=")
            key = key.strip()
            if key not in context.original or not context.translated.get(key):
                continue
            english = (override if separator else context.original[key]).strip()
            if english:
                result[key] = f" [{english}]"
    return result


def _mission(feature: Feature, context: GenerationContext):
    from .missions import build_mission_rewards, prepare_mission_data

    if context.dataforge_dir is None:
        raise ValueError(f"DataForge is required for feature {feature.id}")
    fields = list(dict.fromkeys(field for flag in feature.flags for field in FIELDS[flag]))
    base = context._mission_state.get("base")
    if base is None:
        base = {key: context.translated.get(key) or value for key, value in context.original.items()}
        context._mission_state["base"] = base
    prepared = context._mission_state.get("prepared")
    if prepared is None:
        prepared = prepare_mission_data(
            context.dataforge_dir, base, english_ini=context.original,
        )
        context._mission_state["prepared"] = prepared
    return build_mission_rewards(
        context.dataforge_dir,
        base,
        mdf=fields,
        section_title=feature.name,
        english_ini=context.original,
        prepared=prepared,
    )


def _component_labels(feature: Feature, context: GenerationContext):
    from .missions import build_component_labels

    if "comp" not in feature.flags:
        return {}
    return build_component_labels(context.original, dataforge_dir=context.dataforge_dir)


# Register a new algorithm here. Existing algorithms work with any catalog ID.
GENERATORS = {
    "mission": _mission,
    "ship_names": _ship_names,
    "location_names": _location_names,
    "component_labels": _component_labels,
}


def validate_generators(catalog: Catalog):
    for feature in catalog.features:
        if feature.generator not in GENERATORS:
            raise ValueError(f"Unknown generator for {feature.id}: {feature.generator}")
        if feature.generator == "mission":
            if not feature.flags or any(flag not in FIELDS for flag in feature.flags):
                raise ValueError(f"Invalid mission flags: {feature.id}")
        elif feature.generator == "component_labels":
            if not feature.flags or any(flag not in COMPONENT_LABEL_FLAGS for flag in feature.flags):
                raise ValueError(f"Invalid component_labels flags: {feature.id}")
        elif feature.flags:
            raise ValueError(f"Unexpected flags for {feature.generator}: {feature.id}")


def generate_features(catalog: Catalog, context: GenerationContext, identifiers=None):
    validate_generators(catalog)
    identifiers = catalog.ordered_selection(
        catalog.by_id if identifiers is None else identifiers,
    )
    result = {}
    for identifier in identifiers:
        feature = catalog.by_id[identifier]
        patches = GENERATORS[feature.generator](feature, context)
        unknown = patches.keys() - context.original.keys()
        if unknown:
            raise ValueError(f"Generated feature {identifier} contains unknown source keys")
        result[identifier] = ini_bytes(patches, sort_keys=True)
        print(f"Generated {identifier}: {len(patches)} suffix entries")
    return result
