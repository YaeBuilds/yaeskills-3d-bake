"""
YaeSkills: 3D Bake — Roblox Open Cloud Assets API v1 Uploader (@yaebuilds)
Repo: https://github.com/YaeBuilds/yaeskills-3d-bake
YouTube: https://youtube.com/@yaebuilds
Copyright (c) 2026 YaeBuilds — YaeBuilds Free-Use License (see LICENSE)

Uploads one .glb or an entire batch_summary.json to https://apis.roblox.com/assets/v1/assets,
polls until done, and writes roblox_upload_manifest.json with numeric Asset IDs.

Usage:
    python upload_roblox.py --glb path/to/model.glb --user-id 123456789 --name "Antique Ceramic Vase 01"
    python upload_roblox.py --summary output/batch_summary.json --user-id 123456789 --only antique_ceramic_vase_01,brass_goblets
"""

import argparse
import json
import os
import time
import requests

API_BASE = "https://apis.roblox.com/assets/v1"
DEFAULT_ENV_PATHS = [
    os.path.join(os.path.dirname(os.path.abspath(__file__)), "ROBLOX_API_KEY.env"),
    os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env"),
]


def load_api_key(env_file=""):
    if os.environ.get("ROBLOX_API_KEY"):
        return os.environ["ROBLOX_API_KEY"].strip()

    try:
        import keyring
        service = os.environ.get("KEYRING_SERVICE", "yaeskills-3d-bake").strip() or "yaeskills-3d-bake"
        stored = keyring.get_password(service, "ROBLOX_API_KEY")
        if stored and stored.strip():
            return stored.strip()
    except ImportError:
        pass

    paths = ([env_file] if env_file else []) + DEFAULT_ENV_PATHS
    for p in paths:
        if not p or not os.path.isfile(p):
            continue
        with open(p, "r", encoding="utf-8") as f:
            for line in f:
                s = line.strip()
                if not s or s.startswith("#"):
                    continue
                if "=" in s:
                    k, v = s.split("=", 1)
                    if k.strip() == "ROBLOX_API_KEY" and v.strip():
                        return v.strip().strip('"').strip("'")
    raise RuntimeError(
        "ROBLOX_API_KEY not found. Set ROBLOX_API_KEY in your environment, "
        "in .env / ROBLOX_API_KEY.env, or pass --env-file."
    )


def upload_glb(api_key, glb_path, display_name, user_id, description="Baked PBR 3D asset", timeout_sec=180):
    req_payload = {
        "assetType": "Model",
        "displayName": display_name[:50],
        "description": description[:1000],
        "creationContext": {
            "creator": {
                "userId": str(user_id),
            }
        },
    }
    headers = {"x-api-key": api_key}
    fn = os.path.basename(glb_path)
    mime = "model/gltf-binary" if fn.lower().endswith(".glb") else "model/fbx"

    with open(glb_path, "rb") as f:
        glb_bytes = f.read()

    r = None
    for attempt in range(4):
        files = {
            "request": (None, json.dumps(req_payload), "application/json"),
            "fileContent": (fn, glb_bytes, mime),
        }
        r = requests.post(f"{API_BASE}/assets", headers=headers, files=files, timeout=120)
        if r.status_code == 429 and attempt < 3:
            retry_after = float(r.headers.get("Retry-After", 2 ** (attempt + 1)))
            time.sleep(min(retry_after, 30.0))
            continue
        break

    if not r.ok:
        raise RuntimeError(f"Upload failed ({r.status_code}): {r.text[:600]}")

    op = r.json()
    op_path = op.get("path", "")
    op_id = op_path.split("/")[-1] if op_path else op.get("operationId", "")
    if not op_id:
        raise RuntimeError(f"Unexpected operation response: {op}")

    # Poll operation
    deadline = time.time() + timeout_sec
    while time.time() < deadline:
        pr = requests.get(f"{API_BASE}/operations/{op_id}", headers=headers, timeout=30)
        if not pr.ok:
            raise RuntimeError(f"Poll failed ({pr.status_code}): {pr.text[:400]}")
        pdata = pr.json()
        if pdata.get("done"):
            if "error" in pdata:
                raise RuntimeError(f"Operation error: {pdata['error']}")
            resp = pdata.get("response") or {}
            return {
                "display_name": display_name,
                "asset_id": str(resp.get("assetId", "")),
                "glb_path": os.path.abspath(glb_path),
                "operation_id": op_id,
            }
        time.sleep(2.5)

    raise TimeoutError(f"Timed out waiting for Roblox upload operation {op_id}")


def main():
    p = argparse.ArgumentParser(description="Upload baked GLB assets to Roblox Open Cloud")
    p.add_argument("--glb", default="", help="Single GLB file to upload")
    p.add_argument("--name", default="", help="Display name for single GLB")
    p.add_argument("--summary", default="", help="Path to batch_summary.json")
    p.add_argument("--only", default="", help="Comma-separated asset names to upload from summary")
    p.add_argument("--user-id", required=True, help="Roblox UserId for creator")
    p.add_argument("--env-file", default="", help="Optional path to ROBLOX_API_KEY.env")
    p.add_argument("--out", default="", help="Output manifest JSON path")
    args = p.parse_args()

    print("=== YaeSkills: 3D Bake — Roblox Open Cloud Uploader (@yaebuilds) ===")
    api_key = load_api_key(args.env_file)
    jobs = []

    if args.glb:
        name = args.name or os.path.splitext(os.path.basename(args.glb))[0]
        jobs.append((name, args.glb))
    elif args.summary:
        with open(args.summary, "r", encoding="utf-8") as f:
            data = json.load(f)
        allow = {x.strip() for x in args.only.split(",") if x.strip()} if args.only else None
        for rep in data.get("reports", []):
            if rep.get("status") == "FAILED":
                continue
            aname = rep["asset_name"]
            if allow and aname not in allow:
                continue
            jobs.append((aname, rep["glb_path"]))
    else:
        raise RuntimeError("Provide either --glb or --summary")

    results = []
    for i, (name, path) in enumerate(jobs, 1):
        print(f"[{i}/{len(jobs)}] Uploading {name} ({os.path.getsize(path)/1024:.1f} KB)...")
        res = upload_glb(api_key, path, name.replace("_", " ").title(), args.user_id)
        res["asset_name"] = name
        results.append(res)
        print(f"  -> Asset ID: {res['asset_id']}")

    out_path = args.out or (
        os.path.join(os.path.dirname(os.path.abspath(args.summary)), "roblox_upload_manifest.json")
        if args.summary
        else os.path.join(os.path.dirname(os.path.abspath(args.glb)), "roblox_upload_manifest.json")
    )
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(results, f, indent=2)

    print("UPLOAD_MANIFEST_JSON:" + json.dumps(results))


if __name__ == "__main__":
    main()
