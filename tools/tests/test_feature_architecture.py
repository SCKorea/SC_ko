"""Tests for the modular FeatureSpec registry, context inputs, and decoupled callers.

Kept free of lxml/GitPython dependencies so it runs in minimal Python environments too.
"""

from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from merge_sections import build_arg_parser
from scini.features import Catalog, Feature, read_ini_bytes
from scini.feature_generators import (
    GENERATORS,
    FeatureSpec,
    GenerationContext,
    build_registry,
    generate_features,
    required_input_paths,
    requires_dataforge,
    validate_generators,
)
from scini.feature_generators.component_labels import COMPONENT_LABELS_SPEC
from scini.feature_generators.location_names import LOCATIONS_INPUT_PATH, LOCATION_NAMES_SPEC
from scini.feature_generators.mission import MISSION_SPEC
from scini.feature_generators.ship_names import SHIP_NAMES_SPEC


def _generate_custom_suffix(feature: Feature, context: GenerationContext) -> dict[str, str]:
    tag = "+".join(feature.flags)
    return {
        key: f" [{tag}]"
        for key in context.original
        if context.translated.get(key)
    }


def _generate_dataforge_only(feature: Feature, context: GenerationContext) -> dict[str, str]:
    context.require_dataforge(feature)
    return {}


_CUSTOM_SUFFIX_SPEC = FeatureSpec(
    name="custom_suffix",
    generate=_generate_custom_suffix,
    requires_dataforge=False,
    allowed_flags=frozenset({"alpha", "beta"}),
    requires_flags=True,
    input_paths=("tools/custom_map.txt",),
)

_DATAFORGE_CUSTOM_SPEC = FeatureSpec(
    name="plain_custom",
    generate=_generate_dataforge_only,
    requires_dataforge=True,
)


class FeatureGeneratorArchitectureTest(unittest.TestCase):
    def test_builtin_specs_are_explicitly_registered(self):
        self.assertEqual(
            set(GENERATORS),
            {"ship_names", "location_names", "component_labels", "mission"},
        )
        self.assertIs(GENERATORS["ship_names"], SHIP_NAMES_SPEC)
        self.assertIs(GENERATORS["location_names"], LOCATION_NAMES_SPEC)
        self.assertIs(GENERATORS["component_labels"], COMPONENT_LABELS_SPEC)
        self.assertIs(GENERATORS["mission"], MISSION_SPEC)
        for spec in GENERATORS.values():
            self.assertIsInstance(spec, FeatureSpec)

    def test_spec_and_registry_enforce_types_names_and_uniqueness(self):
        with self.assertRaises(ValueError):
            FeatureSpec(name="", generate=lambda f, ctx: {})
        with self.assertRaises(ValueError):
            FeatureSpec(name="broken_flags", generate=lambda f, ctx: {}, requires_flags=True)

        with self.assertRaises(TypeError):
            build_registry([object()])  # type: ignore[list-item]

        with self.assertRaises(ValueError):
            build_registry([_CUSTOM_SUFFIX_SPEC, _CUSTOM_SUFFIX_SPEC])

    def test_custom_specs_work_in_isolated_registry_without_touching_globals(self):
        generators = build_registry([_CUSTOM_SUFFIX_SPEC, _DATAFORGE_CUSTOM_SPEC])
        self.assertNotIn("custom_suffix", GENERATORS)

        catalog = Catalog.from_dict({
            "schema_version": 2,
            "default_selection": ["c1"],
            "variants": [
                {
                    "id": "c1",
                    "name": "커스텀",
                    "description": "",
                    "prior": 10,
                    "generator": "custom_suffix",
                    "flags": ["alpha"],
                },
                {
                    "id": "c2",
                    "name": "데이터포지 필요",
                    "description": "",
                    "prior": 20,
                    "generator": "plain_custom",
                },
            ],
        })

        validate_generators(catalog, generators=generators)
        self.assertEqual(
            required_input_paths(catalog, ["c1"], generators=generators),
            ("tools/custom_map.txt",),
        )
        self.assertEqual(required_input_paths(catalog, ["c2"], generators=generators), ())
        self.assertFalse(requires_dataforge(catalog, ["c1"], generators=generators))
        self.assertTrue(requires_dataforge(catalog, ["c2"], generators=generators))
        self.assertTrue(requires_dataforge(catalog, generators=generators))

        ctx = GenerationContext({"k1": "One", "k2": "Two"}, {"k1": "하나"})
        parts = generate_features(catalog, ctx, ["c1"], generators=generators)
        self.assertEqual(read_ini_bytes(parts["c1"]), {"k1": " [alpha]"})

        with self.assertRaisesRegex(ValueError, "DataForge is required"):
            generate_features(catalog, ctx, ["c2"], generators=generators)

    def test_flag_and_custom_validator_rules(self):
        def _reject_zero_prior(feature: Feature) -> None:
            if feature.prior == 0:
                raise ValueError("prior must be positive")

        strict_spec = FeatureSpec(
            name="strict_custom",
            generate=lambda f, ctx: {},
            validator=_reject_zero_prior,
        )
        generators = build_registry([_CUSTOM_SUFFIX_SPEC, _DATAFORGE_CUSTOM_SPEC, strict_spec])

        invalid_variants = [
            {"id": "missing_flags", "name": "x", "description": "", "prior": 1, "generator": "custom_suffix"},
            {
                "id": "bad_flag",
                "name": "x",
                "description": "",
                "prior": 1,
                "generator": "custom_suffix",
                "flags": ["gamma"],
            },
            {
                "id": "unexpected_flag",
                "name": "x",
                "description": "",
                "prior": 1,
                "generator": "plain_custom",
                "flags": ["extra"],
            },
            {"id": "unknown_gen", "name": "x", "description": "", "prior": 1, "generator": "does_not_exist"},
            {"id": "zero_prior", "name": "x", "description": "", "prior": 0, "generator": "strict_custom"},
        ]
        for variant in invalid_variants:
            with self.subTest(variant=variant["id"]):
                catalog = Catalog.from_dict({
                    "schema_version": 2,
                    "default_selection": [],
                    "variants": [variant],
                })
                with self.assertRaises(ValueError):
                    validate_generators(catalog, generators=generators)

    def test_builtin_requirements_queries_for_real_catalog(self):
        repo_root = Path(__file__).resolve().parents[2]
        catalog = Catalog.from_bytes((repo_root / "release/variants.json").read_bytes())
        validate_generators(catalog)

        self.assertFalse(requires_dataforge(catalog, ["ship_en", "location_en"]))
        self.assertTrue(requires_dataforge(catalog, ["bp"]))
        self.assertTrue(requires_dataforge(catalog, ["comp"]))
        self.assertTrue(requires_dataforge(catalog))

        self.assertEqual(required_input_paths(catalog, ["ship_en"]), ())
        self.assertEqual(required_input_paths(catalog, ["location_en"]), (LOCATIONS_INPUT_PATH,))
        self.assertEqual(required_input_paths(catalog), (LOCATIONS_INPUT_PATH,))

    def test_generation_context_shared_cache_base_ini_and_inputs(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "tools").mkdir()
            (root / "tools/locations.txt").write_text(
                "k1=FromDisk\n", encoding="utf-8-sig", newline="\n"
            )

            # Disk fallback via repo_root
            disk_ctx = GenerationContext({"k1": "One", "k2": "Two"}, {"k1": "하나"}, repo_root=root)
            self.assertEqual(disk_ctx.read_input_text(LOCATIONS_INPUT_PATH), "k1=FromDisk\n")

            # Pre-read input_bytes takes precedence (avoids double-reading in make_release.py)
            mem_ctx = GenerationContext(
                {"k1": "One", "k2": "Two"},
                {"k1": "하나"},
                repo_root=root,
                input_bytes={LOCATIONS_INPUT_PATH: "k1=FromMemory\r\n".encode("utf-8-sig")},
            )
            catalog = Catalog.from_dict({
                "schema_version": 2,
                "default_selection": [],
                "variants": [
                    {"id": "loc", "name": "지명", "description": "", "prior": 10, "generator": "location_names"},
                ],
            })
            parts = generate_features(catalog, mem_ctx)
            self.assertEqual(read_ini_bytes(parts["loc"]), {"k1": " [FromMemory]"})

        calls = 0

        def compute():
            nonlocal calls
            calls += 1
            return {"value": 42}

        self.assertFalse(disk_ctx.has_state("demo:key"))
        first = disk_ctx.get_or_compute("demo:key", compute)
        second = disk_ctx.get_or_compute("demo:key", compute)
        self.assertTrue(disk_ctx.has_state("demo:key"))
        self.assertIs(first, second)
        self.assertEqual(calls, 1)
        self.assertEqual(disk_ctx.base_ini, {"k1": "하나", "k2": "Two"})
        self.assertIs(disk_ctx.base_ini, disk_ctx.base_ini)

    def test_component_labels_runs_without_dataforge_or_lxml(self):
        catalog = Catalog.from_dict({
            "schema_version": 2,
            "default_selection": [],
            "variants": [{
                "id": "comp",
                "name": "부품",
                "description": "",
                "prior": 70,
                "generator": "component_labels",
                "flags": ["comp"],
            }],
        })
        source = {
            "item_Name_COOL_Test": "Snowpack",
            "item_Desc_COOL_Test": "Size: 1\\nGrade: A\\nClass: Military",
        }
        parts = generate_features(catalog, GenerationContext(source, {}))
        self.assertEqual(read_ini_bytes(parts["comp"]), {"item_Name_COOL_Test": " [군용/S1/A]"})

    def test_unknown_source_key_from_generator_is_rejected(self):
        bad_spec = FeatureSpec(
            name="bad_key",
            generate=lambda feature, context: {"not_in_original": " [bad]"},
        )
        generators = build_registry([bad_spec])
        catalog = Catalog.from_dict({
            "schema_version": 2,
            "default_selection": [],
            "variants": [{"id": "bad", "name": "bad", "description": "", "prior": 1, "generator": "bad_key"}],
        })
        with self.assertRaisesRegex(ValueError, "unknown source keys"):
            generate_features(catalog, GenerationContext({"known": "Known"}, {}), generators=generators)

    def test_merge_sections_cli_flags_are_catalog_driven(self):
        catalog = Catalog.from_dict({
            "schema_version": 2,
            "default_selection": [],
            "variants": [
                {"id": "my-new-feature", "name": "새 기능", "description": "", "prior": 10, "generator": "ship_names"},
                {"id": "all", "name": "예약 충돌 회피", "description": "", "prior": 20, "generator": "ship_names"},
            ],
        })
        ap, flags = build_arg_parser(catalog)
        self.assertEqual(flags, ["my-new-feature"])
        args = ap.parse_args(["--my-new-feature"])
        self.assertTrue(getattr(args, "my-new-feature"))


if __name__ == "__main__":
    unittest.main()
