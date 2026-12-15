from pathlib import Path
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from make_release import package_release
from prepare_release_assets import prepare_assets
from scini.features import Catalog, ini_bytes, sha256


class PrepareReleaseAssetsTest(unittest.TestCase):
    def _build_candidate(self, root: Path, *, tag="0.70.0", channel="PTU", game_version="5.0.0"):
        source = b"a=one\nb=two\n"
        translation = b"[General]\na=uno\n"
        paths = {
            "Data/Localization/english/global.ini": source,
            "Weblate/ko/global.ini": translation,
        }
        for relative, data in paths.items():
            destination = root / relative
            destination.parent.mkdir(parents=True, exist_ok=True)
            destination.write_bytes(data)
        catalog = Catalog.from_dict({
            "schema_version": 2,
            "default_selection": ["addon"],
            "variants": [
                {"id": "addon", "name": "추가", "description": "접미사", "prior": 10, "generator": "ship_names"},
                {"id": "empty", "name": "빈 기능", "description": "", "prior": 20, "generator": "ship_names"},
            ],
        })
        base = ini_bytes({"a": "uno", "b": "two"})
        parts = {"addon": ini_bytes({"a": " [one]"}), "empty": ini_bytes({})}
        metadata = {
            "target_game_version": game_version,
            "game_channel": channel,
            "game_build": "13416434",
            "data_version": "500_13416434",
        }
        inputs = {path: sha256(data) for path, data in paths.items()}
        package_release(root, tag, catalog, base, parts, metadata, inputs)

    def test_reconstructs_exact_assets_without_committed_assets_dir(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            self._build_candidate(root, tag="0.70.0", channel="PTU", game_version="5.0.0")
            original_assets = {
                path.name: path.read_bytes()
                for path in (root / "release/assets").iterdir()
            }
            # Simulate a clean GitHub Actions checkout where release/assets/ is gitignored.
            shutil.rmtree(root / "release/assets")

            meta = prepare_assets(root)

            rebuilt_assets = {
                path.name: path.read_bytes()
                for path in (root / "release/assets").iterdir()
            }
            self.assertEqual(rebuilt_assets, original_assets)
            self.assertEqual(meta["tag"], "0.70.0")
            self.assertEqual(meta["name"], "0.70.0 (for 5.0.0-PTU)")
            self.assertTrue(meta["prerelease"])
            self.assertEqual(Path(meta["notes_path"]).name, "sc-ko-0.70.0-release-notes.md")
            self.assertEqual(
                [Path(p).name for p in meta["assets"]],
                [
                    "sc-ko-0.70.0-base.zip",
                    "sc-ko-0.70.0-variants.json",
                    "sc-ko-0.70.0-build-manifest.json",
                    "sc-ko-0.70.0-addon.ini",
                    "sc-ko-0.70.0-empty.ini",
                ],
            )
            self.assertNotIn("sc-ko-0.70.0-release-notes.md", [Path(p).name for p in meta["assets"]])

    def test_live_channel_is_not_prerelease(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            self._build_candidate(root, tag="0.69.0", channel="LIVE", game_version="4.10.3")
            shutil.rmtree(root / "release/assets")

            meta = prepare_assets(root)

            self.assertEqual(meta["name"], "0.69.0 (for 4.10.3-LIVE)")
            self.assertFalse(meta["prerelease"])

    def test_detects_corrupted_committed_file(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            self._build_candidate(root)
            shutil.rmtree(root / "release/assets")
            (root / "release/features/addon.ini").write_bytes(ini_bytes({"a": " [tampered]"}))

            with self.assertRaises(ValueError):
                prepare_assets(root)


if __name__ == "__main__":
    unittest.main()
