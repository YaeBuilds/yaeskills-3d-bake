"""
YaeSkills: 3D Bake — Automated 3D Asset Pipeline for Roblox Studio (@yaebuilds)
Repo: https://github.com/YaeBuilds/yaeskills-3d-bake
YouTube: https://youtube.com/@yaebuilds
Copyright (c) 2026 YaeBuilds — YaeBuilds Free-Use License (see LICENSE)

End-to-End Pipeline:
    1. Fetch CC0/CC-BY 3D scans (Poly Haven or Sketchfab) OR process a local folder
    2. Batch-optimize & bake PBR maps in headless Blender 4.x/5.x (blender_bake.py)
    3. Build a visual QA contact sheet + batch summary report
    4. Output Roblox-ready GLB files + Credits.luau

Usage:
    # Single asset test:
    python pipeline.py --source polyhaven --ids antique_ceramic_vase_01 --target-tris 1500

    # Batch of 10 assets:
    python pipeline.py --source polyhaven --query "vase,pot,statue,lantern,chair,table,barrel,crate,chest" --limit 10 --target-tris 1500

    # Local folder of raw Sculta/Sketchfab/OBJ/GLB downloads:
    python pipeline.py --local-dir path/to/raw_scans --target-tris 1500
"""

import argparse
import glob
import json
import math
import os
import re
import shutil
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from PIL import Image, ImageDraw

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))


def _version_key(path):
    nums = [int(n) for n in re.findall(r"\d+", path)]
    return tuple(nums) if nums else (0,)


def find_blender(override=""):
    if override:
        if os.path.isfile(override):
            return override
        resolved = shutil.which(override)
        if resolved:
            return resolved

    env_bin = os.environ.get("BLENDER_BIN", "").strip()
    if env_bin and os.path.isfile(env_bin):
        return env_bin

    on_path = shutil.which("blender")
    if on_path:
        return on_path

    candidates = []
    if sys.platform == "win32":
        for root in (
            os.environ.get("ProgramFiles", r"C:\Program Files"),
            os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"),
        ):
            candidates.extend(glob.glob(os.path.join(root, "Blender Foundation", "Blender*", "blender.exe")))
    elif sys.platform == "darwin":
        candidates.extend([
            "/Applications/Blender.app/Contents/MacOS/Blender",
            os.path.expanduser("~/Applications/Blender.app/Contents/MacOS/Blender"),
        ])
    else:
        candidates.extend([
            "/usr/bin/blender",
            "/usr/local/bin/blender",
            "/snap/bin/blender",
        ])

    existing = [p for p in candidates if os.path.isfile(p)]
    if existing:
        existing.sort(key=_version_key, reverse=True)
        return existing[0]

    return "blender"


def discover_local_models(local_dir):
    ext_priority = (".glb", ".gltf", ".fbx", ".obj")
    found = []
    seen_names = {}
    for root, _, files in os.walk(local_dir):
        by_stem = {}
        for fn in sorted(files):
            ext = os.path.splitext(fn)[1].lower()
            if ext not in ext_priority:
                continue
            full = os.path.join(root, fn)
            stem = os.path.splitext(fn)[0]
            rank = ext_priority.index(ext)
            if stem not in by_stem or rank < by_stem[stem][0]:
                base_name = os.path.basename(root) if stem.lower() in ("scene", "model", "mesh") else stem
                by_stem[stem] = (rank, base_name, os.path.abspath(full))
        for stem in sorted(by_stem.keys()):
            _, base_name, abs_path = by_stem[stem]
            count = seen_names.get(base_name, 0) + 1
            seen_names[base_name] = count
            unique_name = base_name if count == 1 else f"{base_name}_{count}"
            found.append({"name": unique_name, "model_path": abs_path})
    return found


def run_blender_bake(blender_exe, model_path, out_dir, asset_name, target_tris, tex_size, target_height):
    bake_script = os.path.join(SCRIPT_DIR, "blender_bake.py")
    cmd = [
        blender_exe,
        "--background",
        "--python", bake_script,
        "--",
        "--input", model_path,
        "--output-dir", out_dir,
        "--name", asset_name,
        "--target-tris", str(target_tris),
        "--tex-size", str(tex_size),
        "--target-height", str(target_height),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True)
    report = None
    for line in proc.stdout.splitlines():
        if line.startswith("BAKE_REPORT_JSON:"):
            report = json.loads(line[len("BAKE_REPORT_JSON:") :])
            break
    if proc.returncode != 0 or report is None:
        return {
            "asset_name": asset_name,
            "input": model_path,
            "status": "FAILED",
            "returncode": proc.returncode,
            "stderr_tail": (proc.stderr or "")[-1200:],
            "stdout_tail": (proc.stdout or "")[-800:],
        }
    return report


def build_contact_sheet(reports, out_path):
    previews = [r for r in reports if r.get("preview_path") and os.path.isfile(r["preview_path"])]
    if not previews:
        return None

    thumb = 384
    cols = 4 if len(previews) in (4, 7, 8) else min(5, max(1, len(previews)))
    rows = math.ceil(len(previews) / cols)
    label_h = 44
    footer_h = 26
    sheet_w = cols * thumb
    sheet_h = rows * (thumb + label_h) + footer_h
    sheet = Image.new("RGB", (sheet_w, sheet_h), (24, 24, 28))
    draw = ImageDraw.Draw(sheet)

    for idx, r in enumerate(previews):
        col = idx % cols
        row = idx // cols
        x0 = col * thumb
        y0 = row * (thumb + label_h)
        im = Image.open(r["preview_path"]).convert("RGB").resize((thumb, thumb), Image.Resampling.LANCZOS)
        sheet.paste(im, (x0, y0))

        status = r.get("status", "?")
        color = (110, 235, 130) if status == "OK" else (255, 195, 70)
        line1 = f"{r['asset_name']} [{status}]"
        line2 = f"{r.get('high_tris',0):,} -> {r.get('low_tris',0):,} tris | art {r.get('bake',{}).get('normal_artifact_ratio',0)*100:.1f}%"
        draw.text((x0 + 8, y0 + thumb + 4), line1, fill=color)
        draw.text((x0 + 8, y0 + thumb + 22), line2, fill=(210, 210, 220))

    # YaeBuilds subtle footer signature
    fy = sheet_h - footer_h
    draw.rectangle([0, fy, sheet_w, sheet_h], fill=(16, 17, 22))
    draw.text((10, fy + 6), "YaeSkills: 3D Bake  |  github.com/YaeBuilds/yaeskills-3d-bake  |  @yaebuilds", fill=(140, 195, 225))

    sheet.save(out_path)
    return out_path


def main():
    p = argparse.ArgumentParser(description="YaeBuilds End-to-End Roblox 3D Asset Pipeline (@yaebuilds)")
    p.add_argument("--source", choices=["polyhaven", "sketchfab"], default="polyhaven")
    p.add_argument("--query", default="vase,pottery,statue,lantern,barrel,chest,chair")
    p.add_argument("--ids", default="", help="Comma-separated exact Poly Haven asset IDs")
    p.add_argument("--limit", type=int, default=1)
    p.add_argument("--res", default="1k", choices=["1k", "2k", "4k"])
    p.add_argument("--local-dir", default="", help="Skip fetching; process all 3D models in this folder")
    p.add_argument("--work-dir", default=os.path.join(SCRIPT_DIR, "output"), help="Working/output directory")
    p.add_argument("--target-tris", type=int, default=1500)
    p.add_argument("--tex-size", type=int, default=1024)
    p.add_argument("--target-height", type=float, default=0.0)
    p.add_argument("--workers", type=int, default=2, help="Parallel headless Blender workers")
    p.add_argument("--blender", default="", help="Path to blender executable (or set BLENDER_BIN)")
    p.add_argument("--skip-credits", action="store_true", help="Skip generating placeholder/credits check notice")
    args = p.parse_args()

    t0 = time.time()
    print("=== YaeSkills: 3D Bake (@yaebuilds | github.com/YaeBuilds/yaeskills-3d-bake) ===")
    args.work_dir = os.path.abspath(args.work_dir)
    if args.local_dir:
        args.local_dir = os.path.abspath(args.local_dir)
    raw_dir = os.path.join(args.work_dir, "raw")
    baked_dir = os.path.join(args.work_dir, "baked")
    os.makedirs(baked_dir, exist_ok=True)

    # Step 1: Fetch or discover models
    if args.local_dir:
        models = discover_local_models(args.local_dir)
        if models and not args.skip_credits:
            print(f"[Local] Discovered {len(models)} model(s) in {args.local_dir}")
    else:
        os.makedirs(raw_dir, exist_ok=True)
        fetch_script = os.path.join(SCRIPT_DIR, "fetch_assets.py")
        cmd = [
            sys.executable, fetch_script,
            "--source", args.source,
            "--query", args.query,
            "--limit", str(args.limit),
            "--res", args.res,
            "--out", raw_dir,
        ]
        if args.ids:
            cmd += ["--ids", args.ids]
        proc = subprocess.run(cmd, capture_output=True, text=True)
        print(proc.stdout)
        if proc.returncode != 0:
            print(proc.stderr, file=sys.stderr)
            sys.exit(proc.returncode)
        models = []
        for line in proc.stdout.splitlines():
            if line.startswith("FETCH_MANIFEST_JSON:"):
                models = json.loads(line[len("FETCH_MANIFEST_JSON:") :])
                break

    if not models:
        print("No models to process.")
        sys.exit(1)

    # Step 2: Bake each model in headless Blender (parallel workers)
    blender_exe = find_blender(args.blender)
    if not (os.path.isfile(blender_exe) or shutil.which(blender_exe)):
        print(
            "ERROR: Blender executable not found.\n"
            "Install Blender 4.x or 5.x from https://www.blender.org/download/,\n"
            "or pass --blender /path/to/blender (or set the BLENDER_BIN environment variable).",
            file=sys.stderr,
        )
        sys.exit(1)
    workers = max(1, min(args.workers, len(models)))
    print(f"\nStarting bake of {len(models)} model(s) with {workers} worker(s)...")

    def _task(idx, m):
        name = m["name"]
        asset_out = os.path.join(baked_dir, name)
        rep = run_blender_bake(
            blender_exe,
            m["model_path"],
            asset_out,
            name,
            args.target_tris,
            args.tex_size,
            args.target_height,
        )
        return idx, name, rep

    indexed_reports = [None] * len(models)
    with ThreadPoolExecutor(max_workers=workers) as ex:
        futs = [ex.submit(_task, i, m) for i, m in enumerate(models)]
        done_count = 0
        for fut in as_completed(futs):
            idx, name, rep = fut.result()
            indexed_reports[idx] = rep
            done_count += 1
            if rep.get("status") == "FAILED":
                print(f"[{done_count}/{len(models)}] FAILED {name}: {rep.get('stderr_tail', '')[:300]}")
            else:
                metal_tag = "+M" if rep.get("bake", {}).get("baked_metallic_from_source") else ""
                print(
                    f"[{done_count}/{len(models)}] {rep['status']} {name} | "
                    f"{rep['high_tris']:,} -> {rep['low_tris']:,} tris ({rep['reduction_pct']}% cut) | "
                    f"GLB {rep['glb_size_kb']} KB | PBR(C+N+R{metal_tag}) | "
                    f"norm_art={rep['bake']['normal_artifact_ratio']*100:.2f}% | {rep['elapsed_sec']}s"
                )
    reports = indexed_reports

    # Step 3: Contact sheet + batch summary
    sheet_path = build_contact_sheet(reports, os.path.join(args.work_dir, "qa_contact_sheet.png"))
    summary = {
        "total": len(reports),
        "ok": sum(1 for r in reports if r.get("status") == "OK"),
        "needs_review": sum(1 for r in reports if r.get("status") == "NEEDS_REVIEW"),
        "failed": sum(1 for r in reports if r.get("status") == "FAILED"),
        "elapsed_sec": round(time.time() - t0, 2),
        "contact_sheet": sheet_path,
        "reports": reports,
    }
    summary_path = os.path.join(args.work_dir, "batch_summary.json")
    with open(summary_path, "w", encoding="utf-8") as f:
        json.dump(summary, f, indent=2)

    print(f"\n=== BATCH COMPLETE ({summary['elapsed_sec']}s) ===")
    print(f"OK: {summary['ok']} | NEEDS_REVIEW: {summary['needs_review']} | FAILED: {summary['failed']}")
    print(f"Summary: {summary_path}")
    if sheet_path:
        print(f"QA Contact Sheet: {sheet_path}")

    if summary["total"] > 0 and summary["failed"] == summary["total"]:
        sys.exit(1)


if __name__ == "__main__":
    main()
