"""Location English-name suffix generator (``location_names``)."""

from __future__ import annotations

from ..features import Feature
from .base import FeatureSpec, GenerationContext

LOCATIONS_INPUT_PATH = "tools/locations.txt"


def generate_location_names(feature: Feature, context: GenerationContext) -> dict[str, str]:
    """Emit `` [<English>]`` suffixes for translated location names in ``tools/locations.txt``."""
    result: dict[str, str] = {}
    for line in context.read_input_text(LOCATIONS_INPUT_PATH).splitlines():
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


LOCATION_NAMES_SPEC = FeatureSpec(
    name="location_names",
    generate=generate_location_names,
    input_paths=(LOCATIONS_INPUT_PATH,),
)
