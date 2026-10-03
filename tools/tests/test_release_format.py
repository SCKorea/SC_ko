import copy
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from compose_release import compose_release
from make_release import GAME_RELATIVE, package_release
from scini.features import Catalog, ini_bytes, sha256
from verify_release import verify


class ReleaseFormatTest(unittest.TestCase):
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
            self.assertFalse(any(name.endswith(".zip") for name in after))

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

    def test_failed_promotion_restores_all_previous_outputs(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            arguments = self.prepare(root)
            package_release(root, "test", *arguments)
            before = (root / "release/build-manifest.json").read_bytes()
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
            verify(root)


if __name__ == "__main__":
    unittest.main()
