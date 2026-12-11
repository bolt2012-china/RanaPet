"""Render official 1.3 inch SH1106 faces from OLED_Data.c plus user custom faces.

OLED_ShowImage stores each page as 8 vertical pixels, bit 0 at the top of
the page. OLED_SetCursor adds 2 to the column for the SH1106 glass; that
offset stays in the driver, so these pictures are still 128x64 and column 0
is the left edge of the glass. The module is all blue.

Built-in faces (Face_Mode 0..6) stay in the official OLED_Data.c.
User-created custom faces (Face_Mode >= 7) are stored in
firmware/custom_faces.json and synced to firmware/src/custom_faces.h so
PlatformIO compiles them straight into the STM32 AI-Bridge firmware without
mutating the official vendor source files.
"""

from __future__ import annotations

import base64
import io
import json
import re
from functools import lru_cache
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _oled_data_c() -> Path:
    for base in (ROOT / "参考资料", ROOT / "1779162144796820"):
        cand = base / "桌面宠物代码" / "桌面宠物代码(4.2号更新)" / "HardWare" / "OLED_Data.c"
        if cand.is_file():
            return cand
    return ROOT / "参考资料" / "桌面宠物代码" / "桌面宠物代码(4.2号更新)" / "HardWare" / "OLED_Data.c"


DATA_C = _oled_data_c()
CUSTOM_FACES_JSON = ROOT / "firmware" / "custom_faces.json"
CUSTOM_FACES_HEADER = ROOT / "firmware" / "src" / "custom_faces.h"

WIDTH, HEIGHT = 128, 64
_NAME = re.compile(r"Face_[A-Za-z0-9_]{1,32}")

BUILTIN_FACE_ORDER: list[tuple[int, str]] = [
    (0, "Face_sleep"),
    (1, "Face_stare"),
    (2, "Face_happy"),
    (3, "Face_mania"),
    (4, "Face_very_happy"),
    (5, "Face_eyes"),
    (6, "Face_hello"),
]
_BUILTIN_NAMES = {name for _, name in BUILTIN_FACE_ORDER}


def normalize_face_name(raw: str) -> str:
    s = str(raw or "").strip()
    if not s:
        raise ValueError("face name cannot be empty")
    if not s.startswith("Face_"):
        s = "Face_" + s
    if not _NAME.fullmatch(s):
        raise ValueError("face name must use letters, digits, or underscore (e.g. Face_wink)")
    return s


def _load_custom_doc() -> list[dict]:
    if not CUSTOM_FACES_JSON.is_file():
        return []
    try:
        raw = json.loads(CUSTOM_FACES_JSON.read_text(encoding="utf-8"))
        items = raw.get("faces", []) if isinstance(raw, dict) else []
        out = []
        for it in items:
            if (
                isinstance(it, dict)
                and isinstance(it.get("name"), str)
                and _NAME.fullmatch(it["name"])
                and isinstance(it.get("mode"), int)
                and isinstance(it.get("pages"), list)
                and len(it["pages"]) == (WIDTH * HEIGHT // 8)
            ):
                out.append(it)
        return sorted(out, key=lambda x: x["mode"])
    except Exception:
        return []


def _save_custom_doc(items: list[dict]) -> None:
    CUSTOM_FACES_JSON.parent.mkdir(parents=True, exist_ok=True)
    doc = {"faces": sorted(items, key=lambda x: x["mode"])}
    CUSTOM_FACES_JSON.write_text(
        json.dumps(doc, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    sync_custom_faces_header(doc["faces"])


def sync_custom_faces_header(items: list[dict] | None = None) -> Path:
    """Emit firmware/src/custom_faces.h for PlatformIO STM32 AI-Bridge builds."""
    entries = _load_custom_doc() if items is None else items
    lines = [
        "#ifndef __CUSTOM_FACES_H",
        "#define __CUSTOM_FACES_H",
        "",
        "#include <stdint.h>",
        "#include \"OLED.h\"",
        "",
        "/* Auto-generated from firmware/custom_faces.json by sim/oled_render.py.",
        " * Do not edit manually.",
        " */",
        "",
        f"#define CUSTOM_FACE_COUNT {len(entries)}U",
        "",
    ]

    for it in entries:
        name = it["name"]
        pages = [int(b) & 0xFF for b in it["pages"]]
        lines.append(f"static const uint8_t {name}[] = {{")
        for i in range(0, len(pages), 16):
            chunk = ",".join(f"0x{b:02X}" for b in pages[i : i + 16])
            lines.append(f"    {chunk},")
        lines.append("};")
        lines.append("")

    lines.extend(
        [
            "static inline uint8_t AI_HasCustomFace(uint16_t mode)",
            "{",
        ]
    )
    if entries:
        lines.append("    switch (mode) {")
        for it in entries:
            lines.append(f"    case {int(it['mode'])}U: return 1U;")
        lines.append("    default: return 0U;")
        lines.append("    }")
    else:
        lines.append("    (void)mode;")
        lines.append("    return 0U;")
    lines.extend(["}", ""])

    lines.extend(
        [
            "static inline uint8_t AI_RenderCustomFace(uint16_t mode)",
            "{",
            "    const uint8_t *img = (const uint8_t *)0;",
        ]
    )
    if entries:
        lines.append("    switch (mode) {")
        for it in entries:
            lines.append(f"    case {int(it['mode'])}U: img = {it['name']}; break;")
        lines.append("    default: return 0U;")
        lines.append("    }")
        lines.extend(
            [
                "    OLED_Clear();",
                "    OLED_ShowImage(0, 0, 128, 64, img);",
                "    OLED_Update();",
                "    return 1U;",
            ]
        )
    else:
        lines.append("    (void)mode;")
        lines.append("    (void)img;")
        lines.append("    return 0U;")
    lines.extend(["}", "", "#endif", ""])

    CUSTOM_FACES_HEADER.parent.mkdir(parents=True, exist_ok=True)
    CUSTOM_FACES_HEADER.write_text("\n".join(lines), encoding="utf-8", newline="\n")
    return CUSTOM_FACES_HEADER


def _parse_builtin_arrays() -> dict[str, list[int]]:
    src = DATA_C.read_text(encoding="utf-8", errors="replace")
    arrays = {}
    for name, body in re.findall(
        r"const\s+uint8_t\s+(Face_\w+)\s*\[\]\s*=\s*\{(.*?)\};", src, re.S
    ):
        arrays[name] = [int(b, 16) for b in re.findall(r"0x([0-9A-Fa-f]{2})", body)]
    return arrays


def _parse_arrays() -> dict[str, list[int]]:
    arrays = _parse_builtin_arrays()
    for it in _load_custom_doc():
        arrays[it["name"]] = [int(b) & 0xFF for b in it["pages"]]
    return arrays


def face_catalog() -> list[dict]:
    """Ordered list of all built-in (0..6) and custom (7+) OLED faces."""
    builtin_arrays = _parse_builtin_arrays()
    catalog: list[dict] = []
    for mode, name in BUILTIN_FACE_ORDER:
        if name in builtin_arrays:
            catalog.append({"mode": mode, "name": name, "builtin": True})
    for it in _load_custom_doc():
        catalog.append(
            {
                "mode": int(it["mode"]),
                "name": it["name"],
                "builtin": False,
            }
        )
    return catalog


def face_mode_map() -> dict[int, str]:
    return {entry["mode"]: entry["name"] for entry in face_catalog()}


@lru_cache(maxsize=None)
def bitmap(name: str) -> list[list[int]]:
    """pixels[row][col], row 0 is the top of the glass. Bit 0 is the top of a page."""
    data = _parse_arrays()[name]
    pixels = [[0] * WIDTH for _ in range(HEIGHT)]
    for page in range(HEIGHT // 8):
        for col in range(WIDTH):
            byte = data[page * WIDTH + col]
            for bit in range(8):
                pixels[page * 8 + bit][col] = (byte >> bit) & 1
    return pixels


def faces() -> list[str]:
    return [entry["name"] for entry in face_catalog()]


def png_data_url(name: str, scale: int = 3) -> str:
    try:
        from PIL import Image
    except ImportError:
        return _ascii_png_fallback(name)

    pixels = bitmap(name)
    img = Image.new("RGB", (WIDTH, HEIGHT), (0, 0, 0))
    blue = (70, 170, 255)
    for y, row in enumerate(pixels):
        for x, lit in enumerate(row):
            if lit:
                img.putpixel((x, y), blue)
    if scale != 1:
        img = img.resize((WIDTH * scale, HEIGHT * scale), Image.NEAREST)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()


def _ascii_png_fallback(name: str) -> str:
    transparent = (
        b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
        b"\x08\x06\x00\x00\x00\x1f\x15\xc4\x89\x00\x00\x00\rIDATx\x9cc\xf8\x0f\x00"
        b"\x01\x01\x01\x00\x18\xdd\x8d\xb4\x1c\x00\x00\x00\x00IEND\xaeB`\x82"
    )
    return "data:image/png;base64," + base64.b64encode(transparent).decode()


def pixels_to_pages(pixels: list[list[int]]) -> list[int]:
    """64x128 pixels -> page bytes. Bit 0 is the top pixel of the page."""
    if len(pixels) != HEIGHT or any(len(row) != WIDTH for row in pixels):
        raise ValueError(f"need {HEIGHT}x{WIDTH} pixels")
    out = []
    for page in range(HEIGHT // 8):
        for col in range(WIDTH):
            byte = 0
            for bit in range(8):
                if pixels[page * 8 + bit][col]:
                    byte |= 1 << bit
            out.append(byte)
    return out


def format_c_array(name: str, pixels: list[list[int]], comment: str = "") -> str:
    data = pixels_to_pages(pixels)
    lines = []
    for i in range(0, len(data), 16):
        chunk = ",".join(f"0x{b:02X}" for b in data[i : i + 16])
        lines.append("\t\t" + chunk + ",")
    note = f"//{comment}" if comment else ""
    return f"const uint8_t {name}[] = {note}\n\t{{\n" + "\n".join(lines) + "\n\t}};"


def create_face(raw_name: str, pixels: list[list[int]]) -> dict:
    """Create a brand-new custom OLED face (Face_Mode >= 7) and sync custom_faces.h."""
    name = normalize_face_name(raw_name)
    if name in _BUILTIN_NAMES or name in _parse_builtin_arrays():
        raise ValueError(f"{name} is a built-in face; choose a new name")
    items = _load_custom_doc()
    if any(it["name"] == name for it in items):
        raise ValueError(f"{name} already exists")
    used_modes = {int(it["mode"]) for it in items}
    mode = 7
    while mode in used_modes:
        mode += 1
    if mode > 250:
        raise ValueError("too many custom faces")
    pages = pixels_to_pages(pixels)
    entry = {"mode": mode, "name": name, "pages": pages}
    items.append(entry)
    _save_custom_doc(items)
    bitmap.cache_clear()
    return {
        "mode": mode,
        "name": name,
        "builtin": False,
        "bytes": len(pages),
        "c": format_c_array(name, pixels),
        "header": str(CUSTOM_FACES_HEADER),
    }


def delete_face(name: str) -> dict:
    """Delete a user-created custom OLED face (built-in faces 0..6 are protected)."""
    if name in _BUILTIN_NAMES:
        raise ValueError(f"cannot delete built-in face {name}")
    items = _load_custom_doc()
    remaining = [it for it in items if it["name"] != name]
    if len(remaining) == len(items):
        raise ValueError(f"custom face {name} not found")
    _save_custom_doc(remaining)
    bitmap.cache_clear()
    return {"deleted": name, "remaining_custom": len(remaining)}


def replace_bitmap(name: str, pixels: list[list[int]]) -> None:
    """Overwrite an existing built-in (OLED_Data.c) or custom (custom_faces.json) face."""
    if not _NAME.fullmatch(name):
        raise ValueError("name must look like Face_sleep")

    items = _load_custom_doc()
    for it in items:
        if it["name"] == name:
            it["pages"] = pixels_to_pages(pixels)
            _save_custom_doc(items)
            bitmap.cache_clear()
            return

    raw = DATA_C.read_bytes()
    src = raw.decode("utf-8")
    nl = "\r\n" if "\r\n" in src else "\n"
    pages = pixels_to_pages(pixels)
    rows = [
        "\t\t" + ",".join(f"0x{b:02X}" for b in pages[i : i + 16]) + ","
        for i in range(0, len(pages), 16)
    ]
    body = nl.join(rows)
    pattern = re.compile(
        r"(const\s+uint8_t\s+"
        + name
        + r"\s*\[\]\s*=\s*\{[^\r\n]*\r?\n).*?(\r?\n\s*\};)",
        re.S,
    )
    new, count = pattern.subn(r"\1" + body + r"\2", src, count=1)
    if count != 1:
        raise ValueError(f"{name} not found in OLED_Data.c")
    bak = DATA_C.with_name(DATA_C.name + ".bak")
    if not bak.exists():
        bak.write_bytes(raw)
    DATA_C.write_bytes(new.encode("utf-8"))
    bitmap.cache_clear()


def ascii_art(name: str) -> str:
    """Quick terminal view when there is no browser."""
    pixels = bitmap(name)
    rows = []
    for y in range(0, HEIGHT, 2):
        line = "".join("#" if pixels[y][x] or pixels[y + 1][x] else " " for x in range(WIDTH))
        rows.append(line.rstrip())
    return "\n".join(rows)
