import copy
import json
from pathlib import Path
import sys
import tempfile
import unittest
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scini.features import Catalog, compose_bytes, ini_bytes, read_ini_bytes
from scini.feature_generators import (
    FIELDS,
    MISSION_PREPARED_STATE_KEY,
    GenerationContext,
    generate_features,
    validate_generators,
)
from scini.parser import build_game_data
from scini.missions import _blueprints as blueprints
from scini.missions import _builder as builder
from scini.missions import _contracts as contracts
from scini.missions import _entities as entities
from scini.missions import _mission_xml as mxml
from scini.missions import _spawns as spawns_mod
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
            locations = Path(directory) / "tools" / "locations.txt"
            locations.parent.mkdir(parents=True)
            locations.write_text("# comment\nzone=Override\nzone2\nuntranslated_zone\nmissing\n", encoding="utf-8-sig")
            parts = generate_features(catalog, GenerationContext(source, translated, repo_root=Path(directory)))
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

    def test_chance_based_bp_title_tag_and_single_variant_note(self):
        variants_chance = [
            contracts.MissionVariant(
                system_name="스탠턴", desc_key="m_desc", has_bp=True, bp_chance=0.25,
                bp_variant_name="Rayari_Stanton",
            ),
        ]
        ctx = builder._build_mission_context(
            "m_title", variants_chance, {"m_title": "채집 임무"},
            {"m_title": {"스탠턴": {("p1",): ("", ["아이템A"])}}},
            set(), {},
        )
        tb = builder.MissionTextBuilder(
            set(FIELDS["bp"]), mxml._DEFAULT_MISSION_HEADERS, "평판",
            mission_blueprints={"m_title": {"스탠턴": {("p1",): ("", ["아이템A"])}}},
            section_title="청사진",
        )
        self.assertEqual(tb.build_title(ctx), " <EM4>[BP?]</EM4>")

        variants_partial = [
            contracts.MissionVariant(
                system_name="닉스", desc_key="m_desc", has_bp=True, bp_chance=1.0,
                bp_variant_name="BountyHuntersGuild_Bounties_Nyx_Career",
            ),
            contracts.MissionVariant(
                system_name="스탠턴", desc_key="m_desc", has_bp=False, bp_chance=0.0,
                bp_variant_name="BountyHuntersGuild_Bounties_Stanton_Career",
            ),
        ]
        ctx_partial = builder._build_mission_context(
            "m_title", variants_partial, {"m_title": "현상금"},
            {"m_title": {"닉스": {("p1",): ("", ["아이템A"])}}},
            set(), {},
        )
        agg_partial = builder._aggregate_variant_data(variants_partial, "m_desc", {"m_desc": "설명"})
        desc_partial = tb.build_description(ctx_partial, agg_partial)
        self.assertEqual(tb.build_title(ctx_partial), " <EM4>[BP?]</EM4>")
        self.assertIn("<EM4>청사진 확률:</EM4> 100% (Nyx 한정)", desc_partial)
        self.assertIn("<EM4>? = Nyx 버전 임무 보상</EM4>", desc_partial)

    def test_distinct_blueprint_pools_disambiguate_and_sort_deterministically(self):
        pools = {
            "m_title": {
                "스탠턴": {
                    ("pool_b",): ("", ["프리즘 샷건", "헬멧"]),
                    ("pool_a",): ("", ["P8-AR 소총", "팔라티노 갑옷"]),
                }
            }
        }
        ctx = builder._MissionContext(
            "m_title", "연구 자원", True, True, True, False, False,
            [], ["m_desc"], [],
        )
        agg = builder.AggregatedVariantData(
            "m_desc", "설명", ["일반"], spawns_mod.empty_spawn_breakdown(), [],
            [], [], True, True, 1.0,
            [SimpleNamespace(has_bp=True, system_name="스탠턴")],
        )
        tb = builder.MissionTextBuilder(
            set(FIELDS["bp"]), mxml._DEFAULT_MISSION_HEADERS, "평판",
            mission_blueprints=pools, section_title="청사진",
        )
        section = tb.build_blueprint_section(ctx, agg)
        self.assertIn("<EM4>[스탠턴, P8-AR 소총 세트]</EM4>", section)
        self.assertIn("<EM4>[스탠턴, 프리즘 샷건 세트]</EM4>", section)
        self.assertLess(section.index("P8-AR 소총 세트"), section.index("프리즘 샷건 세트"))

    def test_blueprint_fuel_nozzle_alias_and_english_component_tag(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            scitem_dir = root / "entities/scitem/ships/shieldgenerators"
            scitem_dir.mkdir(parents=True)
            (scitem_dir / "shld_mil_s1.xml").write_text(
                '<Entity __ref="ec-shld">'
                '<Localization Name="@item_Name_Shld" Description="@item_Desc_Shld"/>'
                '</Entity>',
                encoding="utf-8",
            )
            weapons_dir = root / "entities/scitem/weapons/fps_weapons"
            weapons_dir.mkdir(parents=True)
            (weapons_dir / "rifle.xml").write_text(
                '<Entity __ref="ec-rifle">'
                '<Localization Name="@item_Name_Rifle" Description="@item_Desc_Rifle"/>'
                '</Entity>',
                encoding="utf-8",
            )
            pool_dir = root / "crafting/blueprintrewards"
            bp_dir = root / "crafting/blueprints/crafting"
            pool_dir.mkdir(parents=True)
            bp_dir.mkdir(parents=True)
            (bp_dir / "bp_craft_shld_mil_s1.xml").write_text(
                '<Blueprint __ref="bp-shld">'
                '<CraftingProcess __polymorphicType="CraftingProcess_Creation" entityClass="ec-shld"/>'
                '</Blueprint>',
                encoding="utf-8",
            )
            (bp_dir / "bp_craft_nozzle_fuelgiver_grin_nozzlefast.xml").write_text(
                '<Blueprint __ref="bp-nozzle"/>',
                encoding="utf-8",
            )
            (pool_dir / "bp_rewards_test.xml").write_text(
                '<Pool __ref="pool-1">'
                '<BlueprintReward blueprintRecord="bp-shld"/>'
                '<BlueprintReward blueprintRecord="bp-nozzle"/>'
                '</Pool>',
                encoding="utf-8",
            )

            en_loc = {
                "item_Name_Shld": "S1 Palisade",
                "item_Desc_Shld": "Size: 1\\nGrade: A\\nClass: Military",
                "item_Name_Rifle": "P8-AR",
                "item_Desc_Rifle": "Size: 1\\nGrade: A\\nClass: Military",
                "item_Name_NozzleFast": "Norfield",
                "item_Desc_NozzleFast": "Item Type: Fuel Nozzle",
            }
            ko_loc = {
                "item_Name_Shld": "S1 팰리세이드",
                "item_Desc_Shld": "크기: 1\\n등급: A\\n분류: 군용",
                "item_Name_Rifle": "P8-AR 소총",
                "item_Desc_Rifle": "크기: 1",
                "item_Name_NozzleFast": "노필드",
                "item_Desc_NozzleFast": "아이템 유형: 연료 노즐",
            }
            _, names, by_stem, tags = entities.build_scitem_lookups(
                root / "entities/scitem", ko_loc, english_loc=en_loc,
            )
            fallback_tags = entities.bare_type_name_tag_lookup(en_loc, ko_loc)
            self.assertIn("ec-shld", tags)
            self.assertNotIn("ec-rifle", tags)
            pools, pool_names = blueprints.build_blueprint_pool_lookup(
                pool_dir, bp_dir, names,
                entity_names_by_filename=by_stem,
                entity_name_tags=tags,
                name_tag_placement="append",
                loc=ko_loc,
                name_fallback_tags=fallback_tags,
            )
            self.assertEqual(pool_names["pool-1"], "test")
            self.assertIn("팰리세이드 [군용-S1-A]", pools["pool-1"])
            self.assertIn("Norfield [노즐]", pools["pool-1"])

    def test_end_to_end_mission_fixes_from_smart_citizen(self):
        with tempfile.TemporaryDirectory() as directory:
            df = Path(directory)
            rec = df / "libs/foundry/records"
            (rec / "entities/scitem/misc").mkdir(parents=True)
            (rec / "entities/scitem/misc/reward_item.xml").write_text(
                '<Entity __ref="item-1"><Localization Name="@item_Name_Key"/></Entity>',
                encoding="utf-8",
            )
            (rec / "reputation/rewards/missionrewards_reputation").mkdir(parents=True)
            (rec / "reputation/rewards/missionrewards_reputation/rep1.xml").write_text(
                '<Rep __ref="rep-pos" reputationAmount="1500"/>', encoding="utf-8",
            )
            (rec / "reputation/standings").mkdir(parents=True)
            (rec / "reputation/standings/sec0.xml").write_text(
                '<Standing __ref="st-sec" displayName="@RepStanding_Security_Rank0"/>',
                encoding="utf-8",
            )
            (rec / "crafting/blueprintrewards").mkdir(parents=True)
            (rec / "crafting/blueprints/crafting").mkdir(parents=True)
            (rec / "contracts/contractgenerator").mkdir(parents=True)
            (rec / "contracts/contractgenerator/foxwell.xml").write_text(
                '<Root>'
                '<ContractGeneratorHandler_Career debugName="Foxwell_Stanton">'
                '  <introContracts>'
                '    <Contract debugName="Intro_FPS">'
                '      <SpawnDescription_NPC_Group Name="Attackers">'
                '        <autoSpawnSettings maxSpawns="4.0"/>'
                '      </SpawnDescription_NPC_Group>'
                '    </Contract>'
                '  </introContracts>'
                '  <CareerContract debugName="Foxwell_Stanton_Probe" minStanding="st-sec">'
                '    <ContractStringParam param="Title" value="@m_probe_title"/>'
                '    <ContractStringParam param="Description" value="@m_probe_desc"/>'
                '    <ContractResult_LegacyReputation>'
                '      <contractResultReputationAmounts reward="rep-pos"/>'
                '    </ContractResult_LegacyReputation>'
                '    <ContractResult_Item entityClass="item-1"/>'
                '    <subContracts>'
                '      <SubContract>'
                '        <ContractStringParam param="Title" value="@m_sub_title"/>'
                '        <ContractStringParam param="Description" value="@m_sub_desc"/>'
                '      </SubContract>'
                '    </subContracts>'
                '  </CareerContract>'
                '  <CareerContract debugName="Foxwell_Ace_Combat">'
                '    <ContractStringParam param="Title" value="@m_ace_title"/>'
                '    <ContractStringParam param="Description" value="@m_ace_desc"/>'
                '    <SpawnDescription_ShipGroup Name="AcePilotShip">'
                '      <SpawnDescription_Ship concurrentAmount="1.0"/>'
                '    </SpawnDescription_ShipGroup>'
                '    <SpawnDescription_ShipGroup Name="Turrets">'
                '      <SpawnDescription_Ship concurrentAmount="2.0"/>'
                '    </SpawnDescription_ShipGroup>'
                '  </CareerContract>'
                '  <CareerContract debugName="Collide_Contract">'
                '    <ContractStringParam param="Title" value="@m_collide"/>'
                '    <ContractStringParam param="Description" value="@m_collide"/>'
                '    <ContractResult_LegacyReputation>'
                '      <contractResultReputationAmounts reward="rep-pos"/>'
                '    </ContractResult_LegacyReputation>'
                '  </CareerContract>'
                '  <CareerContract debugName="Hidden_Contract" notForRelease="1">'
                '    <ContractStringParam param="Title" value="@m_hidden_title"/>'
                '    <ContractStringParam param="Description" value="@m_hidden_desc"/>'
                '    <ContractResult_LegacyReputation>'
                '      <contractResultReputationAmounts reward="rep-pos"/>'
                '    </ContractResult_LegacyReputation>'
                '  </CareerContract>'
                '</ContractGeneratorHandler_Career>'
                '</Root>',
                encoding="utf-8",
            )
            (rec / "missionbroker/pu_missions").mkdir(parents=True)
            (rec / "missionbroker/pu_missions/salvage_lawful.xml").write_text(
                '<Mission title="@m_salv_title" description="@m_salv_desc">'
                '  <SpawnDescription_ShipGroup Name="SalvageableShip">'
                '    <SpawnDescription_Ship concurrentAmount="1"/>'
                '  </SpawnDescription_ShipGroup>'
                '</Mission>',
                encoding="utf-8",
            )
            (rec / "missionbroker/pu_missions/salvage_unlawful.xml").write_text(
                '<Mission title="@m_salv_title" description="@m_salv_desc">'
                '  <SpawnDescription_ShipGroup Name="SalvageableShip">'
                '    <SpawnDescription_Ship concurrentAmount="1"/>'
                '  </SpawnDescription_ShipGroup>'
                '  <SpawnDescription_ShipGroup Name="PirateWave">'
                '    <SpawnDescription_Ship concurrentAmount="3"/>'
                '  </SpawnDescription_ShipGroup>'
                '</Mission>',
                encoding="utf-8",
            )

            base_ini = {
                "item_Name_Key": "보상 방어구",
                "RepStanding_Security_Rank0": "보안 수습",
                "RepScope_Security_Name": "보안",
                "m_probe_title": "위성 탐지",
                "m_probe_desc": "위성을 스캔하세요.",
                "m_sub_title": "후속 위성 탐지",
                "m_sub_desc": "후속 위성을 스캔하세요.",
                "m_ace_title": "에이스 격추",
                "m_ace_desc": "에이스 파일럿을 격추하세요.",
                "m_collide": "충돌 임무",
                "m_hidden_title": "미출시 임무",
                "m_hidden_desc": "미출시 설명",
                "m_salv_title": "샐비징",
                "m_salv_desc": "선체를 회수하세요.",
            }

            rep_out = builder.build_mission_rewards(
                df, base_ini, mdf=list(FIELDS["rep"]), section_title="평판", english_ini=base_ini,
            )
            self.assertIn("(보안)", rep_out["m_probe_desc"])
            self.assertEqual(rep_out["m_collide"], " <EM4>[1,500 평판]</EM4>")
            self.assertNotIn("m_hidden_title", rep_out)

            detail_out = builder.build_mission_rewards(
                df, base_ini, mdf=list(FIELDS["detail"]), section_title="미션 상세 정보", english_ini=base_ini,
            )
            # Intro contract's Attackers must NOT leak onto Foxwell_Stanton_Probe
            self.assertNotIn("공격병", detail_out["m_probe_desc"])
            self.assertIn("<EM4>전투 유형:</EM4>", detail_out["m_probe_desc"])
            # Ace Pilot tag & line + Turrets line on contractgen mission
            self.assertEqual(detail_out["m_ace_title"], " <EM4>[ACE]</EM4>")
            self.assertIn("<EM4>에이스 파일럿:</EM4> 있음", detail_out["m_ace_desc"])
            self.assertIn("<EM4>터렛:</EM4> 2 (적)", detail_out["m_ace_desc"])
            # Ambiguous pu_missions hostiles suppressed while friendly kept (#165)
            self.assertIn("샐비징 대상 함선 x1", detail_out["m_salv_desc"])
            self.assertNotIn("해적", detail_out["m_salv_desc"])

            item_out = builder.build_mission_rewards(
                df, base_ini, mdf=list(FIELDS["item_reward"]), section_title="아이템 보상", english_ini=base_ini,
            )
            self.assertIn("- 보상 방어구", item_out["m_probe_desc"])
            self.assertIn("- 보상 방어구", item_out["m_sub_desc"])

            # Shared preparation via generate_features produces identical output in one scan
            catalog = Catalog.from_dict({
                "schema_version": 2,
                "default_selection": ["rep", "detail", "item_reward"],
                "variants": [
                    {"id": "rep", "name": "평판", "description": "", "prior": 20, "generator": "mission", "flags": ["rep"]},
                    {"id": "detail", "name": "미션 상세 정보", "description": "", "prior": 40, "generator": "mission", "flags": ["detail"]},
                    {"id": "item_reward", "name": "아이템 보상", "description": "", "prior": 45, "generator": "mission", "flags": ["item_reward"]},
                ],
            })
            ctx = GenerationContext(base_ini, base_ini, dataforge_dir=df)
            generated = generate_features(catalog, ctx)
            self.assertEqual(read_ini_bytes(generated["rep"], allow_empty=True), rep_out)
            self.assertEqual(read_ini_bytes(generated["detail"], allow_empty=True), detail_out)
            self.assertEqual(read_ini_bytes(generated["item_reward"], allow_empty=True), item_out)
            self.assertTrue(ctx.has_state(MISSION_PREPARED_STATE_KEY))

    def test_component_labels_generator_and_flag_validation(self):
        with tempfile.TemporaryDirectory() as directory:
            df = Path(directory)
            rec = df / "libs/foundry/records"
            (rec / "entities/scitem/ships/shieldgenerator").mkdir(parents=True)
            (rec / "entities/scitem/ships/shieldgenerator/shld_mil_s2.xml").write_text(
                '<Entity __ref="ec-shld-s2">'
                '<Localization Name="@item_NameSHLD_Mil_S2" Description="@item_Desc_SHLD_Mil_S2"/>'
                '</Entity>',
                encoding="utf-8",
            )
            (rec / "entities/scitem/ships/shieldgenerator/shld_cap_s4.xml").write_text(
                '<Entity __ref="ec-shld-s4">'
                '<Localization Name="@item_NameSHLD_Cap_S4" Description="@item_DescSHLD_Cap_S4"/>'
                '</Entity>',
                encoding="utf-8",
            )
            (rec / "entities/scitem/ships/quantumdrive").mkdir(parents=True)
            (rec / "entities/scitem/ships/quantumdrive/qdrv_s3.xml").write_text(
                '<Entity __ref="ec-qdrv-s3">'
                '<Localization Name="@item_nameQDRV_S3_SCItem" Description="@item_descQDRV_S3_SCItem"/>'
                '</Entity>',
                encoding="utf-8",
            )
            (rec / "entities/scitem/weapons/fps_weapons").mkdir(parents=True)
            (rec / "entities/scitem/weapons/fps_weapons/rifle.xml").write_text(
                '<Entity __ref="ec-rifle">'
                '<Localization Name="@item_Name_Rifle" Description="@item_Desc_Rifle"/>'
                '</Entity>',
                encoding="utf-8",
            )

            source = {
                "item_NameSHLD_Mil_S2": "FR-76",
                "item_NameSHLD_Mil_S2_short": "FR-76",
                "item_Desc_SHLD_Mil_S2": "Item Type: Shield Generator\\nSize: 2\\nGrade: A\\nClass: Military",
                "item_NameSHLD_Cap_S4": "Idris Shield",
                "item_DescSHLD_Cap_S4": "Item Type: Shield Generator\\nSize: 4",
                "item_nameQDRV_S3_SCItem": "TS-2",
                "item_NameQDRV_S3": "TS-2",
                "item_Name_QDRV_S3": "TS-2",
                "item_descQDRV_S3_SCItem": "Size: 3\\nGrade: A\\nClass: Military",
                "item_Name_COOL_Civ": "Snowpack",
                "item_Desc_COOL_Civ": "Size: 1\\nGrade: C\\nClass: Civilian",
                "item_Name_POWR_VNCL": "Vanduul Power",
                "item_Desc_POWR_VNCL": "Size: 1\\nClass: Military",
                "item_Name_Station": "Crafting Station",
                "item_Desc_Station": "Class: Industrial",
                "item_Name_Rifle": "P8-AR",
                "item_Desc_Rifle": "Size: 1\\nClass: Ballistic",
            }
            translated = {
                "item_NameSHLD_Mil_S2": "FR-76 실드",
                "item_NameSHLD_Mil_S2_short": "FR-76",
                "item_Name_COOL_Civ": "스노우팩",
            }
            catalog = Catalog.from_dict({
                "schema_version": 2,
                "default_selection": [],
                "variants": [
                    {
                        "id": "comp",
                        "name": "부품",
                        "description": "부품 이름에 등급과 사이즈 클래스를 표시합니다.",
                        "prior": 70,
                        "generator": "component_labels",
                        "flags": ["comp"],
                    },
                ],
            })
            parts = generate_features(catalog, GenerationContext(source, translated, dataforge_dir=df))
            entries = read_ini_bytes(parts["comp"])
            self.assertEqual(entries, {
                "item_NameSHLD_Mil_S2": " [군용/S2/A]",
                "item_NameSHLD_Mil_S2_short": " [군용/S2/A]",
                "item_NameSHLD_Cap_S4": " [실드/S4]",
                "item_nameQDRV_S3_SCItem": " [군용/S3/A]",
                "item_NameQDRV_S3": " [군용/S3/A]",
                "item_Name_QDRV_S3": " [군용/S3/A]",
                "item_Name_COOL_Civ": " [민간/S1/C]",
                "item_Name_POWR_VNCL": " [군용/S1]",
            })
            base = ini_bytes(build_game_data(translated, source, {}))
            composed = read_ini_bytes(compose_bytes(base, catalog, parts, ["comp"]))
            self.assertEqual(composed["item_NameSHLD_Mil_S2"], "FR-76 실드 [군용/S2/A]")
            self.assertEqual(composed["item_Name_POWR_VNCL"], "Vanduul Power [군용/S1]")
            self.assertEqual(composed["item_Name_Rifle"], "P8-AR")
            self.assertEqual(composed["item_Name_Station"], "Crafting Station")

            for bad_flags in ([], ["unknown"]):
                bad_catalog = Catalog.from_dict({
                    "schema_version": 2,
                    "default_selection": [],
                    "variants": [{
                        "id": "comp",
                        "name": "부품",
                        "description": "",
                        "prior": 70,
                        "generator": "component_labels",
                        "flags": bad_flags,
                    }],
                })
                with self.assertRaises(ValueError):
                    validate_generators(bad_catalog)

    def test_unified_mission_text_builder_and_label_constants(self):
        self.assertEqual(mxml.classify_mission_engagement(None), mxml._ENGAGEMENT_TYPES["ship"])
        self.assertEqual(mxml.classify_mission_engagement("mission_fps_bunker"), mxml._ENGAGEMENT_TYPES["fps"])
        self.assertEqual(
            mxml.classify_mission_engagement("mission_fps_salvage"),
            mxml._ENGAGEMENT_TYPES["fps_and_ship"],
        )
        self.assertEqual(
            entities._mining_laser_tag("Size: 2", "laser_s2"),
            f"[{entities._COMPONENT_CLASSES['MiningLaser']}-S2]",
        )
        self.assertEqual(
            entities._mining_laser_tag("", "mining_laser_s1"),
            f"[{entities._COMPONENT_CLASSES['MiningLaser']}-S1]",
        )

        breakdown = spawns_mod.empty_spawn_breakdown()
        spawns_mod.add_spawn(breakdown, spawns_mod.SPAWN_HOSTILE, spawns_mod._SPAWN_LABELS["ace_pilot"], 1)
        spawns_mod.add_spawn(breakdown, spawns_mod.SPAWN_FRIENDLY, "아군 함선", 2)
        entry = builder._ParsedMissionEntry(
            key="m_fps_desc",
            engagement=mxml.classify_mission_engagement("m_fps_desc"),
            flags=(mxml._MISSION_FLAGS["linked"],),
            difficulty="전투 3/7",
            rep_xp=750,
            spawns=breakdown,
            turret_info="2 (적)",
        )
        tb = builder.MissionTextBuilder(
            set(FIELDS["detail"]) | set(FIELDS["rep"]),
            mxml._DEFAULT_MISSION_HEADERS,
            mxml._DEFAULT_REP_XP_LABEL,
            section_title="미션 상세 정보",
        )
        rendered = tb.build_parsed_entry(entry, ambiguous=False)
        self.assertTrue(rendered.startswith("\\n\\n<EM3>미션 상세 정보</EM3>\\n"))
        self.assertIn(f"<EM4>{builder._DETAIL_LABELS['engagement_type']}:</EM4> FPS", rendered)
        self.assertIn(f"<EM4>{builder._DETAIL_LABELS['mission_type']}:</EM4> 연속", rendered)
        self.assertIn(f"<EM4>{builder._DETAIL_LABELS['difficulty']}:</EM4> 전투 3/7", rendered)
        self.assertIn(f"<EM4>{builder._DETAIL_LABELS['ace']}:</EM4> 있음", rendered)
        self.assertIn(f"<EM4>{builder._DETAIL_LABELS['turrets']}:</EM4> 2 (적)", rendered)
        self.assertIn("<EM4>평판:</EM4> +750", rendered)

        ambiguous_rendered = tb.build_parsed_entry(entry, ambiguous=True)
        self.assertNotIn(builder._DETAIL_LABELS["ace"], ambiguous_rendered)
        self.assertIn("아군 함선 x2", ambiguous_rendered)

    def test_handler_params_intro_comma_p_and_guild_reputation(self):
        with tempfile.TemporaryDirectory() as directory:
            df = Path(directory)
            rec = df / "libs/foundry/records"
            (rec / "entities/scitem/misc").mkdir(parents=True)
            (rec / "reputation/rewards/missionrewards_reputation").mkdir(parents=True)
            (rec / "reputation/rewards/factionreprewardvalues").mkdir(parents=True)
            (rec / "reputation/rewards/guildreprewardvalues").mkdir(parents=True)
            (rec / "reputation/scopes").mkdir(parents=True)
            (rec / "reputation/standings").mkdir(parents=True)
            (rec / "factions/factionreputation").mkdir(parents=True)
            (rec / "crafting/blueprintrewards").mkdir(parents=True)
            (rec / "crafting/blueprints/crafting").mkdir(parents=True)
            (rec / "contracts/contractgenerator").mkdir(parents=True)
            (rec / "missionbroker/pu_missions").mkdir(parents=True)

            (rec / "reputation/rewards/missionrewards_reputation/rep_100.xml").write_text(
                '<Rep __ref="rep-100" reputationAmount="100"/>', encoding="utf-8",
            )
            (rec / "reputation/rewards/missionrewards_reputation/rep_200.xml").write_text(
                '<Rep __ref="rep-200" reputationAmount="200"/>', encoding="utf-8",
            )
            (rec / "reputation/rewards/missionrewards_reputation/rep_fail.xml").write_text(
                '<Rep __ref="rep-fail" reputationAmount="-50"/>', encoding="utf-8",
            )
            (rec / "reputation/rewards/missionrewards_reputation/rep_opp.xml").write_text(
                '<Rep __ref="rep-opp" reputationAmount="-190500"/>', encoding="utf-8",
            )
            (rec / "reputation/rewards/factionreprewardvalues/factionrepreward_medium.xml").write_text(
                '<Rep __ref="fac-med" reputationAmount="175"/>', encoding="utf-8",
            )
            (rec / "reputation/rewards/guildreprewardvalues/guildrepreward_medium.xml").write_text(
                '<Rep __ref="guild-med" reputationAmount="150"/>', encoding="utf-8",
            )
            (rec / "reputation/scopes/reputationscope_guild.xml").write_text(
                '<Scope __ref="scope-guild"/>', encoding="utf-8",
            )
            (rec / "factions/factionreputation/factionreputation_unlawful_headhunters.xml").write_text(
                '<FactionReputation __ref="fac-hh" displayName="@HeadHunters_RepUI_Name"/>',
                encoding="utf-8",
            )
            (rec / "contracts/contractgenerator/adagio_test.xml").write_text(
                '<Root>'
                '<ContractGeneratorHandler_Career debugName="Adagio_Lawful_Salvage_Stanton_Career">'
                '  <contractParams>'
                '    <ContractStringParam param="Title" value="@SalvageContractor_Title"/>'
                '    <ContractStringParam param="Description" value="@SalvageContractor_Description"/>'
                '  </contractParams>'
                '  <introContracts>'
                '    <Contract debugName="Adaigo_Stanton1_Lawful_Salvage_Intro">'
                '      <ContractResult_LegacyReputation>'
                '        <missionResults><Bool value="1"/><Bool value="0"/><Bool value="0"/></missionResults>'
                '        <contractResultReputationAmounts reputationScope="scope-standing" reward="rep-100"/>'
                '      </ContractResult_LegacyReputation>'
                '    </Contract>'
                '  </introContracts>'
                '  <contracts>'
                '    <CareerContract debugName="Adaigo_Stanton1_Lawful_Salvage_Hard">'
                '      <ContractStringParam param="Description" value="@SalvageContractor_Difficulty_Hard"/>'
                '      <ContractResult_LegacyReputation>'
                '        <missionResults><Bool value="1"/><Bool value="0"/><Bool value="0"/></missionResults>'
                '        <contractResultReputationAmounts reputationScope="scope-standing" reward="rep-200"/>'
                '      </ContractResult_LegacyReputation>'
                '    </CareerContract>'
                '    <CareerContract debugName="Adaigo_Pyro_Lawful_Salvage_Hard">'
                '      <ContractStringParam param="Description" value="@SalvageContractor_Difficulty_Hard"/>'
                '      <ContractResult_LegacyReputation>'
                '        <missionResults><Bool value="1"/><Bool value="0"/><Bool value="0"/></missionResults>'
                '        <contractResultReputationAmounts reputationScope="scope-standing" reward="rep-200"/>'
                '      </ContractResult_LegacyReputation>'
                '    </CareerContract>'
                '  </contracts>'
                '</ContractGeneratorHandler_Career>'
                '<ContractGeneratorHandler_Career debugName="Adagio_CareerBoard_Global">'
                '  <contracts>'
                '    <CareerContract debugName="CB_URW_G_Adagio_SSalvage_Medium">'
                '      <ContractStringParam param="Title" value="@Adagio_BuyIn_M_Title"/>'
                '      <ContractStringParam param="Description" value="@Adagio_BuyIn_M_Desc"/>'
                '      <ContractResult_LegacyReputation>'
                '        <missionResults><Bool value="1"/><Bool value="0"/><Bool value="0"/></missionResults>'
                '        <contractResultReputationAmounts reputationScope="scope-guild" reward="guild-med"/>'
                '      </ContractResult_LegacyReputation>'
                '      <ContractResult_LegacyReputation>'
                '        <missionResults><Bool value="1"/><Bool value="0"/><Bool value="0"/></missionResults>'
                '        <contractResultReputationAmounts reputationScope="scope-standing" reward="fac-med"/>'
                '      </ContractResult_LegacyReputation>'
                '      <ContractResult_LegacyReputation>'
                '        <missionResults><Bool value="1"/><Bool value="0"/><Bool value="0"/></missionResults>'
                '        <contractResultReputationAmounts factionReputation="fac-hh" reputationScope="scope-standing" reward="rep-opp"/>'
                '      </ContractResult_LegacyReputation>'
                '      <ContractResult_LegacyReputation>'
                '        <missionResults><Bool value="0"/><Bool value="0"/><Bool value="1"/></missionResults>'
                '        <contractResultReputationAmounts reputationScope="scope-standing" reward="rep-fail"/>'
                '      </ContractResult_LegacyReputation>'
                '    </CareerContract>'
                '  </contracts>'
                '</ContractGeneratorHandler_Career>'
                '<ContractGeneratorHandler_LinearSeries debugName="Eckhart_Linear">'
                '  <contracts>'
                '    <Contract debugName="Linear_01">'
                '      <ContractStringParam param="Title" value="@Linear_Title"/>'
                '      <ContractStringParam param="Description" value="@Linear_Desc"/>'
                '      <ContractResult_LegacyReputation>'
                '        <contractResultReputationAmounts reward="rep-100"/>'
                '      </ContractResult_LegacyReputation>'
                '    </Contract>'
                '  </contracts>'
                '</ContractGeneratorHandler_LinearSeries>'
                '</Root>',
                encoding="utf-8",
            )
            (rec / "missionbroker/pu_missions/pu_comma_p.xml").write_text(
                '<Mission title="@PU_CommaP_Title" description="@PU_CommaP_Desc">'
                '  <missionResultReputationRewards>'
                '    <SReputationAmountListParams>'
                '      <SReputationAmountParams reputationScope="scope-standing" reward="rep-200"/>'
                '    </SReputationAmountListParams>'
                '  </missionResultReputationRewards>'
                '</Mission>',
                encoding="utf-8",
            )

            base_ini = {
                "HeadHunters_RepUI_Name": "헤드헌터즈",
                "SalvageContractor_Title": "~mission(Contractor|SalvageContractorTitle)",
                "SalvageContractor_Description": "~mission(Contractor|SalvageContractorDesc)",
                "SalvageContractor_Difficulty_Hard": "대형 인양선 권장.",
                "Adagio_BuyIn_M_Title,P": "신규 인양 권리: ~mission(Ship)",
                "Adagio_BuyIn_M_Desc,P": "인양 설명 ~mission(Ship)",
                "Linear_Title": "연속 임무",
                "Linear_Desc": "연속 임무 설명",
                "PU_CommaP_Title,P": "레거시 ~mission(Target)",
                "PU_CommaP_Desc,P": "레거시 설명 ~mission(Target)",
            }

            rep_out = builder.build_mission_rewards(
                df, base_ini, mdf=list(FIELDS["rep"]), section_title="평판", english_ini=base_ini,
            )
            self.assertEqual(rep_out["SalvageContractor_Title"], " <EM4>[100-200 평판]</EM4>")
            self.assertIn("<EM4>평판:</EM4> +100", rep_out["SalvageContractor_Description"])
            self.assertIn("<EM4>평판:</EM4> +200", rep_out["SalvageContractor_Difficulty_Hard"])
            self.assertNotIn("스탠턴", rep_out["SalvageContractor_Difficulty_Hard"])

            self.assertEqual(
                rep_out["Adagio_BuyIn_M_Title,P"],
                " <EM4>[175 평판 / 길드 150]</EM4>",
            )
            buyin_desc = rep_out["Adagio_BuyIn_M_Desc,P"]
            self.assertIn("<EM4>평판:</EM4> +175", buyin_desc)
            self.assertIn("<EM4>길드 평판:</EM4> +150", buyin_desc)
            self.assertIn("<EM4>실패 패널티</EM4>: -50 평판", buyin_desc)
            self.assertIn("<EM4>성공 시 평판 감소:</EM4> -190,500 (헤드헌터즈)", buyin_desc)
            self.assertNotIn("실패 패널티</EM4>: -190,500", buyin_desc)

            self.assertEqual(rep_out["Linear_Title"], " <EM4>[100 평판]</EM4>")
            self.assertEqual(rep_out["PU_CommaP_Title,P"], " <EM4>[200 평판]</EM4>")
            self.assertIn("<EM4>평판:</EM4> +200", rep_out["PU_CommaP_Desc,P"])


if __name__ == "__main__":
    unittest.main()
