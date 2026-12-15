#!/usr/bin/env python3
"""Enlarge the cat ears on the official CleverDog shell STEP (minimal tweak).

Source: 参考资料/桌面宠物模型/.../桌面宠物模型已打好孔且头部已加厚.STEP
Original ears are tiny boxes ~y=31→35, |z|≈14.3→17.7, x≈-48.5→-46.5.
This script fuses taller triangular ears onto that solid and exports STL/STEP.
"""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import trimesh
from PIL import Image, ImageDraw
from OCP.BRepAlgoAPI import BRepAlgoAPI_Fuse
from OCP.BRepBndLib import BRepBndLib
from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeFace, BRepBuilderAPI_MakePolygon
from OCP.BRepMesh import BRepMesh_IncrementalMesh
from OCP.BRepPrimAPI import BRepPrimAPI_MakePrism
from OCP.Bnd import Bnd_Box
from OCP.IFSelect import IFSelect_RetDone
from OCP.STEPControl import STEPControl_AsIs, STEPControl_Reader, STEPControl_Writer
from OCP.TopAbs import TopAbs_FACE
from OCP.TopExp import TopExp_Explorer
from OCP.TopLoc import TopLoc_Location
from OCP.TopoDS import TopoDS
from OCP.BRep import BRep_Tool
from OCP.gp import gp_Pnt, gp_Vec

ROOT = Path(__file__).resolve().parents[2]
HERE = Path(__file__).resolve().parent
SRC_STEP = (
    ROOT
    / "参考资料"
    / "桌面宠物模型"
    / "桌面宠物模型"
    / "桌面宠物模型已打好孔且头部已加厚.STEP"
)
OUT_STL = HERE / "shell_bigger_ears.stl"
OUT_STEP = HERE / "shell_bigger_ears.step"
OUT_JSON = HERE / "shell_bigger_ears.json"
OUT_PREVIEW = HERE / "shell_bigger_ears_preview.png"

# --- ear tweak (mm), relative to original stub ---
EAR_BASE_Y = 30.8          # sits on existing head top ledge (y≈31)
EAR_TIP_Y = 50.0           # was 35 → +15 mm taller
EAR_CENTER_Z = 16.0        # original ear center |z|
EAR_HALF_W = 6.0           # base half-width along Z (was ~1.7)
EAR_X0 = -49.2             # front face of ear (near OLED face x=-50)
EAR_THICK_X = 3.2          # ear wall thickness toward +X (into head)


def _load_step(path: Path):
    reader = STEPControl_Reader()
    if reader.ReadFile(str(path)) != IFSelect_RetDone:
        raise RuntimeError(f"cannot read {path}")
    reader.TransferRoots()
    return reader.OneShape()


def _make_ear(z_sign: float):
    """Triangular ear prism. z_sign=+1 left (+Z), -1 right (-Z)."""
    z_c = EAR_CENTER_Z * z_sign
    z_out = (EAR_CENTER_Z + EAR_HALF_W) * z_sign
    z_in = (EAR_CENTER_Z - EAR_HALF_W) * z_sign
    poly = BRepBuilderAPI_MakePolygon()
    poly.Add(gp_Pnt(EAR_X0, EAR_BASE_Y, z_in))
    poly.Add(gp_Pnt(EAR_X0, EAR_BASE_Y, z_out))
    poly.Add(gp_Pnt(EAR_X0, EAR_TIP_Y, z_c))
    poly.Close()
    face = BRepBuilderAPI_MakeFace(poly.Wire(), True).Face()
    return BRepPrimAPI_MakePrism(face, gp_Vec(EAR_THICK_X, 0.0, 0.0)).Shape()


def _bbox(shape):
    box = Bnd_Box()
    BRepBndLib.Add_s(shape, box, True)
    mn, mx = box.CornerMin(), box.CornerMax()
    return {
        "min": [round(mn.X(), 3), round(mn.Y(), 3), round(mn.Z(), 3)],
        "max": [round(mx.X(), 3), round(mx.Y(), 3), round(mx.Z(), 3)],
        "size": [
            round(mx.X() - mn.X(), 3),
            round(mx.Y() - mn.Y(), 3),
            round(mx.Z() - mn.Z(), 3),
        ],
    }


def _shape_to_trimesh(shape, tol: float = 0.18) -> trimesh.Trimesh:
    BRepMesh_IncrementalMesh(shape, tol, False, 0.4, True)
    verts: list[tuple[float, float, float]] = []
    faces: list[tuple[int, int, int]] = []
    explorer = TopExp_Explorer(shape, TopAbs_FACE)
    while explorer.More():
        face = TopoDS.Face(explorer.Current())
        loc = TopLoc_Location()
        tri = BRep_Tool.Triangulation_s(face, loc)
        if tri is None:
            explorer.Next()
            continue
        trsf = loc.Transformation()
        base = len(verts)
        for i in range(1, tri.NbNodes() + 1):
            p = tri.Node(i).Transformed(trsf)
            verts.append((p.X(), p.Y(), p.Z()))
        from OCP.TopAbs import TopAbs_REVERSED

        flip = face.Orientation() == TopAbs_REVERSED
        for i in range(1, tri.NbTriangles() + 1):
            a, b, c = tri.Triangle(i).Get()
            a, b, c = base + a - 1, base + b - 1, base + c - 1
            faces.append((a, c, b) if flip else (a, b, c))
        explorer.Next()
    mesh = trimesh.Trimesh(vertices=np.asarray(verts), faces=np.asarray(faces), process=True)
    mesh.merge_vertices()
    mesh.update_faces(mesh.unique_faces())
    mesh.remove_unreferenced_vertices()
    mesh.fix_normals()
    return mesh


def build():
    if not SRC_STEP.is_file():
        raise FileNotFoundError(SRC_STEP)
    body = _load_step(SRC_STEP)
    ear_l = _make_ear(+1.0)
    ear_r = _make_ear(-1.0)
    fused = BRepAlgoAPI_Fuse(body, ear_l).Shape()
    fused = BRepAlgoAPI_Fuse(fused, ear_r).Shape()
    return fused


def export_step(shape, path: Path) -> None:
    writer = STEPControl_Writer()
    writer.Transfer(shape, STEPControl_AsIs)
    status = writer.Write(str(path))
    if status != IFSelect_RetDone:
        raise RuntimeError(f"STEP write failed: {status}")


def export_stl(shape, path: Path, tol: float = 0.18) -> trimesh.Trimesh:
    mesh = _shape_to_trimesh(shape, tol=tol)
    mesh.export(path)
    return mesh


def _render_preview(mesh: trimesh.Trimesh, path: Path) -> None:
    verts = mesh.vertices.copy()
    faces = mesh.faces
    center = (verts.min(0) + verts.max(0)) / 2.0
    v0 = verts - center
    fn = mesh.face_normals

    W, H = 1200, 420
    img = Image.new("RGB", (W, H), (24, 26, 32))
    draw = ImageDraw.Draw(img)
    panels = [
        ("front (-X) ears", "front"),
        ("3/4 head", "iso"),
        ("side", "side"),
    ]
    pw = W // 3
    import math

    rx, ry = math.radians(-20), math.radians(35)
    Rx = np.array([[1, 0, 0], [0, math.cos(rx), -math.sin(rx)], [0, math.sin(rx), math.cos(rx)]])
    Ry = np.array([[math.cos(ry), 0, math.sin(ry)], [0, 1, 0], [-math.sin(ry), 0, math.cos(ry)]])
    Riso = Rx @ Ry

    for pi, (title, mode) in enumerate(panels):
        if mode == "front":
            # look from -X toward +X: map (z,y) to screen, depth = -x
            V = np.column_stack([v0[:, 2], v0[:, 1], -v0[:, 0]])
            N = np.column_stack([fn[:, 2], fn[:, 1], -fn[:, 0]])
        elif mode == "side":
            V = np.column_stack([v0[:, 0], v0[:, 1], v0[:, 2]])
            N = fn.copy()
        else:
            V = v0 @ Riso.T
            N = fn @ Riso.T
        light = np.array([0.25, 0.4, 0.88])
        light /= np.linalg.norm(light)
        vis = N[:, 2] > -0.02
        f_vis = faces[vis]
        n_vis = N[vis]
        depth = V[f_vis, 2].mean(axis=1)
        order = np.argsort(depth)
        xmin, xmax = float(V[:, 0].min()), float(V[:, 0].max())
        ymin, ymax = float(V[:, 1].min()), float(V[:, 1].max())
        scale = min((pw - 40) / max(xmax - xmin, 1), (H - 90) / max(ymax - ymin, 1))
        cx = pi * pw + pw / 2
        cy = H / 2 + 8
        mx, my = (xmin + xmax) / 2, (ymin + ymax) / 2
        for idx in order[:: max(1, len(order) // 8000)]:
            tri = f_vis[idx]
            poly = [(cx + (V[i, 0] - mx) * scale, cy - (V[i, 1] - my) * scale) for i in tri]
            shade = 0.35 + 0.65 * max(0.0, float(n_vis[idx] @ light))
            c = int(220 * shade)
            draw.polygon(poly, fill=(c, c - 1, max(0, c - 4)))
        draw.rectangle([pi * pw + 8, 8, (pi + 1) * pw - 8, 34], fill=(40, 44, 54))
        draw.text((pi * pw + 14, 12), title, fill=(220, 224, 232))
        bar = 10 * scale
        draw.line([(pi * pw + 18, H - 26), (pi * pw + 18 + bar, H - 26)], fill=(180, 186, 200), width=2)
        draw.text((pi * pw + 18, H - 40), "10 mm", fill=(160, 166, 180))
    draw.text((16, H - 14), "CleverDog shell · bigger ears tweak on official STEP", fill=(130, 138, 150))
    img.save(path)


def main() -> int:
    shape = build()
    bb = _bbox(shape)
    export_step(shape, OUT_STEP)
    mesh = export_stl(shape, OUT_STL, tol=0.2)
    _render_preview(mesh, OUT_PREVIEW)

    meta = {
        "name": "shell_bigger_ears",
        "source_step": str(SRC_STEP.relative_to(ROOT)).replace("\\", "/"),
        "stl": OUT_STL.name,
        "step": OUT_STEP.name,
        "units": "mm",
        "bounds_mm": bb,
        "ear_tweak": {
            "original_tip_y_mm": 35.0,
            "new_tip_y_mm": EAR_TIP_Y,
            "delta_height_mm": EAR_TIP_Y - 35.0,
            "base_y_mm": EAR_BASE_Y,
            "center_z_mm": EAR_CENTER_Z,
            "base_half_width_z_mm": EAR_HALF_W,
            "thickness_x_mm": EAR_THICK_X,
        },
        "faces_mesh": int(len(mesh.faces)),
        "print": {
            "material": "PLA / PETG white",
            "note": "Same as original shell; send STL or STEP to 代打. Ears only enlarged.",
            "orientation": "follow original shell print orientation from the shop / previous order",
        },
    }
    OUT_JSON.write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")

    # Append short note to printable README if present
    readme = HERE / "README.md"
    note = (
        "\n\n## 外壳 · 放大耳朵版\n\n"
        "基于官方 `桌面宠物模型已打好孔且头部已加厚.STEP`，仅把猫耳从 y=35 加高到 "
        f"**y={EAR_TIP_Y:.0f}**（+{EAR_TIP_Y - 35:.0f} mm），底座加宽。\n\n"
        f"- `{OUT_STL.name}` / `{OUT_STEP.name}` — 代打直接发其中一个即可\n"
        f"- `{OUT_PREVIEW.name}` — 预览\n"
        "- 重生：`python hardware/printable/gen_shell_bigger_ears.py`\n"
    )
    if readme.is_file():
        text = readme.read_text(encoding="utf-8")
        if "shell_bigger_ears" not in text:
            readme.write_text(text.rstrip() + note, encoding="utf-8")
    else:
        readme.write_text("# CleverDog printable\n" + note, encoding="utf-8")

    print(json.dumps(meta, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
