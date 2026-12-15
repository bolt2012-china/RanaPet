#!/usr/bin/env python3
"""Cartoon cat tail traced directly from the user's sketch, with front SG90 horn pocket & solid back.

Features:
  - Exact chubby cartoon silhouette from the hand-drawn sketch (~68 mm tall × 33 mm wide)
  - Thick solid body (6.5 mm) with soft cartoon bevel on the front outer rim
  - Front (+Z): recessed teardrop pocket matching the stock SG90 single-arm horn
    (plus a blind center screw-head counterbore & blind alignment pilot holes)
  - Back  (-Z): 100% solid, completely smooth & unbroken (flat on print bed, zero supports)

Coords (mm): origin = SG90 hub center, +Y up, Z=0 solid back face, Z=6.5 front pocket face.
"""

from __future__ import annotations

import json
import math
from pathlib import Path

import numpy as np
import trimesh
from PIL import Image, ImageDraw
from shapely.geometry import Point, Polygon
from shapely.ops import unary_union

HERE = Path(__file__).resolve().parent
OUT_STL = HERE / "cat_tail_sg90.stl"
OUT_JSON = HERE / "cat_tail_sg90.json"
OUT_PREVIEW = HERE / "cat_tail_sg90_preview.png"
OUT_README = HERE / "README.md"

# --- Exact cartoon silhouette traced & smoothed from the user's sketch (mm, origin = hub) ---
SKETCH_OUTLINE_MM: list[tuple[float, float]] = [
    (0.1, -6.42), (1.28, -6.24), (2.43, -5.91), (3.52, -5.41), (4.53, -4.76),
    (5.45, -3.98), (6.26, -3.09), (6.95, -2.09), (7.53, -1.0), (7.99, 0.14),
    (8.35, 1.34), (8.61, 2.56), (8.79, 3.81), (8.89, 5.07), (8.92, 6.34),
    (8.89, 7.61), (8.8, 8.88), (8.64, 10.14), (8.43, 11.39), (8.15, 12.63),
    (7.82, 13.85), (7.45, 15.05), (7.04, 16.22), (6.59, 17.35), (6.12, 18.46),
    (5.62, 19.53), (5.11, 20.58), (4.61, 21.64), (4.14, 22.73), (3.71, 23.85),
    (3.35, 25.01), (3.05, 26.21), (2.82, 27.45), (2.66, 28.71), (2.56, 29.98),
    (2.52, 31.26), (2.55, 32.54), (2.64, 33.81), (2.8, 35.07), (3.04, 36.32),
    (3.35, 37.54), (3.75, 38.74), (4.23, 39.9), (4.8, 41.03), (5.47, 42.1),
    (6.22, 43.13), (7.05, 44.11), (7.95, 45.02), (8.91, 45.88), (9.92, 46.67),
    (10.95, 47.39), (12.01, 48.03), (13.07, 48.61), (14.13, 49.12), (15.19, 49.6),
    (16.23, 50.08), (17.25, 50.6), (18.23, 51.19), (19.15, 51.89), (19.98, 52.69),
    (20.68, 53.59), (21.21, 54.57), (21.52, 55.59), (21.58, 56.61), (21.39, 57.61),
    (20.95, 58.53), (20.27, 59.34), (19.41, 60.02), (18.41, 60.57), (17.29, 60.96),
    (16.11, 61.22), (14.87, 61.35), (13.62, 61.37), (12.35, 61.28), (11.09, 61.1),
    (9.84, 60.84), (8.61, 60.51), (7.4, 60.12), (6.21, 59.68), (5.05, 59.17),
    (3.91, 58.6), (2.79, 57.98), (1.7, 57.31), (0.63, 56.58), (-0.4, 55.8),
    (-1.41, 54.97), (-2.39, 54.09), (-3.33, 53.17), (-4.23, 52.21), (-5.08, 51.21),
    (-5.88, 50.18), (-6.62, 49.12), (-7.3, 48.02), (-7.91, 46.9), (-8.46, 45.75),
    (-8.95, 44.58), (-9.39, 43.38), (-9.77, 42.17), (-10.11, 40.93), (-10.4, 39.68),
    (-10.64, 38.42), (-10.84, 37.14), (-10.98, 35.86), (-11.08, 34.58), (-11.11, 33.29),
    (-11.08, 32.02), (-10.98, 30.75), (-10.81, 29.49), (-10.58, 28.25), (-10.28, 27.01),
    (-9.95, 25.79), (-9.59, 24.57), (-9.21, 23.35), (-8.83, 22.13), (-8.46, 20.92),
    (-8.11, 19.7), (-7.79, 18.47), (-7.5, 17.23), (-7.26, 15.97), (-7.07, 14.71),
    (-6.93, 13.43), (-6.84, 12.14), (-6.8, 10.85), (-6.81, 9.57), (-6.87, 8.29),
    (-6.97, 7.02), (-7.09, 5.76), (-7.23, 4.5), (-7.34, 3.24), (-7.41, 1.99),
    (-7.39, 0.75), (-7.26, -0.47), (-7.0, -1.64), (-6.57, -2.73), (-5.99, -3.73),
    (-5.24, -4.59), (-4.35, -5.31), (-3.34, -5.86), (-2.24, -6.23), (-1.08, -6.41),
]

# --- SG90 stock single-arm horn ---
HORN_LEN = 19.0
HUB_R = 3.6
TIP_R = 1.9
HORN_THICK = 2.0
HOLE_YS = (6.2, 9.8, 13.4, 17.0)
HOLE_R = 0.70
CLEAR = 0.25             # snug press/glue fit around the horn

# --- Solid body & pocket Z dimensions (mm) ---
BODY_THICK = 6.5         # total thickness (Z=0 solid back, Z=6.5 front pocket face)
POCKET_DEPTH = 2.4       # front recess for horn plate (Z=4.1..6.5)
SCREW_RECESS_R = 2.2     # blind recess at hub center for cross-screw head
SCREW_RECESS_EXTRA = 1.4 # stops at Z=2.7 → 2.7 mm solid back wall remains
PIN_BLIND_DEPTH = 1.6    # blind pilot holes into pocket floor → stops at Z=2.5 (solid back!)
BACK_WALL = BODY_THICK - POCKET_DEPTH  # 4.1 mm solid back wall under horn arm
FRONT_FILLET_R = 1.0     # soft cartoon quarter-round rim on +Z face
BACK_CHAMFER = 0.4       # subtle 45° bottom edge relief (still flat on bed)


def _horn_outline(inflate: float = 0.0) -> Polygon:
    hub = Point(0.0, 0.0).buffer(HUB_R + inflate, resolution=44)
    tip = Point(0.0, HORN_LEN).buffer(TIP_R + inflate, resolution=28)
    left, right = [], []
    for t in np.linspace(0.0, 1.0, 24):
        y = t * HORN_LEN
        r = (HUB_R + inflate) * (1.0 - t) + (TIP_R + inflate) * t
        left.append((-r, float(y)))
        right.append((r, float(y)))
    band = Polygon(left + list(reversed(right)))
    return unary_union([hub, tip, band]).buffer(0)


def _loft_polygons(layers: list[tuple[float, Polygon]], n_pts: int = 160) -> trimesh.Trimesh:
    """Build a watertight lofted mesh across (z, polygon) slices with smooth bevels."""
    # Resample each layer boundary to exactly n_pts with consistent arc-length alignment
    rings: list[np.ndarray] = []
    ref_start = None
    for z, poly in layers:
        ext = poly.exterior
        if not ext.is_ccw:
            poly = Polygon(list(ext.coords)[::-1])
            ext = poly.exterior
        coords = np.asarray(ext.coords[:-1], dtype=float)
        # align starting vertex closest to ref_start (or bottom-most point)
        if ref_start is None:
            idx0 = int(np.argmin(coords[:, 1]))
            ref_start = coords[idx0]
        else:
            idx0 = int(np.argmin(np.linalg.norm(coords - ref_start, axis=1)))
        coords = np.roll(coords, -idx0, axis=0)
        # uniform arc-length resample
        closed = np.vstack([coords, coords[0]])
        d = np.linalg.norm(np.diff(closed, axis=0), axis=1)
        s = np.concatenate([[0.0], np.cumsum(d)])
        s_u = np.linspace(0.0, s[-1], n_pts, endpoint=False)
        xu = np.interp(s_u, s, closed[:, 0])
        yu = np.interp(s_u, s, closed[:, 1])
        rings.append(np.column_stack([xu, yu, np.full(n_pts, z)]))

    verts_list = [r for r in rings]
    faces: list[list[int]] = []

    # Side quads between consecutive rings
    for li in range(len(rings) - 1):
        b0 = li * n_pts
        b1 = (li + 1) * n_pts
        for j in range(n_pts):
            jn = (j + 1) % n_pts
            faces.append([b0 + j, b0 + jn, b1 + jn])
            faces.append([b0 + j, b1 + jn, b1 + j])

    # Cap bottom (z = layers[0][0], normal -Z) & top (z = layers[-1][0], normal +Z)
    # Use earcut/triangulate_polygon for concave-safe caps!
    bot_poly = Polygon(rings[0][:, :2])
    top_poly = Polygon(rings[-1][:, :2])

    bot_v, bot_f = trimesh.creation.triangulate_polygon(bot_poly)
    top_v, top_f = trimesh.creation.triangulate_polygon(top_poly)

    # Stitch caps cleanly by welding vertices via merge_vertices
    side_verts = np.vstack(verts_list)
    bot_verts3 = np.column_stack([bot_v, np.full(len(bot_v), layers[0][0])])
    top_verts3 = np.column_stack([top_v, np.full(len(top_v), layers[-1][0])])

    off_bot = len(side_verts)
    off_top = off_bot + len(bot_verts3)

    # Reverse bottom cap winding for -Z normal
    bot_faces = [[int(a) + off_bot, int(c) + off_bot, int(b) + off_bot] for a, b, c in bot_f]
    top_faces = [[int(a) + off_top, int(b) + off_top, int(c) + off_top] for a, b, c in top_f]

    all_verts = np.vstack([side_verts, bot_verts3, top_verts3])
    all_faces = np.array(faces + bot_faces + top_faces, dtype=np.int64)
    mesh = trimesh.Trimesh(vertices=all_verts, faces=all_faces, process=True)
    return _repair(mesh)


def _make_body() -> trimesh.Trimesh:
    """Solid cartoon tail with flat print-bed back & soft rounded front rim."""
    base = Polygon(SKETCH_OUTLINE_MM).buffer(0)

    layers: list[tuple[float, Polygon]] = []
    # Subtle bottom chamfer (Z = 0 -> BACK_CHAMFER) so back face stays flat & crisp
    layers.append((0.0, base.buffer(-BACK_CHAMFER)))
    layers.append((BACK_CHAMFER, base))

    # Full vertical body up to start of front quarter-round fillet
    z_fillet_start = BODY_THICK - FRONT_FILLET_R
    layers.append((z_fillet_start, base))

    # Smooth 5-step quarter-round cartoon bevel on front (+Z) rim
    for k in range(1, 6):
        ang = (k / 5.0) * (math.pi / 2.0)
        z = z_fillet_start + FRONT_FILLET_R * math.sin(ang)
        inset = FRONT_FILLET_R * (1.0 - math.cos(ang))
        layers.append((z, base.buffer(-inset)))

    return _loft_polygons(layers, n_pts=160)


def _pocket_cutters() -> list[trimesh.Trimesh]:
    """Front recess ONLY — nothing ever pierces the solid back (Z=0)."""
    pocket2d = _horn_outline(CLEAR)
    z_floor = BODY_THICK - POCKET_DEPTH

    # Main teardrop recess opening onto front face (+Z = BODY_THICK)
    pocket = trimesh.creation.extrude_polygon(pocket2d, height=POCKET_DEPTH + 0.5)
    pocket.apply_translation([0, 0, z_floor])

    # Blind center counterbore for the SG90 cross-head screw
    screw_cb = trimesh.creation.cylinder(
        radius=SCREW_RECESS_R,
        height=SCREW_RECESS_EXTRA + 0.6,
        sections=36,
    )
    screw_cb.apply_translation(
        [0, 0, z_floor - SCREW_RECESS_EXTRA + (SCREW_RECESS_EXTRA + 0.6) / 2.0]
    )

    cuts = [pocket, screw_cb]
    # Blind alignment / glue / micro-screw pilot holes along the horn arm
    for y in HOLE_YS:
        pin = trimesh.creation.cylinder(
            radius=HOLE_R,
            height=PIN_BLIND_DEPTH + 0.6,
            sections=20,
        )
        pin.apply_translation(
            [0, y, z_floor - PIN_BLIND_DEPTH + (PIN_BLIND_DEPTH + 0.6) / 2.0]
        )
        cuts.append(pin)
    return cuts


def _repair(mesh: trimesh.Trimesh) -> trimesh.Trimesh:
    mesh = mesh.copy()
    mesh.merge_vertices()
    mesh.update_faces(mesh.unique_faces())
    mesh.remove_unreferenced_vertices()
    if not mesh.is_watertight:
        trimesh.repair.fill_holes(mesh)
    mesh.fix_normals()
    return mesh


def build() -> tuple[trimesh.Trimesh, dict]:
    body = _make_body()
    model = _repair(trimesh.boolean.difference([body, *_pocket_cutters()], engine="manifold"))

    meta = {
        "name": "cat_tail_sg90",
        "mount": "SG90 stock single-arm horn recessed in front pocket (solid unbroken back)",
        "stl": OUT_STL.name,
        "units": "mm",
        "bounds_mm": {
            "min": model.bounds[0].round(2).tolist(),
            "max": model.bounds[1].round(2).tolist(),
            "size": model.extents.round(2).tolist(),
        },
        "volume_cm3": round(float(model.volume) / 1000.0, 3),
        "faces": int(len(model.faces)),
        "watertight": bool(model.is_watertight),
        "horn": {
            "length_mm": HORN_LEN,
            "hub_r_mm": HUB_R,
            "tip_r_mm": TIP_R,
            "thickness_mm": HORN_THICK,
            "hole_ys_mm": list(HOLE_YS),
            "clearance_mm": CLEAR,
            "pocket_depth_mm": POCKET_DEPTH,
            "screw_head_counterbore_dia_mm": SCREW_RECESS_R * 2,
            "screw_head_counterbore_extra_depth_mm": SCREW_RECESS_EXTRA,
            "blind_pilot_hole_dia_mm": HOLE_R * 2,
        },
        "style": {
            "silhouette": "traced directly from user's cartoon sketch (~68 mm tall, chubby S-hook)",
            "body_thick_mm": BODY_THICK,
            "back_wall_under_arm_mm": BACK_WALL,
            "back_wall_under_hub_mm": round(BACK_WALL - SCREW_RECESS_EXTRA, 2),
            "front_bevel_r_mm": FRONT_FILLET_R,
            "front": "teardrop SG90 horn pocket",
            "back": "100% solid unbroken flat face",
        },
        "print": {
            "material": "PLA / PETG (white)",
            "layer_h_mm": 0.16,
            "infill_pct": 20,
            "walls": 3,
            "orientation": "back face (Z=0) flat on bed, pocket facing up — ZERO supports",
            "supports": "none",
            "assembly": [
                "1. 尾舵机通电归中到 90°，先用原装螺丝把白色单臂连杆竖直固定在舵机花键上",
                "2. 把尾巴的正面凹槽套在白色单臂连杆上（中心盲沉孔会避让十字螺丝头）",
                "3. 若紧配合偏松，可在凹槽内点少量 502/热熔胶，或穿过连杆小孔拧入短 M1.4 螺丝到盲孔加固",
                "4. 背面完全打实无孔，装上后从后方看就是完整光滑的卡通猫尾",
            ],
        },
    }
    return model, meta


def _render_preview(mesh: trimesh.Trimesh, path: Path) -> None:
    verts = mesh.vertices.copy()
    faces = mesh.faces
    center = (verts.min(axis=0) + verts.max(axis=0)) / 2.0
    v0 = verts - center

    # Compute true per-face normals
    fn = mesh.face_normals

    W, H = 1360, 460
    img = Image.new("RGB", (W, H), (22, 24, 30))
    draw = ImageDraw.Draw(img)

    # 3/4 isometric rotation matrix (tilt so front pocket & thickness & bevel all show!)
    rx = math.radians(-26)
    ry = math.radians(32)
    Rx = np.array([[1, 0, 0], [0, math.cos(rx), -math.sin(rx)], [0, math.sin(rx), math.cos(rx)]])
    Ry = np.array([[math.cos(ry), 0, math.sin(ry)], [0, 1, 0], [-math.sin(ry), 0, math.cos(ry)]])
    Riso = Rx @ Ry

    panels = [
        ("Front (Pocket)", "front"),
        ("3/4 View (Pocket & Rim)", "iso"),
        ("Side (Thickness 6.5mm)", "side"),
        ("Back (100% Solid)", "back"),
    ]
    pw = W // len(panels)

    for pi, (title, mode) in enumerate(panels):
        if mode == "front":
            V = v0.copy()
            N = fn.copy()
            light = np.array([0.22, 0.35, 0.91])
        elif mode == "back":
            # rotate 180° around Y so back (-Z) faces camera (+Z)
            V = np.column_stack([-v0[:, 0], v0[:, 1], -v0[:, 2]])
            N = np.column_stack([-fn[:, 0], fn[:, 1], -fn[:, 2]])
            light = np.array([0.22, 0.35, 0.91])
        elif mode == "side":
            # look from +X (show Z horizontally, Y vertically)
            V = np.column_stack([v0[:, 2], v0[:, 1], -v0[:, 0]])
            N = np.column_stack([fn[:, 2], fn[:, 1], -fn[:, 0]])
            light = np.array([0.25, 0.35, 0.90])
        else:  # iso
            V = v0 @ Riso.T
            N = fn @ Riso.T
            light = np.array([0.30, 0.42, 0.85])
        light = light / np.linalg.norm(light)

        # Backface culling for crisp solid look + painter's sort
        vis = N[:, 2] > -0.05
        f_vis = faces[vis]
        n_vis = N[vis]
        depth = V[f_vis, 2].mean(axis=1)
        order = np.argsort(depth)

        xmin, xmax = float(V[:, 0].min()), float(V[:, 0].max())
        ymin, ymax = float(V[:, 1].min()), float(V[:, 1].max())
        span_x = max(xmax - xmin, 10.0)
        span_y = max(ymax - ymin, 10.0)
        scale = min((pw - 44) / span_x, (H - 95) / span_y)

        cx = pi * pw + pw / 2.0
        cy = H / 2.0 + 10.0
        mx = (xmin + xmax) / 2.0
        my = (ymin + ymax) / 2.0

        for idx in order:
            tri = f_vis[idx]
            poly = [
                (cx + (V[i, 0] - mx) * scale, cy - (V[i, 1] - my) * scale)
                for i in tri
            ]
            ndotl = max(0.0, float(n_vis[idx] @ light))
            # Slightly darker shade inside pocket depth for visual readability
            z_orig = verts[tri, 2].mean()
            ao = 0.72 if (mode in ("front", "iso") and z_orig < BODY_THICK - 0.8 and n_vis[idx, 2] > 0.7) else 1.0
            shade = (0.34 + 0.64 * ndotl) * ao
            r = int(min(255, 242 * shade))
            g = int(min(255, 240 * shade))
            b = int(min(255, 235 * shade))
            draw.polygon(poly, fill=(r, g, b))

        draw.rectangle([pi * pw + 8, 8, (pi + 1) * pw - 8, 34], fill=(38, 42, 52))
        draw.text((pi * pw + 16, 14), title, fill=(228, 232, 240))
        bar = 10.0 * scale
        bx0, by0 = pi * pw + 18, H - 26
        draw.line([(bx0, by0), (bx0 + bar, by0)], fill=(185, 192, 208), width=2)
        draw.text((bx0, by0 - 15), "10 mm", fill=(165, 172, 186))

    draw.text(
        (16, H - 14),
        f"CleverDog cartoon cat_tail_sg90 | {mesh.extents[0]:.1f} x {mesh.extents[1]:.1f} x {mesh.extents[2]:.1f} mm | front pocket + 100% solid back",
        fill=(130, 138, 154),
    )
    img.save(path)


def _write_readme(meta: dict) -> None:
    size = meta["bounds_mm"]["size"]
    text = f"""# CleverDog 可打印件 · 卡通猫尾巴（按手绘轮廓 · 正面凹槽 / 背面打实）

轮廓直接按你的手绘卡通猫尾提取，圆润厚实：**正面挖水滴形凹槽嵌入 SG90 原装单臂连杆，背面完全打实无孔**。

## 文件

| 文件 | 说明 |
|------|------|
| `cat_tail_sg90.stl` | 可直接切片打印 |
| `cat_tail_sg90.json` | 尺寸与装配参数 |
| `cat_tail_sg90_preview.png` | 四视图预览（正面凹槽 / 3/4 立体 / 侧面厚度 / 实心背面） |
| `gen_cat_tail_sg90.py` | 参数化重生脚本 |

## 尺寸

- 外包络：**{size[0]} × {size[1]} × {size[2]} mm**（高约 **{size[1]:.1f} mm ≈ 6.8 cm**）
- 整体厚度：**{meta['style']['body_thick_mm']} mm**
  - 正面凹槽深 **{meta['horn']['pocket_depth_mm']} mm**（含中心螺丝头盲沉孔 + 4 个盲定位孔）
  - 背面完全打实：连杆区背壁 **{meta['style']['back_wall_under_arm_mm']} mm**，螺丝沉孔处背壁 **{meta['style']['back_wall_under_hub_mm']} mm**
  - 正面外缘带 **{meta['style']['front_bevel_r_mm']} mm** 卡通圆角倒角
- 体积：**{meta['volume_cm3']} cm³**（约 {meta['volume_cm3'] * 1.24:.1f} g PLA），水密：`{meta['watertight']}`

## 打印建议

- 材料：白色 / 米白 PLA 或 PETG（与外壳一致）
- 层高 0.16 mm，墙 3 圈，填充 20%
- **实心背面（Z=0）直接平放热床、凹槽朝上，全程免支撑**

## 装配

1. 尾舵机通电归中到 **90°**，先用原装螺丝把白色单臂连杆竖直固定在舵机花键上
2. 把猫尾巴的正面水滴形凹槽直接套在白色单臂连杆上（中心盲沉孔会避让十字螺丝头）
3. 如需更紧固，可在凹槽内点少量 502 / 热熔胶，或经连杆小孔拧入短 M1.4 螺丝进盲孔
4. 背面完全打实无孔，装好后从后方看是一块光滑完整的卡通猫尾

## 重生

```bash
python hardware/printable/gen_cat_tail_sg90.py
```
"""
    OUT_README.write_text(text, encoding="utf-8")


def main() -> int:
    model, meta = build()
    model.export(OUT_STL)
    OUT_JSON.write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    _render_preview(model, OUT_PREVIEW)
    _write_readme(meta)
    print(json.dumps(meta, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
