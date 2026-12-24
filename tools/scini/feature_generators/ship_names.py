"""Ship English-name suffix generator (``ship_names``)."""

from __future__ import annotations

from ..features import Feature
from .base import FeatureSpec, GenerationContext


def is_ship_name_key(key: str) -> bool:
    """Return True if *key* is a ship display-name localization key eligible for suffixing."""
    for prefix in ("vehicle_Name", "vehicle_name", "VehicleName"):
        if (key.startswith(prefix) and not key.endswith(("_short", "_Short"))) or (
            key.startswith("TheCollector_ShipMod")
            and prefix in key
            and not key.endswith(("Short", "short"))
        ):
            return True
    return False


def generate_ship_names(feature: Feature, context: GenerationContext) -> dict[str, str]:
    """Emit `` [<English>]`` suffixes for translated ship display names."""
    result: dict[str, str] = {}
    for key, english in context.original.items():
        if not is_ship_name_key(key) or not context.translated.get(key):
            continue
        english = english.strip().replace("\\n", "")
        if english:
            result[key] = f" [{english}]"
    return result


SHIP_NAMES_SPEC = FeatureSpec(
    name="ship_names",
    generate=generate_ship_names,
)
