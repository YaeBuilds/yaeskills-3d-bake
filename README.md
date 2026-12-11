# YaeSkills: 3D Bake (`yaeskills-3d-bake`)

> Made by **YaeBuilds** ([YouTube @yaebuilds](https://youtube.com/@yaebuilds) • [GitHub](https://github.com/YaeBuilds)) • Agent Skill: `yaeskills-3d-bake`

[![YouTube @yaebuilds](https://img.shields.io/badge/YouTube-%40yaebuilds-FF0000?logo=youtube&logoColor=white)](https://youtube.com/@yaebuilds)
[![License: YaeBuilds Free-Use](https://img.shields.io/badge/License-YaeBuilds%20Free--Use-blue.svg)](LICENSE)
[![Blender 4.x / 5.x](https://img.shields.io/badge/Blender-4.x%20%2F%205.x-orange.svg)](https://www.blender.org/)

Download free 3D models (or use your own folder) and automatically turn them into **Roblox-ready PBR `.glb` assets** in one command—properly sized, under Roblox's 10,000-triangle limit, with metallic reflections intact, a visual QA preview sheet, and an auto-generated `Credits.luau` file.

![Clean Baked PBR Assets for Roblox Studio](docs/hero_showcase.png)

---

## Easiest Way: Let Your AI Agent Set It Up (1 Copy-Paste)

Works with **Antigravity, Claude Code, Codex, Cursor, Windsurf**, or any AI coding agent. Just paste this:

```text
Clone https://github.com/YaeBuilds/yaeskills-3d-bake, read AGENT_SETUP.md, install the dependencies, verify Blender works, and run a 1-asset test for me.
```

*(You can also drop [`SKILL.md`](SKILL.md) into your agent's skills folder so it always knows how to use this tool.)*

---

## Manual Setup (3 Steps)

You only need **Python 3.10+** and **Blender 4.x or 5.x** (free at [blender.org](https://www.blender.org/download/)).

```bash
git clone https://github.com/YaeBuilds/yaeskills-3d-bake.git
cd yaeskills-3d-bake
pip install -r requirements.txt
```

---

## 3 Ways to Use It

### 1. Grab Free Models From Poly Haven (No API Key Needed)
```bash
python pipeline.py --source polyhaven --query "vase,goblet,barrel,chair" --limit 5 --target-tris 1500 --workers 2
```

### 2. Optimize Any Local Folder (Sculta, Kenney, Quaternius, Poly Pizza, Sketchfab)
Drop `.glb`, `.gltf`, `.obj`, or `.fbx` files into any folder and bake them all for Roblox at once:
```bash
python pipeline.py --local-dir path/to/your_models --target-tris 1500 --workers 2
```

### 3. Grab Free CC0 / CC-BY Models From Sketchfab
1. Get a free API token from Sketchfab (**Settings → Password & API**).
2. Create a `.env` file in this folder with `SKETCHFAB_API_TOKEN=your_token`.
3. Run (only pulls commercial-safe `CC0` and `CC-BY` models and writes `Credits.luau` automatically):
```bash
python pipeline.py --source sketchfab --query "medieval pottery" --limit 5 --target-tris 1500 --workers 2
```

---

## Putting Your Models Into Roblox Studio

1. Open `output/baked/<model_name>/` and drag the `.glb` file into Roblox Studio (**Home → Import 3D**).
2. Roblox automatically sets up the `MeshPart` and `SurfaceAppearance` (Color, Normal, Roughness, Metallic).
3. **Too small?** Models export in meters and Roblox imports `1m` as `1 stud`. Scale the imported `Model` by `~3.6x` to match Roblox avatar size.
4. **Credits Board:** If you used CC-BY models, drop `output/raw/Credits.luau` into `ReplicatedStorage`.

*(Power users can also batch-upload via Roblox Open Cloud using `upload_roblox.py`—set `ROBLOX_API_KEY` in `.env` and run `python upload_roblox.py --summary output/batch_summary.json --user-id YOUR_USER_ID`.)*

---

## Live Inside Roblox Studio

![Baked Metallic PBR Assets in Roblox Studio](docs/studio_pbr_showcase.jpg)

---

## Good to Know (Honest Limits)

- **Static props only:** Works on props, furniture, and environment assets—not rigged characters or animations.
- **Opaque materials only:** Clear glass and alpha-cutout leaves bake solid.
- **8 GB RAM laptops:** Use `--workers 1` so Blender doesn't eat all your RAM (`--workers 2` or `3` is fine on 16 GB+).
- **Manual downloads:** Poly Haven, Kenney, Quaternius, and Smithsonian 3D are `CC0` (free for commercial Roblox games). If downloading manually from Sketchfab or Poly Pizza, avoid `CC-BY-NC` (non-commercial) models in monetized games.

---

## License

Created by **YaeBuilds** ([youtube.com/@yaebuilds](https://youtube.com/@yaebuilds)) under the **YaeBuilds Free-Use & Attribution License** ([LICENSE](LICENSE) / [NOTICE](NOTICE)).

- **100% free to use** for personal and commercial/monetized Roblox games—every asset you generate is yours.
- **Do not steal, rebrand, or resell** this tool or the `yaeskills-3d-bake` skill as your own. Forks must keep `LICENSE`, `NOTICE`, and credit linking back to YaeBuilds.
