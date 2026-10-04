import copy
import json
from pathlib import Path
import sys
import tempfile
import unittest
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scini.features import Catalog, compose_bytes, ini_bytes, read_ini_bytes
from scini.feature_generators import FIELDS, GenerationContext, generate_features
from scini.parser import build_game_data
from scini.missions import _builder as builder
from scini.missions import _entities as entities
from scini.missions import _mission_xml as mxml
from scini.missions._spawns import SpawnBreakdown

FIXTURE = Path(__file__).parent / "fixtures/feature-compose.json"


class FeatureCompositionTest(unittest.TestCase):
    def test_shared_python_csharp_cases(self):
        fixture = json.loads(FIXTURE.read_text(encoding="utf-8"))
        catalog = Catalog.from_dict(fixture["catalog"])
        for case in fixture["cases"]:
            with self.subTest(case=case["name"]):
                parts = {**fixture["parts"], **case.get("parts", {})}
                arguments = (
                    fixture["base"].encode("utf-8"), catalog,
                    {key: value.encode("utf-8") for key, value in parts.items()}, case["selected"],
                )
                messages = []
                if case.get("error"):
                    with self.assertRaises(ValueError):
                        compose_bytes(*arguments, warning_sink=messages.append)
                else:
                    actual = compose_bytes(*arguments, warning_sink=messages.append)
                    self.assertEqual(actual, case["expected"].encode("utf-8"))
                    self.assertEqual(len(messages), case["warnings"])
                    canonical_base = compose_bytes(arguments[0], catalog, {}, [])
                    self.assertEqual(compose_bytes(canonical_base, catalog, {}, []), canonical_base)

    def test_catalog_rejects_invalid_defaults_and_priorities(self):
        valid = json.loads(FIXTURE.read_text(encoding="utf-8"))["catalog"]
        changes = [
            ("prior", True), ("prior", 1.5), ("prior", -1), ("prior", 2147483648),
            ("id", "UPPER"), ("id", "base"), ("description", None), ("name", "\u001c"),
        ]
        for key, value in changes:
            with self.subTest(key=key, value=value):
                definition = copy.deepcopy(valid)
                definition["variants"][0][key] = value
                with self.assertRaises(ValueError):
                    Catalog.from_dict(definition)
        for defaults in ("ship_en", ["missing"], ["ship_en", "ship_en"]):
            with self.subTest(defaults=defaults):
                definition = copy.deepcopy(valid)
                definition["default_selection"] = defaults
                with self.assertRaises(ValueError):
                    Catalog.from_dict(definition)
        duplicate = copy.deepcopy(valid)
        duplicate["variants"].append(duplicate["variants"][0])
        with self.assertRaises(ValueError):
            Catalog.from_dict(duplicate)
        with self.assertRaises(ValueError):
            Catalog.from_bytes(b'{"schema_version":2,"schema_version":2,"variants":[],"default_selection":[]}')
        empty = Catalog.from_dict({"schema_version": 2, "variants": [], "default_selection": []})
        self.assertEqual(compose_bytes(ini_bytes({"key": "값"}), empty, {}, []), ini_bytes({"key": "값"}))

    def test_ini_rejects_invalid_utf8_duplicate_keys_and_empty_base(self):
        for data in (b"\xff", b"a=one\na=two\n", b"", b"a=bad\rvalue\n", b" a=value\n", b"\x1ca=value\n"):
            with self.subTest(data=data):
                with self.assertRaises((ValueError, UnicodeError)):
                    read_ini_bytes(data)
        self.assertEqual(read_ini_bytes(b"", allow_empty=True), {})
        self.assertEqual(read_ini_bytes(b"\xef\xbb\xbf", allow_empty=True), {})


class FeatureGenerationTest(unittest.TestCase):
    def test_names_are_independent_suffixes_and_do_not_rewrite_base(self):
        source = {
            "vehicle_NameAurora": " Aurora\\n ",
            "vehicle_NameAurora_short": "Aurora",
            "vehicle_NameUntranslated": "Ship",
            "TheCollector_ShipMod_A_VehicleName": "Collectible",
            "zone": "Old zone", "zone2": "Another zone", "untranslated_zone": "English",
        }
        translated = {
            "vehicle_NameAurora": "  오로라\\n ", "vehicle_NameAurora_short": "오로라",
            "TheCollector_ShipMod_A_VehicleName": "수집 함선", "zone": "지명", "zone2": "지명2",
        }
        catalog = Catalog.from_dict({
            "schema_version": 2, "default_selection": [],
            "variants": [
                {"id": "ships_dynamic", "name": "함선", "description": "", "prior": 1, "generator": "ship_names"},
                {"id": "places_dynamic", "name": "지명", "description": "", "prior": 2, "generator": "location_names"},
            ],
        })
        with tempfile.TemporaryDirectory() as directory:
            locations = Path(directory) / "locations.txt"
            locations.write_text("# comment\nzone=Override\nzone2\nuntranslated_zone\nmissing\n", encoding="utf-8-sig")
            parts = generate_features(catalog, GenerationContext(source, translated, locations_path=locations))
        self.assertEqual(read_ini_bytes(parts["ships_dynamic"]), {
            "TheCollector_ShipMod_A_VehicleName": " [Collectible]",
            "vehicle_NameAurora": " [Aurora]",
        })
        self.assertEqual(read_ini_bytes(parts["places_dynamic"]), {
            "zone": " [Override]", "zone2": " [Another zone]",
        })
        base = ini_bytes(build_game_data(translated, source, {}))
        output = read_ini_bytes(compose_bytes(base, catalog, parts, ["ships_dynamic"]))
        self.assertEqual(output["vehicle_NameAurora"], "  오로라\\n  [Aurora]")
        self.assertEqual(output["zone"], "지명")
        self.assertEqual(output["vehicle_NameUntranslated"], "Ship")

    def test_mission_features_do_not_leak_other_rewards(self):
        context = builder._MissionContext(
            "mission_title", "번역 제목", True, True, True, False, False,
            [1250], ["mission_desc"], [(1250, -300, "Rank", "Stanton", "3/7")], 30, 10,
        )
        aggregate = builder.AggregatedVariantData(
            "mission_desc", "번역 본문", ["일반"], SpawnBreakdown(), ["3/7"],
            [(1250, -300, "Rank", "Stanton", "3/7")], [], True, True, 1.0,
            [SimpleNamespace(has_bp=True, system_name="Stanton")],
        )
        names = {"bp": "청사진", "rep": "평판", "cd": "쿨다운", "detail": "미션 상세 정보", "item_reward": "아이템 보상"}
        expected = {"bp": "청사진 부품", "rep": "+1,250", "cd": "30분", "detail": "미션 종류", "item_reward": "보상 아이템"}
        forbidden = {
            "bp": ["보상 아이템", "재수행 대기", "+1,250"],
            "rep": ["보상 아이템", "재수행 대기", "청사진 부품"],
            "cd": ["보상 아이템", "청사진 부품", "+1,250"],
            "detail": ["보상 아이템", "청사진 부품", "+1,250", "재수행 대기"],
            "item_reward": ["청사진 부품", "+1,250", "재수행 대기"],
        }
        for flag in names:
            with self.subTest(feature=flag):
                text_builder = builder.MissionTextBuilder(
                    set(FIELDS[flag]), mxml._DEFAULT_MISSION_HEADERS, "평판",
                    mission_blueprints={"mission_title": {"Stanton": {"Tier": ["청사진 부품"]}}},
                    mission_items={"mission_title": ["보상 아이템"]}, section_title=names[flag],
                )
                title = text_builder.build_title(context)
                description = text_builder.build_description(context, aggregate)
                self.assertIn(expected[flag], description)
                self.assertEqual(description.count(f"<EM3>{names[flag]}</EM3>"), 1)
                self.assertNotIn("번역 본문", description)
                self.assertNotIn("<EM3>임무 정보</EM3>", description)
                for other in forbidden[flag]:
                    self.assertNotIn(other, title + description)
        empty = builder.MissionTextBuilder(set(), mxml._DEFAULT_MISSION_HEADERS, "평판",
                                          mission_items={"mission_title": ["아이템"]})
        self.assertEqual(empty.build_description(context, aggregate), "")

    def test_entity_suffix_does_not_extract_from_translated_body(self):
        separator = "\\n\\n<EM3>평판</EM3>\\n"
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "one.xml").write_text('<Entity loc="known"/>', encoding="utf-8")
            (root / "two.xml").write_text('<Entity loc="unknown"/>', encoding="utf-8")
            patches = entities.scan_entity_dir(
                root, lambda element: "새 정보", loc={"known": "본문" + separator + "예전 정보"},
                loc_key_fn=lambda element: element.get("loc"), separator=separator, append_only=True,
            )
        self.assertEqual(patches, {"known": separator + "새 정보"})


if __name__ == "__main__":
    unittest.main()
