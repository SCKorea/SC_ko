"""Modular append-only feature suffix generators for independent localization add-ons.

Adding a new feature generator:
1. Create ``tools/scini/feature_generators/<your_feature>.py`` defining a
   :class:`FeatureSpec` (e.g. ``MY_FEATURE_SPEC``).
2. Import and add it to ``_BUILTIN_SPECS`` below.
3. Reference ``"generator": "<name>"`` in ``release/variants.json``.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from types import MappingProxyType

from ..features import Catalog, ini_bytes
from .base import ROOT_DIR, TOOLS_DIR, FeatureSpec, GenerationContext
from .component_labels import COMPONENT_LABELS_SPEC
from .location_names import LOCATION_NAMES_SPEC
from .mission import FIELDS, MISSION_PREPARED_STATE_KEY, MISSION_SPEC
from .ship_names import SHIP_NAMES_SPEC

_BUILTIN_SPECS: tuple[FeatureSpec, ...] = (
    MISSION_SPEC,
    SHIP_NAMES_SPEC,
    LOCATION_NAMES_SPEC,
    COMPONENT_LABELS_SPEC,
)


def build_registry(specs: Iterable[FeatureSpec]) -> Mapping[str, FeatureSpec]:
    """Build an immutable ``{name: FeatureSpec}`` map, rejecting duplicate names."""
    registry: dict[str, FeatureSpec] = {}
    for spec in specs:
        if not isinstance(spec, FeatureSpec):
            raise TypeError(f"Expected FeatureSpec, got {type(spec).__name__}")
        if spec.name in registry:
            raise ValueError(f"Duplicate feature generator registered: {spec.name}")
        registry[spec.name] = spec
    return MappingProxyType(registry)


GENERATORS: Mapping[str, FeatureSpec] = build_registry(_BUILTIN_SPECS)


def _selected_features(catalog: Catalog, identifiers: Iterable[str] | None = None):
    ordered = catalog.ordered_selection(
        catalog.by_id if identifiers is None else identifiers,
    )
    return [catalog.by_id[identifier] for identifier in ordered]


def _resolve_spec(
    name: str,
    generators: Mapping[str, FeatureSpec],
    *,
    feature_id: str | None = None,
) -> FeatureSpec:
    try:
        return generators[name]
    except KeyError as error:
        if feature_id is not None:
            raise ValueError(f"Unknown generator for {feature_id}: {name}") from error
        raise ValueError(f"Unknown feature generator: {name}") from error


def validate_generators(
    catalog: Catalog, *, generators: Mapping[str, FeatureSpec] = GENERATORS
) -> None:
    """Validate that every catalog feature references a known generator and valid flags."""
    for feature in catalog.features:
        _resolve_spec(feature.generator, generators, feature_id=feature.id).validate(feature)


def requires_dataforge(
    catalog: Catalog,
    identifiers: Iterable[str] | None = None,
    *,
    generators: Mapping[str, FeatureSpec] = GENERATORS,
) -> bool:
    """Return True if any selected catalog feature requires DataForge."""
    return any(
        _resolve_spec(feature.generator, generators, feature_id=feature.id).requires_dataforge
        for feature in _selected_features(catalog, identifiers)
    )


def required_input_paths(
    catalog: Catalog,
    identifiers: Iterable[str] | None = None,
    *,
    generators: Mapping[str, FeatureSpec] = GENERATORS,
) -> tuple[str, ...]:
    """Return deduplicated repo-relative POSIX paths of extra inputs required by selected features."""
    paths: list[str] = []
    for feature in _selected_features(catalog, identifiers):
        paths.extend(
            _resolve_spec(feature.generator, generators, feature_id=feature.id).input_paths
        )
    return tuple(dict.fromkeys(paths))


def generate_features(
    catalog: Catalog,
    context: GenerationContext,
    identifiers: Iterable[str] | None = None,
    *,
    generators: Mapping[str, FeatureSpec] = GENERATORS,
) -> dict[str, bytes]:
    """Validate *catalog* and generate canonical append-only feature INI bytes."""
    validate_generators(catalog, generators=generators)
    result: dict[str, bytes] = {}
    for feature in _selected_features(catalog, identifiers):
        spec = generators[feature.generator]
        patches = spec.generate(feature, context)
        unknown = patches.keys() - context.original.keys()
        if unknown:
            raise ValueError(f"Generated feature {feature.id} contains unknown source keys")
        result[feature.id] = ini_bytes(patches, sort_keys=True)
        print(f"Generated {feature.id}: {len(patches)} suffix entries")
    return result


__all__ = [
    "FIELDS",
    "GENERATORS",
    "MISSION_PREPARED_STATE_KEY",
    "ROOT_DIR",
    "TOOLS_DIR",
    "FeatureSpec",
    "GenerationContext",
    "build_registry",
    "generate_features",
    "required_input_paths",
    "requires_dataforge",
    "validate_generators",
]
