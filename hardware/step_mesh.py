"""Tessellate the official printed-shell STEP into a compact triangle mesh for the web twin.

Needs the optional dependency `cadquery-ocp` (pip install cadquery-ocp); the sim itself does not.

Writes hardware/shell_mesh.json:
  {"source", "units": "mm", "bbox_min", "bbox_max", "vertices": [x,y,z,...], "triangles": [a,b,c,...],
   "normals": [nx,ny,nz,...]}   (per-vertex, smooth only across a face, so flat faces stay crisp)

Run:  python hardware/step_mesh.py [--step PATH] [--tol 0.12]
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
OUT = Path(__file__).with_name("shell_mesh.json")


def default_step() -> Path:
    base = ROOT / "参考资料" / "桌面宠物模型" / "桌面宠物模型"
    if not base.is_dir():
        base = ROOT / "1779162144796820" / "桌面宠物模型" / "桌面宠物模型"
    for c in sorted(base.glob("*.STEP")):
        if "1.9" in c.name:
            return c
    return sorted(base.glob("*.STEP"))[0]


def tessellate(step: Path, tol: float = 0.12) -> dict:
    from OCP.BRep import BRep_Tool
    from OCP.BRepMesh import BRepMesh_IncrementalMesh
    from OCP.IFSelect import IFSelect_RetDone
    from OCP.STEPControl import STEPControl_Reader
    from OCP.TopAbs import TopAbs_FACE, TopAbs_REVERSED
    from OCP.TopExp import TopExp_Explorer
    from OCP.TopLoc import TopLoc_Location
    from OCP.TopoDS import TopoDS

    reader = STEPControl_Reader()
    if reader.ReadFile(str(step)) != IFSelect_RetDone:
        raise RuntimeError(f"cannot read {step}")
    reader.TransferRoots()
    shape = reader.OneShape()
    BRepMesh_IncrementalMesh(shape, tol, False, 0.35, True)

    verts: list[tuple[float, float, float]] = []
    tris: list[tuple[int, int, int]] = []
    face_ids: list[int] = []
    explorer = TopExp_Explorer(shape, TopAbs_FACE)
    fid = 0
    while explorer.More():
        face = TopoDS.Face(explorer.Current())
        loc = TopLoc_Location()
        tri = BRep_Tool.Triangulation_s(face, loc)
        if tri is not None:
            trsf = loc.Transformation()
            base = len(verts)
            for i in range(1, tri.NbNodes() + 1):
                p = tri.Node(i).Transformed(trsf)
                verts.append((p.X(), p.Y(), p.Z()))
            flip = face.Orientation() == TopAbs_REVERSED
            for i in range(1, tri.NbTriangles() + 1):
                a, b, c = tri.Triangle(i).Get()
                a, b, c = base + a - 1, base + b - 1, base + c - 1
                tris.append((a, c, b) if flip else (a, b, c))
                face_ids.append(fid)
        fid += 1
        explorer.Next()

    v = np.array(verts, dtype=np.float64)
    t = np.array(tris, dtype=np.int64)
    n = np.cross(v[t[:, 1]] - v[t[:, 0]], v[t[:, 2]] - v[t[:, 0]])
    area = np.linalg.norm(n, axis=1)
    n = n / np.maximum(area[:, None], 1e-12)
    vn = np.zeros_like(v)
    for k in range(3):
        np.add.at(vn, t[:, k], n * area[:, None])
    vn /= np.maximum(np.linalg.norm(vn, axis=1)[:, None], 1e-12)
    return {
        "source": str(step.relative_to(ROOT)).replace("\\", "/"),
        "units": "mm",
        "tolerance_mm": tol,
        "bbox_min": [round(float(x), 2) for x in v.min(axis=0)],
        "bbox_max": [round(float(x), 2) for x in v.max(axis=0)],
        "vertices": [round(float(x), 2) for x in v.reshape(-1)],
        "normals": [round(float(x), 3) for x in vn.reshape(-1)],
        "triangles": [int(x) for x in t.reshape(-1)],
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--step", default="")
    parser.add_argument("--tol", type=float, default=0.12)
    args = parser.parse_args()
    step = Path(args.step) if args.step else default_step()
    doc = tessellate(step, args.tol)
    OUT.write_text(json.dumps(doc, ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8")
    print(
        f"wrote {OUT.name}: {len(doc['vertices']) // 3} vertices, {len(doc['triangles']) // 3} triangles, "
        f"bbox {doc['bbox_min']} .. {doc['bbox_max']}, {OUT.stat().st_size // 1024} KB"
    )


if __name__ == "__main__":
    main()
