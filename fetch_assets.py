"""
YaeSkills: 3D Bake — Unified 3D Scan Fetcher (@yaebuilds)
Repo: https://github.com/YaeBuilds/yaeskills-3d-bake
YouTube: https://youtube.com/@yaebuilds
Copyright (c) 2026 YaeBuilds — YaeBuilds Free-Use License (see LICENSE)

Downloads CC0/CC-BY scans from Sketchfab + Poly Haven (CC0 photogrammetry)
and auto-generates credits.json and Credits.luau for Roblox Studio attribution boards.
"""

import argparse
import json
import os
import re
import zipfile
import requests

HEADERS = {"User-Agent": "YaeSkills-3DBake/1.0 (+https://github.com/YaeBuilds/yaeskills-3d-bake)"}


def load_dotenv(env_path=".env"):
    if not os.path.isfile(env_path):
        return
    with open(env_path, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            k = k.strip()
            v = v.strip().strip('"').strip("'")
            if k and k not in os.environ:
                os.environ[k] = v


def get_secret(key, env_path=".env"):
    """Resolve secret from env var, optional OS keyring, or .env fallback."""
    val = os.environ.get(key, "").strip()
    if val:
        return val
    try:
        import keyring
        service = os.environ.get("KEYRING_SERVICE", "yaeskills-3d-bake").strip() or "yaeskills-3d-bake"
        stored = keyring.get_password(service, key)
        if stored and stored.strip():
            return stored.strip()
    except ImportError:
        pass
    load_dotenv(env_path)
    return os.environ.get(key, "").strip()


def sanitize(name):
    return re.sub(r"[^A-Za-z0-9_-]+", "_", name).strip("_")[:60]


def download_file(url, dest_path, headers=None):
    os.makedirs(os.path.dirname(dest_path), exist_ok=True)
    with requests.get(url, headers=headers or HEADERS, stream=True, timeout=60) as r:
        r.raise_for_status()
        with open(dest_path, "wb") as f:
            for chunk in r.iter_content(chunk_size=65536):
                if chunk:
                    f.write(chunk)


def fetch_polyhaven(query, limit, out_dir, res="1k", exact_ids=None):
    print("[PolyHaven] Fetching catalog...")
    catalog = requests.get("https://api.polyhaven.com/assets?t=models", headers=HEADERS, timeout=20).json()

    selected = []
    if exact_ids:
        for aid in exact_ids:
            if aid in catalog:
                selected.append((aid, catalog[aid]))
    else:
        terms = [t.strip().lower() for t in re.split(r"[,;]+", query) if t.strip()]
        scored = []
        for aid, meta in catalog.items():
            haystack = " ".join([
                aid.lower(),
                str(meta.get("name", "")).lower(),
                " ".join(meta.get("categories", [])).lower(),
                " ".join(meta.get("tags", [])).lower(),
            ])
            if not terms:
                score = 1
            else:
                score = sum(1 for t in terms if t in haystack)
            if score > 0:
                scored.append((score, meta.get("download_count", 0), aid, meta))
        scored.sort(key=lambda x: (-x[0], -x[1]))
        selected = [(aid, meta) for _, _, aid, meta in scored[:limit]]

    results = []
    for aid, meta in selected:
        asset_dir = os.path.join(out_dir, sanitize(aid))
        os.makedirs(asset_dir, exist_ok=True)
        print(f"[PolyHaven] Downloading {aid} ({meta.get('name')})...")
        files = requests.get(f"https://api.polyhaven.com/files/{aid}", headers=HEADERS, timeout=20).json()
        gltf_block = files.get("gltf", {})
        chosen_res = res if res in gltf_block else (next(iter(gltf_block.keys()), None))
        if not chosen_res:
            print(f"  [!] Skipping {aid}: no glTF available")
            continue

        entry = gltf_block[chosen_res]["gltf"]
        main_url = entry["url"]
        main_fn = os.path.basename(main_url.split("?")[0])
        main_path = os.path.join(asset_dir, main_fn)

        if not os.path.isfile(main_path):
            download_file(main_url, main_path)

        for rel_path, info in entry.get("include", {}).items():
            sub_path = os.path.join(asset_dir, rel_path.replace("/", os.sep))
            if not os.path.isfile(sub_path):
                download_file(info["url"], sub_path)

        results.append({
            "id": aid,
            "name": sanitize(aid),
            "display_name": meta.get("name", aid),
            "source": "Poly Haven",
            "author": ", ".join(meta.get("authors", {}).keys()) or "Poly Haven",
            "license": "CC0 1.0 (Public Domain)",
            "url": f"https://polyhaven.com/a/{aid}",
            "model_path": os.path.abspath(main_path),
            "categories": meta.get("categories", []),
        })
    return results


def fetch_sketchfab(query, limit, out_dir):
    env_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env")
    token = get_secret("SKETCHFAB_API_TOKEN", env_path=env_path)
    if not token:
        raise RuntimeError(
            "SKETCHFAB_API_TOKEN not set. Get a free token from Sketchfab Settings -> Password & API, "
            "then set SKETCHFAB_API_TOKEN in your environment or .env file."
        )

    auth_headers = {**HEADERS, "Authorization": f"Token {token}"}
    params = {
        "type": "models",
        "q": query,
        "downloadable": "true",
        "licenses": "cc0,by",
        "count": min(limit * 2, 24),
        "sort_by": "-likeCount",
    }
    print(f"[Sketchfab] Searching '{query}' (CC0 / CC-BY downloadable)...")
    r = requests.get("https://api.sketchfab.com/v3/search", params=params, headers=auth_headers, timeout=20)
    r.raise_for_status()
    models = r.json().get("results", [])

    results = []
    for m in models:
        if len(results) >= limit:
            break
        uid = m["uid"]
        name = sanitize(f"{m.get('name', uid)}_{uid[:6]}")
        asset_dir = os.path.join(out_dir, name)
        os.makedirs(asset_dir, exist_ok=True)

        print(f"[Sketchfab] Requesting download link for {m.get('name')} ({uid})...")
        dl_resp = requests.get(f"https://api.sketchfab.com/v3/models/{uid}/download", headers=auth_headers, timeout=20)
        if not dl_resp.ok:
            print(f"  [!] Download failed ({dl_resp.status_code}), skipping.")
            continue

        dl_data = dl_resp.json()
        # Prefer gltf over source (source can be messy archives)
        fmt_info = dl_data.get("gltf") or dl_data.get("source")
        if not fmt_info or "url" not in fmt_info:
            print(f"  [!] No gltf/source URL for {uid}, skipping.")
            continue

        zip_path = os.path.join(asset_dir, f"{uid}.zip")
        download_file(fmt_info["url"], zip_path)

        with zipfile.ZipFile(zip_path, "r") as zf:
            zf.extractall(asset_dir)
        os.remove(zip_path)

        # Find the primary model file
        model_path = None
        for root, _, files in os.walk(asset_dir):
            for ext in (".gltf", ".glb", ".obj", ".fbx"):
                for fn in files:
                    if fn.lower().endswith(ext):
                        model_path = os.path.join(root, fn)
                        break
                if model_path:
                    break
            if model_path:
                break

        if not model_path:
            print(f"  [!] No 3D file found after extracting {uid}, skipping.")
            continue

        lic = m.get("license") or {}
        user = m.get("user") or {}
        results.append({
            "id": uid,
            "name": name,
            "display_name": m.get("name", name),
            "source": "Sketchfab",
            "author": user.get("displayName") or user.get("username") or "Unknown",
            "license": lic.get("label") or lic.get("slug") or "CC-BY",
            "url": m.get("viewerUrl", f"https://sketchfab.com/3d-models/{uid}"),
            "model_path": os.path.abspath(model_path),
            "categories": [c.get("name", "") for c in (m.get("categories") or [])],
        })
    return results


def write_credits(entries, out_dir):
    credits_json = os.path.join(out_dir, "credits.json")
    existing = {}
    if os.path.isfile(credits_json):
        with open(credits_json, "r", encoding="utf-8") as f:
            for item in json.load(f):
                existing[item["id"]] = item
    for e in entries:
        existing[e["id"]] = e

    all_entries = list(existing.values())
    with open(credits_json, "w", encoding="utf-8") as f:
        json.dump(all_entries, f, indent=2)

    # Generate Roblox Studio ready Credits.luau ModuleScript
    luau_lines = [
        "-- Auto-generated by YaeSkills: 3D Bake (https://github.com/YaeBuilds/yaeskills-3d-bake | @yaebuilds)",
        "-- Drop into ReplicatedStorage to power your in-game attribution board.",
        "return {",
    ]
    for e in all_entries:
        dn = e["display_name"].replace('"', '\\"')
        au = e["author"].replace('"', '\\"')
        lc = e["license"].replace('"', '\\"')
        src = e["source"].replace('"', '\\"')
        url = e["url"].replace('"', '\\"')
        luau_lines.append(
            f'\t{{ Name = "{dn}", Author = "{au}", Source = "{src}", License = "{lc}", Url = "{url}" }},'
        )
    luau_lines.append("}")

    credits_luau = os.path.join(out_dir, "Credits.luau")
    with open(credits_luau, "w", encoding="utf-8") as f:
        f.write("\n".join(luau_lines) + "\n")

    return credits_json, credits_luau


def main():
    p = argparse.ArgumentParser(description="Fetch CC0/CC-BY 3D scans for Roblox pipeline")
    p.add_argument("--source", choices=["polyhaven", "sketchfab"], default="polyhaven")
    p.add_argument("--query", default="vase,pottery,statue,lantern,barrel,chest,chair", help="Search keywords")
    p.add_argument("--ids", default="", help="Comma-separated exact Poly Haven asset IDs")
    p.add_argument("--limit", type=int, default=1)
    p.add_argument("--res", default="1k", choices=["1k", "2k", "4k"], help="Poly Haven texture res")
    p.add_argument("--out", default="raw", help="Output directory for raw downloads")
    args = p.parse_args()

    os.makedirs(args.out, exist_ok=True)
    if args.source == "polyhaven":
        exact = [x.strip() for x in args.ids.split(",") if x.strip()] if args.ids else None
        entries = fetch_polyhaven(args.query, args.limit, args.out, res=args.res, exact_ids=exact)
    else:
        entries = fetch_sketchfab(args.query, args.limit, args.out)

    c_json, c_luau = write_credits(entries, args.out)
    print(f"\nFetched {len(entries)} asset(s). Credits saved to:\n  {c_json}\n  {c_luau}")
    print("FETCH_MANIFEST_JSON:" + json.dumps(entries))


if __name__ == "__main__":
    main()
