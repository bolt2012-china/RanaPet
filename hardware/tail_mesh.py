#!/usr/bin/env python3
"""Bake hardware/printable/cat_tail_sg90.stl into hardware/tail_mesh.json for the WebGL twin.

The printable STL is in horn-local mm:
  origin = hub, +Y up the arm, Z=0 solid back, Z=+body_thick pocket face.

The twin horn frame has the stock plate midplane at z=0 and the servo toward -Z.
We flip/offset Z so the solid back faces +Z (rear of the dog after rotY(90)) and the
pocket seats on the horn midplane — then the twin can draw the mesh with the same
transform as the stock tail horn.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np
import trimesh

ROOT = Path(__file__).resolve().parents[1]
STL = ROOT / "hardware" / "printable" / "cat_tail_sg90.stl"
META = ROOT / "hardware" / "printable" / "cat_tail_sg90.json"
OUT = ROOT / "hardware" / "tail_mesh.json"


def bake(stl_path: Path = STL, out_path: Path = OUT) -> dict:
    if not stl_path.is_file():
        raise FileNotFoundError(stl_path)
    mesh = trimesh.load_mesh(stl_path, force="mesh")
    if isinstance(mesh, trimesh.Scene):
        mesh = trimesh.util.concatenate(tuple(mesh.geometry.values()))

    body_thick = 6.5
    pocket_depth = 2.4
    if META.is_file():
        meta = json.loads(META.read_text(encoding="utf-8"))
        body_thick = float(meta.get("style", {}).get("body_thick_mm", body_thick))
        pocket_depth = float(meta.get("horn", {}).get("pocket_depth_mm", pocket_depth))

    # z' = body_thick - z  → solid back to +Z, pocket opens toward -Z (servo)
    # then shift so pocket midplane ≈ horn midplane (z=0)
    z_shift = -(pocket_depth / 2.0)
    v = np.asarray(mesh.vertices, dtype=np.float64).copy()
    v[:, 2] = body_thick - v[:, 2] + z_shift

    baked = trimesh.Trimesh(vertices=v, faces=mesh.faces, process=True)
    baked.fix_normals()
    # twinUploadShell expects per-vertex normals matching the vertex list (indexed)
    vn = np.asarray(baked.vertex_normals, dtype=np.float64)

    payload = {
        "source": str(stl_path.relative_to(ROOT)).replace("\\", "/"),
        "units": "mm",
        "frame": "tail_horn_local (+Y up arm, +Z outward/rear after rotY(90))",
        "z_bake": {
            "body_thick_mm": body_thick,
            "pocket_depth_mm": pocket_depth,
            "formula": "z' = body_thick - z - pocket_depth/2",
        },
        "bbox_min": baked.bounds[0].round(3).tolist(),
        "bbox_max": baked.bounds[1].round(3).tolist(),
        "vertices": baked.vertices.reshape(-1).round(4).tolist(),
        "normals": vn.reshape(-1).round(5).tolist(),
        "triangles": baked.faces.reshape(-1).astype(int).tolist(),
    }
    out_path.write_text(json.dumps(payload, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    return {
        "ok": True,
        "out": str(out_path.relative_to(ROOT)).replace("\\", "/"),
        "verts": int(len(baked.vertices)),
        "faces": int(len(baked.faces)),
        "bbox_min": payload["bbox_min"],
        "bbox_max": payload["bbox_max"],
        "bytes": out_path.stat().st_size,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="Bake cat_tail STL → tail_mesh.json for sim twin")
    ap.add_argument("--stl", type=Path, default=STL)
    ap.add_argument("--out", type=Path, default=OUT)
    args = ap.parse_args()
    info = bake(args.stl, args.out)
    print(json.dumps(info, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
