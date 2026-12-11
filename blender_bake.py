"""
YaeSkills: 3D Bake — Headless Blender 4.x/5.x Batch Optimizer & PBR Baker (@yaebuilds)
Repo: https://github.com/YaeBuilds/yaeskills-3d-bake
YouTube: https://youtube.com/@yaebuilds
Copyright (c) 2026 YaeBuilds — YaeBuilds Free-Use License (see LICENSE)

Raw 3D Scan / Local Model -> Roblox-ready PBR GLB + QA Preview.
- True PBR Base Color + Metallic + Roughness baking via Cycles EMIT routing (metallic-safe).
- Sub-mesh-aware proportional decimation BEFORE joining.
- Tight multi-step auto-extrusion search with NumPy 100%-pixel normal-map artifact scoring.
- Coplanar-safe baking for already low-poly CAD/Sculta meshes.
"""

import argparse
import json
import math
import os
import sys
import time
import bpy
import numpy as np
from mathutils import Vector


def parse_args():
    argv = sys.argv
    if "--" in argv:
        argv = argv[argv.index("--") + 1 :]
    else:
        argv = []

    p = argparse.ArgumentParser(description="Optimize & bake 3D scan for Roblox Studio")
    p.add_argument("--input", required=True, help="Path to input 3D model (.glb, .gltf, .obj, .fbx, .ply, .stl)")
    p.add_argument("--output-dir", required=True, help="Output directory for baked assets")
    p.add_argument("--name", default="", help="Asset name (defaults to input filename stem)")
    p.add_argument("--target-tris", type=int, default=1500, help="Target triangle count (max 9500 for Roblox)")
    p.add_argument("--tex-size", type=int, default=1024, help="Baked texture resolution (Roblox max is 1024)")
    p.add_argument("--target-height", type=float, default=0.0, help="Optional target height in meters (0 = auto-normalize only if extreme)")
    p.add_argument("--textures-dir", default="", help="Optional folder to search for OBJ/FBX textures if missing")
    p.add_argument("--no-preview", action="store_true", help="Skip rendering QA preview image")
    return p.parse_args(argv)


def clear_scene():
    bpy.ops.wm.read_factory_settings(use_empty=True)


def import_model(filepath):
    ext = os.path.splitext(filepath)[1].lower()
    if ext in (".glb", ".gltf"):
        bpy.ops.import_scene.gltf(filepath=filepath)
    elif ext == ".obj":
        if hasattr(bpy.ops.wm, "obj_import"):
            bpy.ops.wm.obj_import(filepath=filepath)
        else:
            bpy.ops.import_scene.obj(filepath=filepath)
    elif ext == ".fbx":
        bpy.ops.import_scene.fbx(filepath=filepath)
    elif ext == ".ply":
        bpy.ops.wm.ply_import(filepath=filepath)
    elif ext == ".stl":
        bpy.ops.wm.stl_import(filepath=filepath)
    else:
        raise ValueError(f"Unsupported 3D format: {ext}")


def count_tris(obj):
    mesh = obj.data
    mesh.calc_loop_triangles()
    return len(mesh.loop_triangles)


def find_fallback_texture(input_path, textures_dir):
    search_dirs = []
    if textures_dir and os.path.isdir(textures_dir):
        search_dirs.append(textures_dir)
    base_dir = os.path.dirname(os.path.abspath(input_path))
    search_dirs.append(base_dir)
    parent_dir = os.path.dirname(base_dir)
    for sub in ("textures", "Textures", "texture", "maps"):
        cand = os.path.join(base_dir, sub)
        if os.path.isdir(cand):
            search_dirs.append(cand)
        cand2 = os.path.join(parent_dir, sub)
        if os.path.isdir(cand2):
            search_dirs.append(cand2)

    exts = (".png", ".jpg", ".jpeg", ".tga", ".webp")
    candidates = []
    for d in search_dirs:
        for fn in os.listdir(d):
            if fn.lower().endswith(exts):
                candidates.append(os.path.join(d, fn))

    for kw in ("albedo", "basecolor", "base_color", "diffuse", "diff", "color", "col"):
        for c in candidates:
            if kw in os.path.basename(c).lower():
                return c
    return candidates[0] if candidates else None


def ensure_highpoly_has_material(obj, input_path, textures_dir):
    has_material_or_image = False
    for slot in obj.material_slots:
        mat = slot.material
        if not mat:
            continue
        if mat.use_nodes:
            for node in mat.node_tree.nodes:
                if node.type == "TEX_IMAGE" and node.image is not None:
                    has_material_or_image = True
                    break
                if node.type == "BSDF_PRINCIPLED":
                    has_material_or_image = True
                    break
        if has_material_or_image:
            break

    if has_material_or_image:
        return

    tex_path = find_fallback_texture(input_path, textures_dir)
    if not tex_path:
        return

    mat = bpy.data.materials.new(name="HighPolyFallbackMat")
    mat.use_nodes = True
    nt = mat.node_tree
    bsdf = next((n for n in nt.nodes if n.type == "BSDF_PRINCIPLED"), None)
    if bsdf:
        tex_node = nt.nodes.new("ShaderNodeTexImage")
        tex_node.image = bpy.data.images.load(tex_path)
        nt.links.new(tex_node.outputs["Color"], bsdf.inputs["Base Color"])
    obj.data.materials.clear()
    obj.data.materials.append(mat)


def highpoly_has_linked_input(obj, input_name):
    for slot in obj.material_slots:
        mat = slot.material
        if mat and mat.use_nodes:
            for node in mat.node_tree.nodes:
                if node.type == "BSDF_PRINCIPLED":
                    sock = node.inputs.get(input_name)
                    if sock and sock.is_linked:
                        return True
    return False


def highpoly_has_custom_roughness(obj):
    if highpoly_has_linked_input(obj, "Roughness"):
        return True
    if len(obj.material_slots) > 1:
        for slot in obj.material_slots:
            mat = slot.material
            if mat and mat.use_nodes:
                for node in mat.node_tree.nodes:
                    if node.type == "BSDF_PRINCIPLED":
                        return True
    for slot in obj.material_slots:
        mat = slot.material
        if mat and mat.use_nodes:
            for node in mat.node_tree.nodes:
                if node.type == "BSDF_PRINCIPLED":
                    sock = node.inputs.get("Roughness")
                    if sock and abs(float(sock.default_value) - 0.5) > 0.01:
                        return True
    return False


def highpoly_has_nonzero_metallic(obj):
    for slot in obj.material_slots:
        mat = slot.material
        if mat and mat.use_nodes:
            for node in mat.node_tree.nodes:
                if node.type == "BSDF_PRINCIPLED":
                    sock = node.inputs.get("Metallic")
                    if sock and (sock.is_linked or sock.default_value > 0.01):
                        return True
    return False


def bake_bsdf_input_via_emit(high_obj, input_name, target_tex_node, low_nt, default_scalar=0.0):
    """
    Route each HighPoly material's Principled BSDF <input_name> (Base Color, Roughness, Metallic)
    into a temporary Emission shader and bake EMIT.
    This avoids Cycles DIFFUSE returning pitch black on metallic materials!
    """
    saved_links = []
    temp_nodes = []

    for slot in high_obj.material_slots:
        mat = slot.material
        if not mat or not mat.use_nodes:
            continue
        mnt = mat.node_tree
        bsdf = next((n for n in mnt.nodes if n.type == "BSDF_PRINCIPLED"), None)
        out = next((n for n in mnt.nodes if n.type == "OUTPUT_MATERIAL" and n.is_active_output), None)
        if not out:
            out = next((n for n in mnt.nodes if n.type == "OUTPUT_MATERIAL"), None)
        if not bsdf or not out:
            continue

        surf_in = out.inputs.get("Surface")
        orig_from = surf_in.links[0].from_socket if (surf_in and surf_in.is_linked) else None
        saved_links.append((mnt, surf_in, orig_from))

        emit = mnt.nodes.new("ShaderNodeEmission")
        temp_nodes.append((mnt, emit))

        sock = bsdf.inputs.get(input_name)
        if sock and sock.is_linked:
            mnt.links.new(sock.links[0].from_socket, emit.inputs["Color"])
        elif sock:
            val = sock.default_value
            if isinstance(val, (float, int)):
                emit.inputs["Color"].default_value = (float(val), float(val), float(val), 1.0)
            else:
                emit.inputs["Color"].default_value = (val[0], val[1], val[2], 1.0)
        else:
            emit.inputs["Color"].default_value = (default_scalar, default_scalar, default_scalar, 1.0)

        emit.inputs["Strength"].default_value = 1.0
        mnt.links.new(emit.outputs["Emission"], surf_in)

    try:
        for n in low_nt.nodes:
            n.select = False
        target_tex_node.select = True
        low_nt.nodes.active = target_tex_node
        bpy.ops.object.bake(type="EMIT")
    finally:
        for mnt, surf_in, orig_from in saved_links:
            for lk in list(surf_in.links):
                mnt.links.remove(lk)
            if orig_from is not None:
                mnt.links.new(orig_from, surf_in)
        for mnt, node in temp_nodes:
            mnt.nodes.remove(node)


def prepare_and_normalize_meshes(target_height=0.0):
    """
    Apply transforms to all imported meshes, remove non-mesh clutter,
    normalize shared bottom-center pivot & scale across all sub-meshes,
    and return the list of normalized sub-meshes + combined dims.
    """
    meshes = [o for o in bpy.context.scene.objects if o.type == "MESH" and len(o.data.polygons) > 0]
    if not meshes:
        raise RuntimeError("No mesh objects found after import.")

    # Remove non-mesh clutter (empties, cameras, lights)
    for o in list(bpy.context.scene.objects):
        if o not in meshes:
            bpy.data.objects.remove(o, do_unlink=True)

    # Clear parent links while preserving world transform, then apply transforms
    for m in meshes:
        world_mat = m.matrix_world.copy()
        m.parent = None
        m.matrix_world = world_mat

    bpy.ops.object.select_all(action="DESELECT")
    for m in meshes:
        m.select_set(True)
    bpy.context.view_layer.objects.active = meshes[0]
    bpy.ops.object.transform_apply(location=True, rotation=True, scale=True)

    # Compute combined world-space bounds across all sub-meshes
    all_corners = []
    for m in meshes:
        all_corners.extend(m.matrix_world @ Vector(c) for c in m.bound_box)

    min_x = min(v.x for v in all_corners)
    max_x = max(v.x for v in all_corners)
    min_y = min(v.y for v in all_corners)
    max_y = max(v.y for v in all_corners)
    min_z = min(v.z for v in all_corners)
    max_z = max(v.z for v in all_corners)

    cx = (min_x + max_x) * 0.5
    cy = (min_y + max_y) * 0.5
    dx, dy, dz = max_x - min_x, max_y - min_y, max_z - min_z
    max_dim = max(dx, dy, dz, 1e-6)

    scale_factor = 1.0
    if target_height > 0.0 and dz > 1e-6:
        scale_factor = target_height / dz
    elif max_dim > 6.0 or max_dim < 0.15:
        scale_factor = 1.5 / max_dim

    for m in meshes:
        for v in m.data.vertices:
            v.co.x = (v.co.x - cx) * scale_factor
            v.co.y = (v.co.y - cy) * scale_factor
            v.co.z = (v.co.z - min_z) * scale_factor
        m.data.update()

    # Recompute final combined dims
    all_corners = []
    for m in meshes:
        all_corners.extend(m.matrix_world @ Vector(c) for c in m.bound_box)
    dims = Vector((
        max(v.x for v in all_corners) - min(v.x for v in all_corners),
        max(v.y for v in all_corners) - min(v.y for v in all_corners),
        max(v.z for v in all_corners) - min(v.z for v in all_corners),
    ))
    return meshes, dims


def build_high_and_low_poly(sub_meshes, target_tris, dims):
    """
    1. Build HighPoly by duplicating & joining all sub_meshes untouched.
    2. Build LowPoly by decimating each sub-mesh individually with a protected
       minimum triangle floor (so dense leaves never wipe out a pot/frame!),
       then joining, smoothing, and Smart-UV-unwrapping.
    """
    # Smart auto-budget:
    # - Large furniture (dims.length > 1.8m) -> at least 2,500 tris
    # - High-complexity / multi-part props (high_tris > 20,000 or >= 3 sub-meshes) -> at least 4,800 tris
    #   (still a 85-97% reduction and well under Roblox's 10,000 tri cap, while keeping thin wires & pots intact!)
    total_high_raw = sum(count_tris(sm) for sm in sub_meshes)
    effective_target = target_tris
    if dims.length > 1.8 and effective_target < 2500:
        effective_target = 2500
    if (total_high_raw > 20000 or len(sub_meshes) >= 3) and effective_target < 5000:
        effective_target = 5000
    elif total_high_raw <= 6500 and total_high_raw > 3000 and effective_target < 3800:
        # Don't aggressively crush already-lean ornate props (like chandeliers with thin chains)
        effective_target = min(total_high_raw, 4200)
    effective_target = min(max(effective_target, 200), 9200)

    # Duplicate sub-meshes for LowPoly BEFORE joining HighPoly
    low_parts = []
    for sm in sub_meshes:
        dup = sm.copy()
        dup.data = sm.data.copy()
        dup.modifiers.clear()
        bpy.context.collection.objects.link(dup)
        low_parts.append(dup)

    # Join HighPoly
    bpy.ops.object.select_all(action="DESELECT")
    for sm in sub_meshes:
        sm.select_set(True)
    bpy.context.view_layer.objects.active = sub_meshes[0]
    if len(sub_meshes) > 1:
        bpy.ops.object.join()
    high_obj = bpy.context.view_layer.objects.active
    high_obj.name = "HighPoly"

    # Compute per-part triangle budgets using visual surface-area proxy * log(tris)
    # so dense micro-geometry (dirt/pebbles) NEVER starves large hero parts (pots/frames/leaves).
    part_tris = [count_tris(p) for p in low_parts]
    total_high = sum(part_tris)

    if total_high > effective_target:
        weights = []
        for p, t in zip(low_parts, part_tris):
            # Surface area proxy from bounding box dimensions (sorted: biggest two dims)
            d = sorted([abs(p.dimensions.x), abs(p.dimensions.y), abs(p.dimensions.z)], reverse=True)
            area_proxy = max(d[0] * d[1], 1e-4)
            # Down-weight flat dirt/pebble discs slightly if they are super thin
            thickness_factor = 0.45 if (d[2] < d[0] * 0.15 and t > 25000) else 1.0
            weights.append(area_proxy * thickness_factor * math.log2(max(t, 2) + 2.0))
        w_sum = sum(weights) or 1.0

        for p, t, w in zip(low_parts, part_tris, weights):
            min_floor = min(t, max(350, int(effective_target * 0.12)))
            alloc = max(min_floor, int(effective_target * (w / w_sum)))
            if t > alloc:
                bpy.ops.object.select_all(action="DESELECT")
                p.select_set(True)
                bpy.context.view_layer.objects.active = p
                mod = p.modifiers.new(name="Decimate", type="DECIMATE")
                mod.decimate_type = "COLLAPSE"
                mod.ratio = max(0.002, min(1.0, alloc / float(t)))
                mod.use_collapse_triangulate = True
                bpy.ops.object.modifier_apply(modifier=mod.name)

    # Join LowPoly parts
    bpy.ops.object.select_all(action="DESELECT")
    for p in low_parts:
        p.select_set(True)
    bpy.context.view_layer.objects.active = low_parts[0]
    if len(low_parts) > 1:
        bpy.ops.object.join()
    low_obj = bpy.context.view_layer.objects.active
    low_obj.name = "LowPoly"

    # Clean loose geometry
    bpy.ops.object.mode_set(mode="EDIT")
    bpy.ops.mesh.select_all(action="SELECT")
    bpy.ops.mesh.delete_loose()
    bpy.ops.object.mode_set(mode="OBJECT")

    # Safety cap strictly below Roblox's 10,000 triangle limit
    cur_tris = count_tris(low_obj)
    if cur_tris > 9500:
        mod2 = low_obj.modifiers.new(name="DecimateCap", type="DECIMATE")
        mod2.decimate_type = "COLLAPSE"
        mod2.ratio = 9000.0 / float(cur_tris)
        mod2.use_collapse_triangulate = True
        bpy.ops.object.modifier_apply(modifier=mod2.name)

    # Shade smooth only if decimated (keep source smooth/flat CAD normals if untouched)
    mesh = low_obj.data
    if cur_tris < total_high:
        mesh.polygons.foreach_set("use_smooth", [True] * len(mesh.polygons))
        mesh.update()

    # Fresh Smart UV Project
    while len(mesh.uv_layers) > 0:
        mesh.uv_layers.remove(mesh.uv_layers[0])
    mesh.uv_layers.new(name="UVMap")

    bpy.ops.object.mode_set(mode="EDIT")
    bpy.ops.mesh.select_all(action="SELECT")
    bpy.ops.uv.smart_project(angle_limit=math.radians(66.0), island_margin=0.02, correct_aspect=True)
    bpy.ops.object.mode_set(mode="OBJECT")

    return high_obj, low_obj


def normal_map_artifact_ratio(image):
    arr = np.empty(len(image.pixels), dtype=np.float32)
    image.pixels.foreach_get(arr)
    rgba = arr.reshape((-1, 4))
    r, g, b, a = rgba[:, 0], rgba[:, 1], rgba[:, 2], rgba[:, 3]
    is_bg = (np.abs(r - 0.5) < 0.015) & (np.abs(g - 0.5) < 0.015) & (np.abs(b - 1.0) < 0.015)
    valid = (a > 0.5) & (~is_bg)
    total = int(np.count_nonzero(valid))
    if total == 0:
        return 0.0
    bad = int(np.count_nonzero(valid & (b < 0.45)))
    return bad / float(total)


def setup_cycles_for_bake():
    scene = bpy.context.scene
    scene.render.engine = "CYCLES"
    scene.cycles.device = "CPU"
    scene.cycles.samples = 16
    scene.cycles.use_denoising = False
    scene.render.bake.use_selected_to_active = True
    scene.render.bake.margin = 12
    scene.render.bake.margin_type = "EXTEND"
    scene.render.bake.use_clear = True


def bake_textures(high_obj, low_obj, dims, tex_size, out_dir, asset_name):
    setup_cycles_for_bake()
    scene = bpy.context.scene

    low_obj.data.materials.clear()
    mat = bpy.data.materials.new(name=f"{asset_name}_Mat")
    mat.use_nodes = True
    nt = mat.node_tree
    bsdf = next(n for n in nt.nodes if n.type == "BSDF_PRINCIPLED")
    low_obj.data.materials.append(mat)

    color_img = bpy.data.images.new(f"{asset_name}_color", width=tex_size, height=tex_size, alpha=False)
    color_img.colorspace_settings.name = "sRGB"

    normal_img = bpy.data.images.new(f"{asset_name}_normal", width=tex_size, height=tex_size, alpha=False)
    normal_img.colorspace_settings.name = "Non-Color"
    normal_img.pixels[:] = [0.5, 0.5, 1.0, 1.0] * (tex_size * tex_size)

    rough_img = bpy.data.images.new(f"{asset_name}_roughness", width=tex_size, height=tex_size, alpha=False)
    rough_img.colorspace_settings.name = "Non-Color"

    color_node = nt.nodes.new("ShaderNodeTexImage")
    color_node.image = color_img
    color_node.location = (-500, 300)

    normal_tex_node = nt.nodes.new("ShaderNodeTexImage")
    normal_tex_node.image = normal_img
    normal_tex_node.location = (-500, -250)

    normal_map_node = nt.nodes.new("ShaderNodeNormalMap")
    normal_map_node.location = (-200, -250)

    rough_node = nt.nodes.new("ShaderNodeTexImage")
    rough_node.image = rough_img
    rough_node.location = (-500, 20)

    bpy.ops.object.select_all(action="DESELECT")
    high_obj.hide_viewport = False
    high_obj.hide_render = False
    low_obj.hide_viewport = False
    low_obj.hide_render = False
    high_obj.select_set(True)
    low_obj.select_set(True)
    bpy.context.view_layer.objects.active = low_obj

    high_tris = count_tris(high_obj)
    low_tris = count_tris(low_obj)
    has_source_normal = highpoly_has_linked_input(high_obj, "Normal")
    needs_normal_bake = (low_tris != high_tris) or has_source_normal

    bbox_diag = dims.length
    # Tighter progressive extrusion candidates to prevent cross-bleed on cushions/hollow rims
    candidate_extrusions = [
        max(0.004, bbox_diag * 0.008),
        max(0.010, bbox_diag * 0.020),
        max(0.025, bbox_diag * 0.045),
    ]
    best_extrusion = candidate_extrusions[0]
    best_artifact_ratio = 0.0

    if needs_normal_bake:
        best_artifact_ratio = 1.0
        for ext in candidate_extrusions:
            scene.render.bake.cage_extrusion = ext
            scene.render.bake.max_ray_distance = max(ext * 2.5, bbox_diag * 0.08)

            for n in nt.nodes:
                n.select = False
            normal_tex_node.select = True
            nt.nodes.active = normal_tex_node

            bpy.ops.object.bake(type="NORMAL")
            ratio = normal_map_artifact_ratio(normal_img)
            if ratio < best_artifact_ratio:
                best_artifact_ratio = ratio
                best_extrusion = ext
            if ratio <= 0.015:
                break

        if abs(scene.render.bake.cage_extrusion - best_extrusion) > 1e-6:
            scene.render.bake.cage_extrusion = best_extrusion
            scene.render.bake.max_ray_distance = max(best_extrusion * 2.5, bbox_diag * 0.08)
            bpy.ops.object.bake(type="NORMAL")
    else:
        # Small non-zero extrusion avoids coplanar Z-fighting during EMIT bake when un-decimated
        tiny_ext = max(0.002, bbox_diag * 0.003)
        scene.render.bake.cage_extrusion = tiny_ext
        scene.render.bake.max_ray_distance = max(tiny_ext * 2.5, bbox_diag * 0.01)
        best_extrusion = tiny_ext

    # Bake TRUE Base Color via EMIT routing (works cleanly for both dielectrics AND pure metals!)
    bake_bsdf_input_via_emit(high_obj, "Base Color", color_node, nt, default_scalar=0.5)

    # Bake Roughness via EMIT if linked or multi-material/custom scalar, else synthesize realistic roughness from color luminance
    has_rough = highpoly_has_custom_roughness(high_obj)
    if has_rough:
        bake_bsdf_input_via_emit(high_obj, "Roughness", rough_node, nt, default_scalar=0.65)
    else:
        arr = np.empty(len(color_img.pixels), dtype=np.float32)
        color_img.pixels.foreach_get(arr)
        rgba = arr.reshape((-1, 4))
        lum = 0.2126 * rgba[:, 0] + 0.7152 * rgba[:, 1] + 0.0722 * rgba[:, 2]
        val = np.clip(0.82 - lum * 0.28, 0.45, 0.88)
        r_rgba = np.ones_like(rgba)
        r_rgba[:, 0] = val
        r_rgba[:, 1] = val
        r_rgba[:, 2] = val
        rough_img.pixels.foreach_set(r_rgba.ravel())

    # Bake Metallic via EMIT if source has any metallic
    has_metal = highpoly_has_nonzero_metallic(high_obj)
    metal_path = None
    metal_node = None
    if has_metal:
        metal_img = bpy.data.images.new(f"{asset_name}_metallic", width=tex_size, height=tex_size, alpha=False)
        metal_img.colorspace_settings.name = "Non-Color"
        metal_node = nt.nodes.new("ShaderNodeTexImage")
        metal_node.image = metal_img
        metal_node.location = (-500, -520)
        bake_bsdf_input_via_emit(high_obj, "Metallic", metal_node, nt, default_scalar=0.0)
        metal_path = os.path.join(out_dir, f"{asset_name}_metallic.png")
        metal_img.filepath_raw = metal_path
        metal_img.file_format = "PNG"
        metal_img.save()

    color_path = os.path.join(out_dir, f"{asset_name}_color.png")
    normal_path = os.path.join(out_dir, f"{asset_name}_normal.png")
    rough_path = os.path.join(out_dir, f"{asset_name}_roughness.png")

    color_img.filepath_raw = color_path
    color_img.file_format = "PNG"
    color_img.save()

    normal_img.filepath_raw = normal_path
    normal_img.file_format = "PNG"
    normal_img.save()

    rough_img.filepath_raw = rough_path
    rough_img.file_format = "PNG"
    rough_img.save()

    # Wire up Principled BSDF on LowPoly
    nt.links.new(color_node.outputs["Color"], bsdf.inputs["Base Color"])
    nt.links.new(rough_node.outputs["Color"], bsdf.inputs["Roughness"])
    if metal_node is not None:
        nt.links.new(metal_node.outputs["Color"], bsdf.inputs["Metallic"])
    nt.links.new(normal_tex_node.outputs["Color"], normal_map_node.inputs["Color"])
    nt.links.new(normal_map_node.outputs["Normal"], bsdf.inputs["Normal"])

    return {
        "color_path": color_path,
        "normal_path": normal_path,
        "roughness_path": rough_path,
        "metallic_path": metal_path,
        "baked_roughness_from_source": has_rough,
        "baked_metallic_from_source": has_metal,
        "extrusion_used": round(best_extrusion, 4),
        "normal_artifact_ratio": round(best_artifact_ratio, 4),
    }


def export_glb(low_obj, high_obj, out_dir, asset_name):
    high_obj.hide_viewport = True
    high_obj.hide_render = True
    bpy.ops.object.select_all(action="DESELECT")
    low_obj.select_set(True)
    bpy.context.view_layer.objects.active = low_obj

    glb_path = os.path.join(out_dir, f"{asset_name}.glb")
    bpy.ops.export_scene.gltf(
        filepath=glb_path,
        export_format="GLB",
        use_selection=True,
        export_texcoords=True,
        export_normals=True,
        export_materials="EXPORT",
        export_image_format="AUTO",
        export_copyright="Processed with YaeSkills: 3D Bake (https://github.com/YaeBuilds/yaeskills-3d-bake | @yaebuilds)",
    )
    return glb_path


def render_qa_preview(low_obj, dims, out_dir, asset_name):
    scene = bpy.context.scene
    scene.render.engine = "CYCLES"
    scene.cycles.device = "CPU"
    scene.cycles.samples = 24
    scene.cycles.use_denoising = True
    scene.render.resolution_x = 768
    scene.render.resolution_y = 768
    scene.render.image_settings.file_format = "PNG"

    # Bright studio gradient environment so metallic reflections look accurate (not reflecting pitch-black void!)
    world = bpy.data.worlds.new("QAWorld")
    scene.world = world
    world.use_nodes = True
    wnt = world.node_tree
    bg = next((n for n in wnt.nodes if n.type == "BACKGROUND"), None)
    if bg:
        bg.inputs["Color"].default_value = (0.32, 0.32, 0.35, 1.0)
        bg.inputs["Strength"].default_value = 1.0

    center = Vector((0.0, 0.0, dims.z * 0.5))
    radius = max(dims.length * 0.5, 0.2)

    cam_data = bpy.data.cameras.new("QACam")
    cam_data.lens = 50.0
    cam_obj = bpy.data.objects.new("QACam", cam_data)
    bpy.context.collection.objects.link(cam_obj)
    cam_dist = radius * 2.6
    cam_obj.location = center + Vector((cam_dist * 0.72, -cam_dist * 0.72, cam_dist * 0.35))
    cam_obj.rotation_euler = (center - cam_obj.location).to_track_quat("-Z", "Y").to_euler()
    scene.camera = cam_obj

    def add_area_light(name, loc, energy, size):
        ldata = bpy.data.lights.new(name, type="AREA")
        ldata.energy = energy
        ldata.size = size
        lobj = bpy.data.objects.new(name, ldata)
        bpy.context.collection.objects.link(lobj)
        lobj.location = loc
        lobj.rotation_euler = (center - loc).to_track_quat("-Z", "Y").to_euler()

    d = max(radius * 3.0, 1.5)
    add_area_light("KeyLight", center + Vector((d, -d * 0.8, d * 1.1)), 140.0 * (d ** 2) * 0.25, radius * 1.8)
    add_area_light("FillLight", center + Vector((-d, -d * 0.5, d * 0.4)), 60.0 * (d ** 2) * 0.25, radius * 2.2)
    add_area_light("RimLight", center + Vector((-d * 0.4, d * 1.1, d * 0.8)), 80.0 * (d ** 2) * 0.25, radius * 1.5)

    preview_path = os.path.join(out_dir, f"{asset_name}_preview.png")
    scene.render.filepath = preview_path
    bpy.ops.render.render(write_still=True)
    return preview_path


def main():
    t0 = time.time()
    args = parse_args()
    args.output_dir = os.path.abspath(args.output_dir)
    args.input = os.path.abspath(args.input)
    os.makedirs(args.output_dir, exist_ok=True)
    asset_name = args.name or os.path.splitext(os.path.basename(args.input))[0]
    asset_name = "".join(c if c.isalnum() or c in ("_", "-") else "_" for c in asset_name).strip("_")

    clear_scene()
    import_model(args.input)
    sub_meshes, dims = prepare_and_normalize_meshes(target_height=args.target_height)
    high_obj, low_obj = build_high_and_low_poly(sub_meshes, args.target_tris, dims)
    ensure_highpoly_has_material(high_obj, args.input, args.textures_dir)
    high_tris = count_tris(high_obj)
    low_tris = count_tris(low_obj)

    bake_info = bake_textures(high_obj, low_obj, dims, args.tex_size, args.output_dir, asset_name)
    glb_path = export_glb(low_obj, high_obj, args.output_dir, asset_name)

    preview_path = None
    if not args.no_preview:
        preview_path = render_qa_preview(low_obj, dims, args.output_dir, asset_name)

    elapsed = round(time.time() - t0, 2)
    report = {
        "asset_name": asset_name,
        "input": os.path.abspath(args.input),
        "high_tris": high_tris,
        "low_tris": low_tris,
        "reduction_pct": round((1.0 - (low_tris / max(high_tris, 1))) * 100.0, 2),
        "dimensions_m": [round(dims.x, 3), round(dims.y, 3), round(dims.z, 3)],
        "glb_path": glb_path,
        "glb_size_kb": round(os.path.getsize(glb_path) / 1024.0, 1),
        "preview_path": preview_path,
        "bake": bake_info,
        "elapsed_sec": elapsed,
        "status": "OK" if low_tris <= 10000 and bake_info["normal_artifact_ratio"] <= 0.05 else "NEEDS_REVIEW",
    }

    report_path = os.path.join(args.output_dir, f"{asset_name}_report.json")
    with open(report_path, "w", encoding="utf-8") as f:
        json.dump(report, f, indent=2)

    print("BAKE_REPORT_JSON:" + json.dumps(report))


if __name__ == "__main__":
    main()
