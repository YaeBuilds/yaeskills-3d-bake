# YaeSkills Agent Setup Runbook (`yaeskills-3d-bake`)

Official automated setup guide for **YaeSkills: 3D Bake** ([github.com/YaeBuilds/yaeskills-3d-bake](https://github.com/YaeBuilds/yaeskills-3d-bake) | [YouTube @yaebuilds](https://youtube.com/@yaebuilds)).

Follow these exact steps to install, verify, and smoke-test `yaeskills-3d-bake` for the user on Windows, macOS, or Linux.

---

## Step 1 — Verify Python & Install Dependencies

1. Check Python 3.10+ (`python --version` or `py -3 --version` on Windows).
2. Install dependencies inside the repo root:
   ```bash
   python -m pip install -r requirements.txt
   ```
   *(On Windows if `python` is not on PATH, use `py -3 -m pip install -r requirements.txt`.)*

## Step 2 — Verify Blender 4.x or 5.x

Run:
```bash
python -c "import pipeline; print(pipeline.find_blender())"
```
Then confirm the returned executable runs headlessly:
```bash
"<BLENDER_PATH>" --version
```
- If Blender is not installed, tell the user to install **Blender 4.x or 5.x** from `https://www.blender.org/download/` (or `winget install BlenderFoundation.Blender` on Windows / `brew install --cask blender` on macOS), or set `BLENDER_BIN=/path/to/blender`.

## Step 3 — Run Unit Tests

```bash
python -m unittest discover -s tests -v
```
All tests must pass (`OK`).

## Step 4 — Run a Keyless 1-Asset Poly Haven Smoke Test

Use `--workers 1` for safety on any machine:
```bash
python pipeline.py --source polyhaven --ids antique_ceramic_vase_01 --target-tris 1500 --workers 1 --work-dir output/smoke_test
```
Verify:
1. Command exits `0` with `OK: 1 | NEEDS_REVIEW: 0 | FAILED: 0`.
2. `output/smoke_test/baked/antique_ceramic_vase_01/antique_ceramic_vase_01.glb` exists (`< 10,000` tris).
3. `output/smoke_test/qa_contact_sheet.png` and `output/smoke_test/raw/Credits.luau` exist.

## Step 5 — Report Back to the User

Give the user:
- Detected Python & Blender versions.
- Path to the baked `.glb` and `qa_contact_sheet.png`.
- Reminder: drag `.glb` into Roblox Studio (**Home → Import 3D**); if the prop imports small (`1m = 1 stud`), scale the `Model` by `~3.6x`.
- Optional next steps:
  - Batch local Sculta / Quaternius / Kenney models with `--local-dir <folder>`.
  - Set `SKETCHFAB_API_TOKEN` in `.env` for Sketchfab CC0/CC-BY scans.
  - Read `SKILL.md` for ongoing usage rules.
