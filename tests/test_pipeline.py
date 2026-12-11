import json
import os
import sys
import tempfile
import unittest
from PIL import Image

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

import fetch_assets
import pipeline


class TestPipelineHelpers(unittest.TestCase):
    def test_sanitize(self):
        self.assertEqual(fetch_assets.sanitize("Brass Vase 01!"), "Brass_Vase_01")
        self.assertEqual(fetch_assets.sanitize("  ___test___  "), "test")
        self.assertLessEqual(len(fetch_assets.sanitize("a" * 100)), 60)

    def test_write_credits_escapes_luau(self):
        with tempfile.TemporaryDirectory() as tmp:
            entries = [
                {
                    "id": "lantern_01",
                    "display_name": 'Brass "Hero" Lantern',
                    "author": "Poly Haven",
                    "source": "Poly Haven",
                    "license": "CC0 1.0",
                    "url": "https://polyhaven.com/a/lantern_01",
                }
            ]
            c_json, c_luau = fetch_assets.write_credits(entries, tmp)
            self.assertTrue(os.path.isfile(c_json))
            self.assertTrue(os.path.isfile(c_luau))

            with open(c_json, "r", encoding="utf-8") as f:
                loaded = json.load(f)
            self.assertEqual(len(loaded), 1)

            with open(c_luau, "r", encoding="utf-8") as f:
                luau = f.read()
            self.assertIn(r'Name = "Brass \"Hero\" Lantern"', luau)
            self.assertIn("return {", luau)

    def test_discover_local_models_flat_and_nested(self):
        with tempfile.TemporaryDirectory() as tmp:
            # Flat folder with two GLBs + duplicate OBJ/GLB stem
            for fn in ("lantern.glb", "lantern.obj", "chest.glb"):
                with open(os.path.join(tmp, fn), "wb") as f:
                    f.write(b"dummy")

            # Nested generic scene.gltf
            nested = os.path.join(tmp, "cool_vase")
            os.makedirs(nested, exist_ok=True)
            with open(os.path.join(nested, "scene.gltf"), "w", encoding="utf-8") as f:
                f.write("{}")

            models = pipeline.discover_local_models(tmp)
            names = [m["name"] for m in models]
            paths = {m["name"]: m["model_path"] for m in models}

            self.assertEqual(sorted(names), ["chest", "cool_vase", "lantern"])
            self.assertTrue(paths["lantern"].endswith(".glb"))
            self.assertTrue(paths["cool_vase"].endswith("scene.gltf"))

    def test_discover_local_models_dedupes_duplicate_names(self):
        with tempfile.TemporaryDirectory() as tmp:
            for sub in ("pack_a", "pack_b"):
                d = os.path.join(tmp, sub)
                os.makedirs(d, exist_ok=True)
                with open(os.path.join(d, "crate.glb"), "wb") as f:
                    f.write(b"dummy")
            models = pipeline.discover_local_models(tmp)
            names = sorted(m["name"] for m in models)
            self.assertEqual(names, ["crate", "crate_2"])

    def test_find_blender_override_and_env(self):
        with tempfile.TemporaryDirectory() as tmp:
            fake_bin = os.path.join(tmp, "blender.exe")
            with open(fake_bin, "wb") as f:
                f.write(b"")
            self.assertEqual(pipeline.find_blender(fake_bin), fake_bin)

            old = os.environ.get("BLENDER_BIN")
            try:
                os.environ["BLENDER_BIN"] = fake_bin
                self.assertEqual(pipeline.find_blender(""), fake_bin)
            finally:
                if old is None:
                    os.environ.pop("BLENDER_BIN", None)
                else:
                    os.environ["BLENDER_BIN"] = old

    def test_build_contact_sheet(self):
        with tempfile.TemporaryDirectory() as tmp:
            previews = []
            for idx, status in enumerate(("OK", "NEEDS_REVIEW")):
                p = os.path.join(tmp, f"item_{idx}.png")
                Image.new("RGB", (64, 64), (100 + idx * 50, 80, 60)).save(p)
                previews.append(
                    {
                        "asset_name": f"asset_{idx}",
                        "preview_path": p,
                        "status": status,
                        "high_tris": 10000,
                        "low_tris": 1500,
                        "bake": {"normal_artifact_ratio": 0.01},
                    }
                )
            out_sheet = os.path.join(tmp, "sheet.png")
            res = pipeline.build_contact_sheet(previews, out_sheet)
            self.assertEqual(res, out_sheet)
            self.assertTrue(os.path.isfile(out_sheet))
            with Image.open(out_sheet) as im:
                self.assertEqual(im.size[0], 384 * 2)


if __name__ == "__main__":
    unittest.main()
