---
name: yaeskills-3d-bake
description: YaeSkills (@yaebuilds) automated Roblox 3D asset baker — fetch, decimate, UV-unwrap, and bake CC0/CC-BY 3D scans or local GLB/OBJ/FBX/Sculta models into Roblox Studio-ready PBR .glb assets (<10K tris) with auto-generated QA contact sheets and Credits.luau.
author: YaeBuilds (https://youtube.com/@yaebuilds)
repository: https://github.com/YaeBuilds/yaeskills-3d-bake
---

# YaeSkills: 3D Bake (`yaeskills-3d-bake`)

Built by **YaeBuilds** ([YouTube @yaebuilds](https://youtube.com/@yaebuilds) | [GitHub](https://github.com/YaeBuilds/yaeskills-3d-bake)).

Use this skill whenever the user wants to convert raw 3D models (Poly Haven, Sketchfab CC0/CC-BY, Sculta exports, Quaternius, Kenney, Poly Pizza, Smithsonian 3D, or local `.glb`/`.gltf`/`.obj`/`.fbx` folders) into optimized, single-material PBR `.glb` files for Roblox Studio.

## Commands

### 1. Poly Haven CC0 Batch (No API Key)
```bash
python pipeline.py --source polyhaven --query "vase,lantern,barrel,goblet" --limit 5 --target-tris 1500 --workers 2
```
Exact asset IDs:
```bash
python pipeline.py --source polyhaven --ids "Lantern_01,antique_ceramic_vase_01,brass_goblets" --target-tris 1500 --workers 2
```

### 2. Local Folder Batch (Sculta, Quaternius, Kenney, Poly Pizza, Smithsonian)
```bash
python pipeline.py --local-dir "path/to/models" --target-tris 1500 --workers 2
```

### 3. Sketchfab CC0 / CC-BY Batch (Requires `SKETCHFAB_API_TOKEN` in env or `.env`)
```bash
python pipeline.py --source sketchfab --query "medieval pottery" --limit 5 --target-tris 1500 --workers 2
```

### 4. Optional Roblox Open Cloud Batch Upload (Requires `ROBLOX_API_KEY`)
```bash
python upload_roblox.py --summary output/batch_summary.json --user-id <ROBLOX_USER_ID>
```

## Critical Guardrails for Agents

1. **RAM Budget:** Default to `--workers 1` on 8 GB RAM machines (`--workers 2` or `3` on 16 GB+ RAM).
2. **Always Visually Inspect `qa_contact_sheet.png`:** Check `batch_summary.json` for `NEEDS_REVIEW` (`normal_artifact_ratio > 0.05`) before handing assets to the user.
3. **Static Props Only:** `blender_bake.py` removes armatures/animations and joins sub-meshes into a single static `MeshPart`. Never pass rigged characters or animated assets.
4. **No Alpha / Clear Glass:** Baked maps are opaque (`alpha=False`). Warn the user if source assets rely on alpha leaf cards or clear glass transmission.
5. **Roblox Scale Rule (`1m ≈ 3.57 studs`):** Remind the user (or scale in Luau via `Model:ScaleTo(3.6)`) if imported meter-scale props look small next to Roblox avatars.
6. **Attribution:** Drop `output/raw/Credits.luau` into `ReplicatedStorage` whenever using CC-BY models.
