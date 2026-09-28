import hashlib
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from make_release import make_zip, validate_ini
from verify_release import verify


class ReleaseFormatTest(unittest.TestCase):
    def test_deterministic_assets_and_manifest(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            release = root / "release"
            (release / "variants").mkdir(parents=True)
            (release / "assets").mkdir()
            (root / "Data/Localization/english").mkdir(parents=True)
            (root / "Data/Localization/korean_(south_korea)").mkdir(parents=True)
            (root / "Weblate/ko").mkdir(parents=True)
            source = b"a=one\nb=two\n"
            translation = b"a=uno\n"
            (root / "Data/Localization/english/global.ini").write_bytes(source)
            (root / "Weblate/ko/global.ini").write_bytes(translation)
            ids = ("standard", "bp", "cd", "all")
            (release / "variants.json").write_text(json.dumps({
                "variants": [{"id": name} for name in ids]
            }), encoding="utf-8")
            checksums = {}
            for name in ids:
                ini = release / "variants" / f"global_{name}.ini"
                ini.write_bytes(f"a={name}\nb=two\n".encode())
                validate_ini(ini, {"a", "b"})
                asset = release / "assets" / f"sc-ko-test-{name}.zip"
                make_zip(ini, asset)
                first = asset.read_bytes()
                make_zip(ini, asset)
                self.assertEqual(first, asset.read_bytes())
                checksums[name] = {
                    "ini_sha256": hashlib.sha256(ini.read_bytes()).hexdigest(),
                    "asset_sha256": hashlib.sha256(first).hexdigest(),
                }
            (root / "Data/Localization/korean_(south_korea)/global.ini").write_bytes(
                (release / "variants/global_standard.ini").read_bytes())
            manifest = {
                "tag": "test", "zip_entry": "data/Localization/korean_(south_korea)/global.ini",
                "target_game_version": "4.10.2",
                "source_sha256": hashlib.sha256(source).hexdigest(),
                "translation_sha256": hashlib.sha256(translation).hexdigest(),
                "variants": checksums,
            }
            (release / "build-manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
            verify(root)
            (release / "assets/sc-ko-test-cd.zip").write_bytes(b"damaged")
            with self.assertRaises(ValueError):
                verify(root)


if __name__ == "__main__":
    unittest.main()
