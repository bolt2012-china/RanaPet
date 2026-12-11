"""Extract lightweight 3D shell geometry directly from the official SolidWorks STEP file.

ISO-10303-21 STEP files are ASCII text. Without requiring OpenCASCADE/FreeCAD,
we parse CARTESIAN_POINT, VERTEX_POINT, and EDGE_CURVE entities to obtain:
- exact bounding box in millimetres
- sub-sampled straight-line shell wireframe segments for the browser digital twin

Run:
    python hardware/cad_extract.py
"""

from __future__ import annotations

import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT_PATH = Path(__file__).resolve().with_name("cad_shell.json")

_PT_RE = re.compile(
    r"#(\d+)\s*=\s*CARTESIAN_POINT\s*\(\s*'[^']*'\s*,\s*\(\s*([^)]+)\s*\)\s*\)"
)
_VERT_RE = re.compile(r"#(\d+)\s*=\s*VERTEX_POINT\s*\(\s*'[^']*'\s*,\s*#(\d+)\s*\)")
_EDGE_RE = re.compile(
    r"#(\d+)\s*=\s*EDGE_CURVE\s*\(\s*'[^']*'\s*,\s*#(\d+)\s*,\s*#(\d+)\s*,\s*#(\d+)"
)
_LINE_RE = re.compile(r"#(\d+)\s*=\s*LINE\s*\(")


def find_default_step() -> Path:
    candidates: list[Path] = []
    for base in ("参考资料", "1779162144796820"):
        root = ROOT / base
        if root.is_dir():
            candidates = sorted(root.rglob("*.STEP"))
            if candidates:
                break
    if not candidates:
        raise FileNotFoundError("No .STEP model found under 参考资料/ or 1779162144796820/")
    for c in candidates:
        if "1.9" in c.name:
            return c
    return candidates[0]


def extract_step_shell(step_path: Path | None = None, max_edges: int = 450) -> dict:
    step_path = step_path or find_default_step()
    if not step_path.is_file():
        raise FileNotFoundError(f"STEP file not found: {step_path}")
    text = step_path.read_bytes().decode("gbk", errors="replace")

    points: dict[int, tuple[float, float, float]] = {}
    for eid, body in _PT_RE.findall(text):
        vals = [float(x) for x in body.split(",")]
        if len(vals) == 3:
            points[int(eid)] = (vals[0], vals[1], vals[2])

    verts: dict[int, tuple[float, float, float]] = {}
    for vid, pid in _VERT_RE.findall(text):
        pt = points.get(int(pid))
        if pt is not None:
            verts[int(vid)] = pt

    line_ids = {int(lid) for lid in _LINE_RE.findall(text)}

    edges: list[tuple[float, tuple[float, float, float], tuple[float, float, float]]] = []
    seen: set[tuple[tuple[float, ...], tuple[float, ...]]] = set()
    for _eid, v1, v2, geom in _EDGE_RE.findall(text):
        if int(geom) not in line_ids:
            continue
        p1 = verts.get(int(v1))
        p2 = verts.get(int(v2))
        if p1 is None or p2 is None:
            continue
        q1 = tuple(round(c, 2) for c in p1)
        q2 = tuple(round(c, 2) for c in p2)
        if q1 == q2:
            continue
        key = (q1, q2) if q1 < q2 else (q2, q1)
        if key in seen:
            continue
        seen.add(key)
        dx, dy, dz = p2[0] - p1[0], p2[1] - p1[1], p2[2] - p1[2]
        length = (dx * dx + dy * dy + dz * dz) ** 0.5
        if length >= 2.0:
            edges.append((length, q1, q2))

    edges.sort(key=lambda item: item[0], reverse=True)
    kept = edges[:max_edges]

    all_coords = list(verts.values()) or list(points.values())
    xs = [p[0] for p in all_coords]
    ys = [p[1] for p in all_coords]
    zs = [p[2] for p in all_coords]
    bbox_min = [round(min(xs), 2), round(min(ys), 2), round(min(zs), 2)]
    bbox_max = [round(max(xs), 2), round(max(ys), 2), round(max(zs), 2)]
    size = [round(bbox_max[i] - bbox_min[i], 2) for i in range(3)]
    center = [round((bbox_min[i] + bbox_max[i]) / 2.0, 2) for i in range(3)]

    return {
        "source": str(step_path.relative_to(ROOT)).replace("\\", "/"),
        "units": "mm",
        "vertex_count": len(verts),
        "total_straight_edges": len(edges),
        "bbox_min_mm": bbox_min,
        "bbox_max_mm": bbox_max,
        "size_mm": size,
        "center_mm": center,
        "segments": [[list(p1), list(p2)] for _, p1, p2 in kept],
    }


def main() -> None:
    doc = extract_step_shell()
    OUT_PATH.write_text(json.dumps(doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(
        f"wrote {OUT_PATH.name}: size_mm={doc['size_mm']}, "
        f"vertices={doc['vertex_count']}, segments={len(doc['segments'])}"
    )


if __name__ == "__main__":
    main()
