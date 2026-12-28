import copy
import io
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from compose_release import compose_release
from make_release import GAME_RELATIVE, package_release
from scini.features import (
    Catalog, ini_bytes, json_bytes, read_ini_asset_bytes, read_json_bytes,
    sha256, validate_manifest, zip_ini_bytes,
)
from verify_release import verify


class ReleaseFormatTest(unittest.TestCase):
    @staticmethod
    def archive(entries):
        output = io.BytesIO()
        with zipfile.ZipFile(output, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            for name, data in entries:
                archive.writestr(name, data)
        return output.getvalue()

    @staticmethod
    def replace_asset(root, identifier, name, payload):
        manifest = read_json_bytes((root / "release/build-manifest.json").read_bytes())
        descriptor = manifest["base"] if identifier == "base" else manifest["features"][identifier]
        (root / "release/assets" / descriptor["asset"]).unlink()
        descriptor["asset"] = name
        if name.endswith(".zip"):
            descriptor["asset_sha256"] = sha256(payload)
        else:
            descriptor.pop("asset_sha256", None)
        (root / "release/assets" / name).write_bytes(payload)
        data = json_bytes(manifest)
        (root / "release/build-manifest.json").write_bytes(data)
        (root / "release/assets/sc-ko-test-build-manifest.json").write_bytes(data)
        return manifest

    def prepare(self, root):
        source, translation = b"a=one\nb=two\n", b"[General]\na=uno\n"
        paths = {"Data/Localization/english/global.ini": source, "Weblate/ko/global.ini": translation}
        for relative, data in paths.items():
            destination = root / relative
            destination.parent.mkdir(parents=True, exist_ok=True)
            destination.write_bytes(data)
        catalog = Catalog.from_dict({
            "schema_version": 2, "default_selection": ["addon"],
            "variants": [
                {"id": "addon", "name": "추가", "description": "접미사", "prior": 10, "generator": "ship_names"},
                {"id": "empty", "name": "빈 기능", "description": "", "prior": 20, "generator": "ship_names"},
            ],
        })
        base = ini_bytes({"a": "uno", "b": "two"})
        parts = {"addon": ini_bytes({"a": " [one]"}), "empty": ini_bytes({})}
        metadata = {"target_game_version": "4.10.2", "game_channel": "PTU", "game_build": "123", "data_version": "4102_123"}
        inputs = {path: sha256(data) for path, data in paths.items()}
        return catalog, base, parts, metadata, inputs

    def test_deterministic_dynamic_assets_and_standalone(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            arguments = self.prepare(root)
            manifest = package_release(root, "test", *arguments)
            self.assertEqual(set(manifest["features"]), {"addon", "empty"})
            before = {path.name: path.read_bytes() for path in (root / "release/assets").iterdir()}
            package_release(root, "test", *arguments)
            after = {path.name: path.read_bytes() for path in (root / "release/assets").iterdir()}
            self.assertEqual(before, after)
            verify(root)
            self.assertEqual(manifest["features"]["empty"]["entries"], 0)
            output = compose_release(root, identifiers=["addon"])
            self.assertEqual(output.read_bytes(), ini_bytes({"a": "uno [one]", "b": "two"}))
            compose_release(root, identifiers=[])
            self.assertEqual(output.read_bytes(), arguments[1])
            self.assertEqual(len(after), 6)
            self.assertEqual([name for name in after if name.endswith(".zip")], ["sc-ko-test-base.zip"])
            payload = after["sc-ko-test-base.zip"]
            with zipfile.ZipFile(io.BytesIO(payload)) as archive:
                self.assertEqual(archive.namelist(), ["global.ini"])
                self.assertEqual(archive.read("global.ini"), arguments[1])
            self.assertEqual(manifest["base"]["sha256"], sha256(arguments[1]))
            self.assertEqual(manifest["base"]["asset_sha256"], sha256(payload))

    def test_direct_ini_base_and_zipped_suffix_are_backward_compatible(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            catalog, base, parts, metadata, inputs = self.prepare(root)
            package_release(root, "test", catalog, base, parts, metadata, inputs)
            self.replace_asset(root, "base", "sc-ko-test-base.ini", base)
            payload = self.archive([("docs/readme.txt", b"text"), ("ignored.ini/", b""),
                                    ("nested/FEATURE.INI", parts["addon"])])
            self.replace_asset(root, "addon", "sc-ko-test-addon.zip", payload)
            verify(root)
            output = compose_release(root, identifiers=["addon"])
            self.assertEqual(output.read_bytes(), ini_bytes({"a": "uno [one]", "b": "two"}))

    def test_zip_without_ini_fails_like_a_missing_candidate_file(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for identifier in ("base", "addon"):
                for entries in ([], [("readme.txt", b"text"), ("empty.ini/", b"")]):
                    with self.subTest(identifier=identifier, entries=len(entries)):
                        package_release(root, "test", *self.prepare(root))
                        output = compose_release(root, identifiers=["addon"])
                        previous = output.read_bytes()
                        self.replace_asset(root, identifier, f"sc-ko-test-{identifier}.zip", self.archive(entries))
                        with self.assertRaises(FileNotFoundError):
                            verify(root)
                        with self.assertRaises(FileNotFoundError):
                            compose_release(root, identifiers=["addon"])
                        self.assertEqual(output.read_bytes(), previous)

    def test_invalid_zip_and_multiple_inis_are_errors(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            arguments = self.prepare(root)
            for payload in (b"not a zip", self.archive([("one.ini", arguments[1]), ("two.INI", arguments[1])])):
                with self.subTest(size=len(payload)):
                    package_release(root, "test", *arguments)
                    self.replace_asset(root, "base", "sc-ko-test-base.zip", payload)
                    with self.assertRaises(ValueError):
                        verify(root)

    def test_zip_transport_and_extracted_content_are_both_verified(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            arguments = self.prepare(root)
            package_release(root, "test", *arguments)
            (root / "release/assets/sc-ko-test-base.zip").write_bytes(zip_ini_bytes(ini_bytes({"a": "changed", "b": "two"})))
            with self.assertRaisesRegex(ValueError, "Asset checksum"):
                verify(root)
            self.replace_asset(root, "base", "sc-ko-test-base.zip", zip_ini_bytes(ini_bytes({"a": "changed", "b": "two"})))
            with self.assertRaisesRegex(ValueError, "Asset differs"):
                verify(root)

    def test_zip_requires_transport_hash_and_ini_has_matching_hash(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            arguments = self.prepare(root)
            manifest = package_release(root, "test", *arguments)
            for change in (
                    lambda descriptor: descriptor.pop("asset_sha256"),
                    lambda descriptor: descriptor.update(asset_sha256="invalid"),
                    lambda descriptor: descriptor.update(asset="sc-ko-test-base.tar"),
                    lambda descriptor: descriptor.update(asset="sc-ko-test-base.ini", asset_sha256="0" * 64)):
                candidate = copy.deepcopy(manifest)
                change(candidate["base"])
                with self.assertRaises(ValueError):
                    validate_manifest(candidate, arguments[0])

    def test_asset_uncompressed_size_limit(self):
        data = ini_bytes({"a": "한글" * 40})
        for asset, payload in (("test.ini", data), ("test.zip", zip_ini_bytes(data))):
            with self.subTest(asset=asset):
                with self.assertRaisesRegex(ValueError, "supported size"):
                    read_ini_asset_bytes(payload, asset, ini_limit=20)
                self.assertEqual(read_ini_asset_bytes(payload, asset, ini_limit=len(data)), data)

    def test_corrupted_asset_cannot_overwrite_existing_composition(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            package_release(root, "test", *self.prepare(root))
            output = compose_release(root, identifiers=["addon"])
            before = output.read_bytes()
            (root / "release/assets/sc-ko-test-addon.ini").write_bytes(b"corrupt")
            with self.assertRaises(ValueError):
                verify(root)
            with self.assertRaises(ValueError):
                compose_release(root, identifiers=["addon"])
            self.assertEqual(output.read_bytes(), before)

    def test_bad_generation_does_not_replace_candidate(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            catalog, base, parts, metadata, inputs = self.prepare(root)
            package_release(root, "test", catalog, base, parts, metadata, inputs)
            before = (root / "release/build-manifest.json").read_bytes()
            parts["addon"] = ini_bytes({"unknown": " suffix"})
            with self.assertRaises(ValueError):
                package_release(root, "next", catalog, base, parts, metadata, inputs)
            self.assertEqual((root / "release/build-manifest.json").read_bytes(), before)
            self.assertEqual((root / GAME_RELATIVE).read_bytes(), base)

    def test_removed_features_and_legacy_outputs_leave_current_candidate(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            catalog, base, parts, metadata, inputs = self.prepare(root)
            package_release(root, "test", catalog, base, parts, metadata, inputs)
            legacy = root / "release/variants"
            legacy.mkdir()
            (legacy / "global_all.ini").write_bytes(base)
            (root / "release/features/stale.ini").write_bytes(ini_bytes({"a": " stale"}))
            with self.assertRaises(ValueError):
                verify(root)
            empty = Catalog.from_dict({"schema_version": 2, "default_selection": [], "variants": []})
            package_release(root, "next", empty, base, {}, metadata, inputs)
            verify(root)
            self.assertEqual(list((root / "release/features").iterdir()), [])
            self.assertFalse(legacy.exists())
            self.assertTrue(list((root / "release/local/backups").glob("*/release/variants/global_all.ini")))
            self.assertEqual(len(list((root / "release/assets").iterdir())), 4)

    def test_changed_input_is_detected_before_promotion(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            arguments = self.prepare(root)
            package_release(root, "test", *arguments)
            before = (root / "release/build-manifest.json").read_bytes()
            (root / "Weblate/ko/global.ini").write_bytes(b"[General]\na=changed\n")
            with self.assertRaises(ValueError):
                package_release(root, "next", *arguments)
            self.assertEqual((root / "release/build-manifest.json").read_bytes(), before)

    def test_previous_assets_rotated_to_old_assets(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            arguments = self.prepare(root)

            package_release(root, "v1", *arguments)
            self.assertFalse((root / "release/old_assets").exists())
            v1_assets = {path.name: path.read_bytes() for path in (root / "release/assets").iterdir()}

            package_release(root, "v2", *arguments)
            self.assertTrue((root / "release/old_assets").is_dir())
            old_after_v2 = {path.name: path.read_bytes() for path in (root / "release/old_assets").iterdir()}
            v2_assets = {path.name: path.read_bytes() for path in (root / "release/assets").iterdir()}
            self.assertEqual(old_after_v2, v1_assets)
            self.assertNotEqual(set(v2_assets), set(v1_assets))
            verify(root)

            package_release(root, "v3", *arguments)
            old_after_v3 = {path.name: path.read_bytes() for path in (root / "release/old_assets").iterdir()}
            v3_assets = {path.name: path.read_bytes() for path in (root / "release/assets").iterdir()}
            self.assertEqual(old_after_v3, v2_assets)
            self.assertNotEqual(set(v3_assets), set(v2_assets))
            verify(root)

    def test_failed_promotion_restores_all_previous_outputs(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            arguments = self.prepare(root)
            package_release(root, "v1", *arguments)
            package_release(root, "test", *arguments)
            before = (root / "release/build-manifest.json").read_bytes()
            before_assets = {path.name: path.read_bytes() for path in (root / "release/assets").iterdir()}
            before_old_assets = {path.name: path.read_bytes() for path in (root / "release/old_assets").iterdir()}
            original_replace = Path.replace

            def fail_game_file(source, destination):
                if "sc-ko-candidate-" in str(source) and Path(destination) == root / GAME_RELATIVE:
                    raise OSError("simulated promotion failure")
                return original_replace(source, destination)

            with patch.object(Path, "replace", fail_game_file):
                with self.assertRaises(OSError):
                    package_release(root, "next", *arguments)
            self.assertEqual((root / "release/build-manifest.json").read_bytes(), before)
            self.assertEqual((root / GAME_RELATIVE).read_bytes(), arguments[1])
            self.assertEqual(
                {path.name: path.read_bytes() for path in (root / "release/assets").iterdir()},
                before_assets,
            )
            self.assertEqual(
                {path.name: path.read_bytes() for path in (root / "release/old_assets").iterdir()},
                before_old_assets,
            )
            verify(root)


if __name__ == "__main__":
    unittest.main()
