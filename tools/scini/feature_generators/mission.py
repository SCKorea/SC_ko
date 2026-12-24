"""Mission enhancement suffix generator (``mission``)."""

from __future__ import annotations

from ..features import Feature
from .base import FeatureSpec, GenerationContext

FIELDS: dict[str, tuple[str, ...]] = {
    "bp": ("blueprint_tag", "blueprints"),
    "rep": ("reputation",),
    "cd": ("cooldown",),
    "detail": ("engagement_type", "mission_type", "difficulty", "spawns", "turrets", "ace"),
    "item_reward": ("items",),
}

MISSION_PREPARED_STATE_KEY = "mission:prepared"


def generate_mission(feature: Feature, context: GenerationContext) -> dict[str, str]:
    """Generate mission title/description suffixes backed by DataForge XML analysis."""
    # Lazy import so importing this package does not require lxml.
    from ..missions import build_mission_rewards, prepare_mission_data

    dataforge_dir = context.require_dataforge(feature)
    fields = list(dict.fromkeys(field for flag in feature.flags for field in FIELDS[flag]))
    base = context.base_ini
    prepared = context.get_or_compute(
        MISSION_PREPARED_STATE_KEY,
        lambda: prepare_mission_data(dataforge_dir, base, english_ini=context.original),
    )
    return build_mission_rewards(
        dataforge_dir,
        base,
        mdf=fields,
        section_title=feature.name,
        english_ini=context.original,
        prepared=prepared,
    )


MISSION_SPEC = FeatureSpec(
    name="mission",
    generate=generate_mission,
    requires_dataforge=True,
    allowed_flags=frozenset(FIELDS),
    requires_flags=True,
)
