"""Generate and install 128x64 monochrome SH1106 OLED faces for Kaname Raana (MyGO!!!!!) as a cat.

Visual language designed for 1-bit blue-on-black 128x64 OLED:
  - Cat ears (alert / perked / drooped / tilted) + Raana's silver-white blunt bangs & side jellyfish locks
  - Signature heterochromia eyes: viewer-left eye = golden amber (bright filled iris + dark cat slit),
    viewer-right eye = steel blue (deep shaded iris + bright catchlights)
  - Cat mouth (ω / :3 / fangs / chewing cheeks) + whiskers + scene props matching voice/sources/ clips

Usage:
  python sim/rana_faces.py            # write faces 0..6 -> OLED_Data.c and 7..14 -> custom_faces.json/.h
  python sim/rana_faces.py --preview  # also save a 3x contact sheet PNG next to this script
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "sim"))

import oled_render  # noqa: E402

W, H = oled_render.WIDTH, oled_render.HEIGHT

BUILTIN_NAMES = [name for _, name in oled_render.BUILTIN_FACE_ORDER]
CUSTOM_FACE_ORDER: list[tuple[int, str]] = [
    (7, "Face_rana_boring"),
    (8, "Face_rana_byebye"),
    (9, "Face_rana_haruhikage"),
    (10, "Face_rana_tail"),
    (11, "Face_rana_hungry"),
    (12, "Face_rana_guitar"),
    (13, "Face_rana_miao"),
    (14, "Face_rana_name"),
]


def _new_canvas() -> tuple[Image.Image, ImageDraw.ImageDraw]:
    img = Image.new("1", (W, H), 0)
    return img, ImageDraw.Draw(img)


def _draw_hair_and_ears(d: ImageDraw.ImageDraw, ear_mode: str = "up") -> None:
    """Cat ears + Raana's silver-white blunt bangs and side framing locks."""
    # Blunt bangs (齐刘海) between ears
    d.rectangle([(27, 0), (100, 5)], fill=1)
    locks = [
        (27, 36, 10, 31),
        (37, 48, 12, 42),
        (49, 63, 11, 56),
        (65, 78, 12, 71),
        (79, 90, 11, 84),
        (91, 100, 10, 96),
    ]
    for x0, x1, tip_y, tip_x in locks:
        d.polygon(
            [(x0, 5), (x1, 5), (tip_x + 2, tip_y - 2), (tip_x, tip_y), (tip_x - 2, tip_y - 2)],
            fill=1,
        )
    for sx in (36, 48, 64, 78, 90):
        d.line([(sx, 2), (sx, 12)], fill=0, width=1)
    for sx in (42, 71):
        d.line([(sx, 0), (sx, 3)], fill=0, width=1)

    # Side jellyfish locks
    d.polygon([(0, 15), (7, 16), (4, 30), (0, 39)], fill=1)
    d.line([(3, 18), (1, 31)], fill=0, width=1)
    d.polygon([(127, 15), (120, 16), (123, 30), (127, 39)], fill=1)
    d.line([(124, 18), (126, 31)], fill=0, width=1)

    # Cat ears with clean 1px dark separation from bangs
    if ear_mode == "perk":
        l_out, l_in = [(2, 14), (10, 0), (24, 8)], [(7, 12), (11, 4), (18, 8)]
        r_out, r_in = [(125, 14), (117, 0), (103, 8)], [(120, 12), (116, 4), (109, 8)]
    elif ear_mode == "droop":
        l_out, l_in = [(1, 15), (5, 4), (24, 10)], [(6, 13), (8, 7), (18, 10)]
        r_out, r_in = [(126, 15), (122, 4), (103, 10)], [(121, 13), (119, 7), (109, 10)]
    elif ear_mode == "tilt":
        l_out, l_in = [(3, 13), (13, 0), (25, 9)], [(8, 11), (13, 4), (19, 9)]
        r_out, r_in = [(125, 16), (120, 4), (103, 10)], [(120, 14), (118, 7), (109, 10)]
    else:
        l_out, l_in = [(3, 14), (12, 0), (25, 9)], [(8, 12), (13, 4), (19, 9)]
        r_out, r_in = [(124, 14), (115, 0), (102, 9)], [(119, 12), (114, 4), (108, 9)]

    d.line([(25, 0), (26, 12)], fill=0, width=2)
    d.line([(101, 0), (102, 12)], fill=0, width=2)
    d.polygon(l_out, fill=1)
    d.polygon(l_in, fill=0)
    d.polygon(r_out, fill=1)
    d.polygon(r_in, fill=0)


def _draw_whiskers(
    d: ImageDraw.ImageDraw, y_mid: int = 48, spread: int = 5, *, left: bool = True, right: bool = True
) -> None:
    if left:
        d.line([(5, y_mid - spread), (17, y_mid - 2)], fill=1, width=1)
        d.line([(4, y_mid + 2), (17, y_mid + 2)], fill=1, width=1)
    if right:
        d.line([(122, y_mid - spread), (110, y_mid - 2)], fill=1, width=1)
        d.line([(123, y_mid + 2), (110, y_mid + 2)], fill=1, width=1)


def _draw_blush(
    d: ImageDraw.ImageDraw, y: int = 46, *, left: bool = True, right: bool = True
) -> None:
    if left:
        for bx in (15, 19, 23):
            d.line([(bx, y + 4), (bx + 2, y)], fill=1, width=1)
    if right:
        for bx in (102, 106, 110):
            d.line([(bx, y + 4), (bx + 2, y)], fill=1, width=1)


def _draw_cat_mouth(d: ImageDraw.ImageDraw, cx: int = 64, y: int = 50, style: str = "w") -> None:
    if style == "w":
        d.polygon([(cx - 1, y - 4), (cx + 1, y - 4), (cx, y - 3)], fill=1)
        d.arc([(cx - 9, y - 2), (cx + 1, y + 7)], 15, 170, fill=1, width=2)
        d.arc([(cx - 1, y - 2), (cx + 9, y + 7)], 10, 165, fill=1, width=2)
    elif style == "small_w":
        d.arc([(cx - 7, y - 1), (cx + 1, y + 6)], 15, 170, fill=1, width=2)
        d.arc([(cx - 1, y - 1), (cx + 7, y + 6)], 10, 165, fill=1, width=2)
    elif style == "tiny_o":
        d.polygon([(cx - 1, y - 4), (cx + 1, y - 4), (cx, y - 3)], fill=1)
        d.ellipse([(cx - 4, y), (cx + 4, y + 7)], outline=1, fill=0, width=2)
    elif style == "open_cat":
        d.polygon([(cx - 1, y - 4), (cx + 1, y - 4), (cx, y - 3)], fill=1)
        d.arc([(cx - 9, y - 2), (cx + 1, y + 5)], 15, 170, fill=1, width=2)
        d.arc([(cx - 1, y - 2), (cx + 9, y + 5)], 10, 165, fill=1, width=2)
        d.arc([(cx - 6, y + 1), (cx + 6, y + 11)], 0, 180, fill=1, width=2)
    elif style == "miao":
        d.polygon([(cx - 1, y - 5), (cx + 1, y - 5), (cx, y - 4)], fill=1)
        d.arc([(cx - 9, y - 3), (cx + 1, y + 4)], 15, 170, fill=1, width=2)
        d.arc([(cx - 1, y - 3), (cx + 9, y + 4)], 10, 165, fill=1, width=2)
        d.polygon([(cx - 6, y + 3), (cx + 6, y + 3), (cx, y + 11)], outline=1, fill=0)
        d.line([(cx - 5, y + 4), (cx, y + 10)], fill=1, width=1)
        d.line([(cx + 5, y + 4), (cx, y + 10)], fill=1, width=1)
        d.polygon([(cx + 2, y + 3), (cx + 4, y + 3), (cx + 3, y + 6)], fill=1)
    elif style == "fang":
        d.arc([(cx - 11, y - 2), (cx + 11, y + 10)], 5, 175, fill=1, width=2)
        d.line([(cx - 10, y + 3), (cx + 10, y + 3)], fill=1, width=2)
        d.polygon([(cx - 6, y + 4), (cx - 3, y + 4), (cx - 5, y + 8)], fill=1)
        d.polygon([(cx + 3, y + 4), (cx + 6, y + 4), (cx + 5, y + 8)], fill=1)
    elif style == "chew":
        d.arc([(cx - 8, y - 1), (cx + 8, y + 8)], 15, 165, fill=1, width=2)
        d.line([(cx - 13, y + 1), (cx - 13, y + 6)], fill=1, width=2)
        d.line([(cx + 13, y + 1), (cx + 13, y + 6)], fill=1, width=2)
    elif style == "deadpan":
        d.rounded_rectangle([(cx - 4, y + 1), (cx + 4, y + 5)], radius=2, outline=1, fill=0, width=2)
    elif style == "hungry":
        d.polygon([(cx - 1, y - 4), (cx + 1, y - 4), (cx, y - 3)], fill=1)
        d.arc([(cx - 8, y - 2), (cx + 8, y + 7)], 190, 350, fill=1, width=2)
        d.arc([(cx - 6, y + 1), (cx + 6, y + 9)], 0, 180, fill=1, width=2)
        dx, dy = cx + 8, y + 4
        d.polygon([(dx, dy), (dx + 3, dy + 6), (dx, dy + 9), (dx - 3, dy + 6)], fill=1)
        d.point((dx - 1, dy + 5), fill=0)


def _draw_4star(d: ImageDraw.ImageDraw, cx: int, cy: int, rx: int, ry: int, fill: int) -> None:
    d.polygon(
        [
            (cx, cy - ry), (cx + 2, cy - 2),
            (cx + rx, cy), (cx + 2, cy + 2),
            (cx, cy + ry), (cx - 2, cy + 2),
            (cx - rx, cy), (cx - 2, cy - 2),
        ],
        fill=fill,
    )


def _draw_heterochromia_eyes(
    img: Image.Image,
    d: ImageDraw.ImageDraw,
    *,
    cy: int = 31,
    lx: int = 39,
    rx: int = 89,
    r_w: int = 11,
    r_h: int = 12,
    gaze_x: int = 0,
    gaze_y: int = 0,
    slit_w: int = 2,
    half_lid: int = 0,
    star: bool = False,
    sharp: bool = False,
    sad_brow: bool = False,
    wink_left: bool = False,
    watery: bool = False,
) -> None:
    """Viewer-left = Golden Amber (bright filled iris + dark cat slit);
    Viewer-right = Steel Blue (deep shaded iris + bright catchlights)."""
    px = img.load()
    irx, iry = r_w - 1, r_h - 1

    # Left eye (Golden Amber)
    if wink_left:
        d.arc([(lx - r_w - 1, cy - 7), (lx + r_w + 1, cy + 9)], 195, 345, fill=1, width=3)
        d.line([(lx - r_w - 3, cy + 2), (lx - r_w, cy - 1)], fill=1, width=2)
    else:
        if not sharp and not sad_brow:
            d.arc([(lx - r_w - 3, cy - r_h - 3), (lx + r_w + 3, cy + r_h)], 195, 345, fill=1, width=3)
            d.line([(lx - r_w - 4, cy - 5), (lx - r_w - 1, cy - 3)], fill=1, width=2)
        ix, iy = lx + gaze_x, cy + gaze_y
        d.ellipse([(ix - irx, iy - iry), (ix + irx, iy + iry)], fill=1)
        if star:
            _draw_4star(d, ix, iy, 6, 7, fill=0)
            d.ellipse([(ix - 2, iy - 2), (ix + 2, iy + 2)], fill=1)
            d.ellipse([(ix - 6, iy - 6), (ix - 3, iy - 3)], fill=1)
        else:
            d.ellipse([(ix - slit_w, iy - iry + 3), (ix + slit_w, iy + iry - 3)], fill=0)
            d.ellipse([(ix - 5, iy - 6), (ix - 1, iy - 2)], fill=1)
            if watery:
                d.rectangle([(ix + 2, iy + 4), (ix + 4, iy + 6)], fill=0)
                d.point((ix + 3, iy + 5), fill=1)

    # Right eye (Steel Blue)
    if not sharp and not sad_brow:
        d.arc([(rx - r_w - 3, cy - r_h - 3), (rx + r_w + 3, cy + r_h)], 195, 345, fill=1, width=3)
        d.line([(rx + r_w + 4, cy - 5), (rx + r_w + 1, cy - 3)], fill=1, width=2)
    jx, jy = rx + gaze_x, cy + gaze_y
    d.ellipse([(jx - irx, jy - iry), (jx + irx, jy + iry)], outline=1, fill=0, width=2)
    for yy in range(jy + 1, jy + iry - 1):
        for xx in range(jx - irx + 2, jx + irx - 1):
            dx = (xx - jx) / (irx - 1)
            dy = (yy - jy) / (iry - 1)
            if dx * dx + dy * dy <= 0.85 and (xx + yy) % 2 == 0:
                px[xx, yy] = 1
    if star:
        _draw_4star(d, jx, jy, 6, 7, fill=1)
        d.point((jx, jy), fill=0)
    else:
        d.ellipse([(jx - slit_w, jy - iry + 4), (jx + slit_w, jy + iry - 4)], fill=0)
        d.ellipse([(jx - 5, jy - 6), (jx - 1, jy - 2)], fill=1)
        d.rectangle([(jx + 3, jy + 3), (jx + 4, jy + 4)], fill=1)
        if watery:
            d.ellipse([(jx + 2, jy + 3), (jx + 5, jy + 6)], fill=1)

    if half_lid > 0:
        lid_y = cy - r_h + half_lid
        if not wink_left:
            d.rectangle([(lx - r_w - 5, cy - r_h - 4), (lx + r_w + 5, lid_y)], fill=0)
            d.line([(lx - r_w - 4, lid_y), (lx + r_w + 3, lid_y)], fill=1, width=2)
        d.rectangle([(rx - r_w - 5, cy - r_h - 4), (rx + r_w + 5, lid_y)], fill=0)
        d.line([(rx - r_w - 3, lid_y), (rx + r_w + 4, lid_y)], fill=1, width=2)

    if sharp:
        d.polygon(
            [(lx - r_w - 4, cy - r_h - 4), (lx + r_w + 4, cy - r_h - 4),
             (lx + r_w + 4, cy - r_h + 7), (lx - r_w - 4, cy - r_h + 1)],
            fill=0,
        )
        d.line([(lx - r_w - 4, cy - r_h + 1), (lx + r_w + 3, cy - r_h + 7)], fill=1, width=3)
        d.polygon(
            [(rx - r_w - 4, cy - r_h - 4), (rx + r_w + 4, cy - r_h - 4),
             (rx + r_w + 4, cy - r_h + 1), (rx - r_w - 4, cy - r_h + 7)],
            fill=0,
        )
        d.line([(rx - r_w - 3, cy - r_h + 7), (rx + r_w + 4, cy - r_h + 1)], fill=1, width=3)

    if sad_brow:
        d.line([(lx - 12, cy - r_h - 2), (lx + 6, cy - r_h - 7)], fill=1, width=2)
        d.line([(rx - 6, cy - r_h - 7), (rx + 12, cy - r_h - 2)], fill=1, width=2)


def _draw_note(d: ImageDraw.ImageDraw, x: int, y: int, *, double: bool = False) -> None:
    d.ellipse([(x, y + 6), (x + 4, y + 9)], fill=1)
    d.line([(x + 4, y), (x + 4, y + 8)], fill=1, width=2)
    if double:
        d.ellipse([(x + 7, y + 5), (x + 11, y + 8)], fill=1)
        d.line([(x + 11, y - 1), (x + 11, y + 7)], fill=1, width=2)
        d.line([(x + 4, y), (x + 11, y - 1)], fill=1, width=2)
    else:
        d.line([(x + 4, y), (x + 8, y + 2)], fill=1, width=2)


def _draw_sparkle(d: ImageDraw.ImageDraw, x: int, y: int, r: int = 4) -> None:
    d.line([(x - r, y), (x + r, y)], fill=1, width=1)
    d.line([(x, y - r), (x, y + r)], fill=1, width=1)
    d.point((x - 1, y - 1), fill=1)
    d.point((x + 1, y + 1), fill=1)


def _draw_cat_paw(d: ImageDraw.ImageDraw, x: int, y: int) -> None:
    d.rounded_rectangle([(x, y), (x + 13, y + 14)], radius=5, outline=1, fill=1)
    d.rectangle([(x + 3, y + 3), (x + 4, y + 4)], fill=0)
    d.rectangle([(x + 6, y + 2), (x + 7, y + 3)], fill=0)
    d.rectangle([(x + 9, y + 3), (x + 10, y + 4)], fill=0)
    d.ellipse([(x + 4, y + 6), (x + 9, y + 10)], fill=0)


def _draw_heart(d: ImageDraw.ImageDraw, x: int, y: int) -> None:
    d.polygon(
        [(x - 4, y - 2), (x - 2, y - 4), (x, y - 2), (x + 2, y - 4), (x + 4, y - 2), (x, y + 3)],
        fill=1,
    )


def _draw_parfait(d: ImageDraw.ImageDraw, x: int, y: int) -> None:
    d.polygon([(x + 5, y), (x + 1, y + 7), (x + 9, y + 7)], fill=1)
    d.line([(x, y + 8), (x + 10, y + 8)], fill=1, width=2)
    d.polygon([(x + 2, y + 9), (x + 8, y + 9), (x + 6, y + 16), (x + 4, y + 16)], outline=1, fill=0)
    d.line([(x + 2, y + 17), (x + 8, y + 17)], fill=1, width=1)


def _draw_guitar_pick(d: ImageDraw.ImageDraw, x: int, y: int) -> None:
    d.polygon([(x, y + 2), (x + 8, y + 2), (x + 4, y + 10)], outline=1, fill=1)
    d.line([(x + 2, y + 4), (x + 6, y + 4)], fill=0, width=1)
    d.point((x + 4, y + 6), fill=0)


def build_all_faces() -> dict[str, Image.Image]:
    """Return {Face_name: 1-bit PIL Image (128x64)} for built-in 0..6 and custom 7..14."""
    faces: dict[str, Image.Image] = {}

    # 0: Face_sleep (睡觉 - sleep_short.mp3)
    img, d = _new_canvas()
    _draw_hair_and_ears(d, "droop")
    d.arc([(26, 24), (52, 40)], 15, 165, fill=1, width=3)
    d.line([(25, 33), (28, 36)], fill=1, width=2)
    d.arc([(76, 24), (102, 40)], 15, 165, fill=1, width=3)
    d.line([(103, 33), (100, 36)], fill=1, width=2)
    _draw_cat_mouth(d, 64, 50, "small_w")
    _draw_whiskers(d, 49)
    d.line([(105, 18), (113, 18)], fill=1, width=2)
    d.line([(113, 18), (105, 26)], fill=1, width=2)
    d.line([(105, 26), (113, 26)], fill=1, width=2)
    d.line([(115, 29), (120, 29)], fill=1, width=1)
    d.line([(120, 29), (115, 34)], fill=1, width=1)
    d.line([(115, 34), (120, 34)], fill=1, width=1)
    faces["Face_sleep"] = img

    # 1: Face_stare (蹲下 - 歪眼凝视的无口流浪猫)
    img, d = _new_canvas()
    _draw_hair_and_ears(d, "up")
    _draw_heterochromia_eyes(img, d, cy=32, lx=39, rx=89, r_w=10, r_h=11, gaze_x=-2, slit_w=3)
    _draw_cat_mouth(d, 64, 52, "deadpan")
    _draw_whiskers(d, 49, spread=3)
    for dx in (12, 16, 20):
        d.rectangle([(dx, 24), (dx + 1, 25)], fill=1)
    faces["Face_stare"] = img

    # 2: Face_happy (你喜欢什么 - matcha_like.mp3: 星星眼 + 抹茶芭菲)
    img, d = _new_canvas()
    _draw_hair_and_ears(d, "perk")
    _draw_heterochromia_eyes(img, d, cy=30, lx=38, rx=86, r_w=11, r_h=12, star=True)
    _draw_cat_mouth(d, 62, 49, "open_cat")
    _draw_blush(d, 46, left=True, right=False)
    _draw_parfait(d, 111, 38)
    _draw_sparkle(d, 115, 24, 3)
    faces["Face_happy"] = img

    # 3: Face_mania (加速彩蛋 - 炸毛锐利竖瞳小虎牙)
    img, d = _new_canvas()
    _draw_hair_and_ears(d, "perk")
    _draw_heterochromia_eyes(img, d, cy=31, lx=39, rx=89, r_w=11, r_h=11, slit_w=1, sharp=True)
    _draw_cat_mouth(d, 64, 49, "fang")
    _draw_whiskers(d, 48, spread=7)
    _draw_sparkle(d, 13, 25, 3)
    _draw_sparkle(d, 115, 25, 3)
    faces["Face_mania"] = img

    # 4: Face_very_happy (触摸 PA7 - matcha_candy.mp3: 吃抹茶糖鼓腮帮幸福弯眼)
    img, d = _new_canvas()
    _draw_hair_and_ears(d, "up")
    d.arc([(25, 23), (53, 43)], 195, 345, fill=1, width=3)
    d.line([(23, 33), (27, 30)], fill=1, width=2)
    d.arc([(75, 23), (103, 43)], 195, 345, fill=1, width=3)
    d.line([(105, 33), (101, 30)], fill=1, width=2)
    _draw_cat_mouth(d, 64, 48, "chew")
    _draw_blush(d, 43)
    _draw_sparkle(d, 15, 24, 4)
    _draw_sparkle(d, 113, 24, 4)
    faces["Face_very_happy"] = img

    # 5: Face_eyes (唤醒 Rana Chan / live_yaru.mp3 / 站立 - 招牌标准异色瞳乐奈猫)
    img, d = _new_canvas()
    _draw_hair_and_ears(d, "up")
    _draw_heterochromia_eyes(img, d, cy=30, lx=39, rx=89, r_w=12, r_h=12, slit_w=2)
    _draw_cat_mouth(d, 64, 50, "w")
    _draw_whiskers(d, 48)
    faces["Face_eyes"] = img

    # 6: Face_hello (你好乐奈 - funny_woman.mp3: 好奇盯人 + 举猫爪)
    img, d = _new_canvas()
    _draw_hair_and_ears(d, "tilt")
    _draw_heterochromia_eyes(img, d, cy=30, lx=37, rx=85, r_w=11, r_h=12, gaze_x=2, slit_w=2)
    _draw_cat_mouth(d, 61, 50, "w")
    _draw_whiskers(d, 49, left=True, right=False)
    _draw_cat_paw(d, 108, 43)
    _draw_sparkle(d, 114, 24, 3)
    faces["Face_hello"] = img

    # 7: Face_rana_boring (趴下 - boring_woman.mp3: 半眯死鱼眼无趣女人)
    img, d = _new_canvas()
    _draw_hair_and_ears(d, "droop")
    _draw_heterochromia_eyes(img, d, cy=31, lx=39, rx=89, r_w=11, r_h=11, slit_w=2, half_lid=9)
    _draw_cat_mouth(d, 64, 50, "deadpan")
    _draw_whiskers(d, 50, spread=2)
    for gx in (109, 113, 117):
        d.line([(gx, 21), (gx, 30)], fill=1, width=1)
    faces["Face_rana_boring"] = img

    # 8: Face_rana_byebye (演出结束 - byebye.mp3: 潇洒眨眼 + 挥猫爪)
    img, d = _new_canvas()
    _draw_hair_and_ears(d, "up")
    _draw_heterochromia_eyes(img, d, cy=30, lx=37, rx=85, r_w=11, r_h=11, gaze_x=2, slit_w=2, wink_left=True)
    _draw_cat_mouth(d, 61, 50, "small_w")
    _draw_whiskers(d, 49, left=True, right=False)
    _draw_cat_paw(d, 107, 42)
    d.arc([(100, 41), (107, 52)], 120, 240, fill=1, width=1)
    d.arc([(119, 41), (126, 52)], 300, 60, fill=1, width=1)
    faces["Face_rana_byebye"] = img

    # 9: Face_rana_haruhikage (摇摆 - haruhikage.mp3: 春日影陶醉闭眼 + ♪♫)
    img, d = _new_canvas()
    _draw_hair_and_ears(d, "up")
    d.arc([(27, 25), (52, 39)], 15, 165, fill=1, width=3)
    d.arc([(76, 25), (101, 39)], 15, 165, fill=1, width=3)
    _draw_cat_mouth(d, 64, 49, "w")
    _draw_blush(d, 44)
    _draw_note(d, 11, 27, double=False)
    _draw_note(d, 108, 25, double=True)
    faces["Face_rana_haruhikage"] = img

    # 10: Face_rana_tail (灯来了 / 有抹茶 - 摇尾巴星星眼 + 双爱心)
    img, d = _new_canvas()
    _draw_hair_and_ears(d, "perk")
    _draw_heterochromia_eyes(img, d, cy=30, lx=39, rx=89, r_w=11, r_h=12, star=True)
    _draw_cat_mouth(d, 64, 49, "open_cat")
    _draw_blush(d, 46)
    _draw_heart(d, 14, 29)
    _draw_heart(d, 114, 29)
    faces["Face_rana_tail"] = img

    # 11: Face_rana_hungry (拉娜 / Rana - hungry.mp3: 肚子饿了垂耳水汪汪眼 + 流口水)
    img, d = _new_canvas()
    _draw_hair_and_ears(d, "droop")
    _draw_heterochromia_eyes(img, d, cy=34, lx=39, rx=89, r_w=11, r_h=10, slit_w=3, sad_brow=True, watery=True)
    _draw_cat_mouth(d, 64, 49, "hungry")
    _draw_whiskers(d, 51, spread=2)
    faces["Face_rana_hungry"] = img

    # 12: Face_rana_guitar (弹吉他 - guitar_solo.mp3: 燃系斜眉 + 音符 + 拨片)
    img, d = _new_canvas()
    _draw_hair_and_ears(d, "perk")
    _draw_heterochromia_eyes(img, d, cy=31, lx=39, rx=89, r_w=11, r_h=11, slit_w=2, sharp=True)
    _draw_cat_mouth(d, 64, 50, "w")
    _draw_note(d, 9, 34, double=True)
    _draw_note(d, 109, 24, double=False)
    _draw_guitar_pick(d, 110, 46)
    faces["Face_rana_guitar"] = img

    # 13: Face_rana_miao (喵喵 - miao.mp3: 纯正猫猫叫 + 音波)
    img, d = _new_canvas()
    _draw_hair_and_ears(d, "perk")
    _draw_heterochromia_eyes(img, d, cy=29, lx=39, rx=89, r_w=11, r_h=11, slit_w=2)
    _draw_cat_mouth(d, 64, 49, "miao")
    _draw_whiskers(d, 46, spread=6)
    d.arc([(42, 48), (50, 58)], 120, 240, fill=1, width=2)
    d.arc([(78, 48), (86, 58)], 300, 60, fill=1, width=2)
    faces["Face_rana_miao"] = img

    # 14: Face_rana_name (你的名字是什么 - name_call.mp3: 指自己说「らーな」)
    img, d = _new_canvas()
    _draw_hair_and_ears(d, "tilt")
    _draw_heterochromia_eyes(img, d, cy=30, lx=42, rx=90, r_w=11, r_h=12, slit_w=2)
    _draw_cat_mouth(d, 66, 50, "tiny_o")
    _draw_whiskers(d, 49, left=False, right=True)
    _draw_cat_paw(d, 8, 43)
    d.line([(23, 50), (31, 50)], fill=1, width=2)
    d.polygon([(31, 47), (35, 50), (31, 53)], fill=1)
    _draw_sparkle(d, 14, 27, 3)
    faces["Face_rana_name"] = img

    return faces


def _img_to_pixels(img: Image.Image) -> list[list[int]]:
    px = img.load()
    return [[1 if px[x, y] else 0 for x in range(W)] for y in range(H)]


def install_all(*, preview_path: Path | None = None) -> dict:
    faces = build_all_faces()

    # 1. Replace built-in faces 0..6 in OLED_Data.c (OLED_Data.c.bak preserves stock faces)
    for name in BUILTIN_NAMES:
        oled_render.replace_bitmap(name, _img_to_pixels(faces[name]))

    # 2. Write custom faces 7..14 into firmware/custom_faces.json and sync custom_faces.h
    custom_entries = [
        {
            "mode": mode,
            "name": name,
            "pages": oled_render.pixels_to_pages(_img_to_pixels(faces[name])),
        }
        for mode, name in CUSTOM_FACE_ORDER
    ]
    oled_render._save_custom_doc(custom_entries)
    oled_render.bitmap.cache_clear()

    if preview_path is not None:
        save_contact_sheet(faces, preview_path)

    return {
        "builtin_updated": len(BUILTIN_NAMES),
        "custom_written": len(custom_entries),
        "header": str(oled_render.CUSTOM_FACES_HEADER),
    }


def save_contact_sheet(faces: dict[str, Image.Image], out_path: Path) -> None:
    cols = 3
    rows = (len(faces) + cols - 1) // cols
    cell_w, cell_h = W * 3, H * 3
    pad_x, pad_y, label_h = 12, 12, 20
    sheet = Image.new(
        "RGB",
        (cols * (cell_w + pad_x) + pad_x, rows * (cell_h + label_h + pad_y) + pad_y),
        (24, 24, 28),
    )
    sd = ImageDraw.Draw(sheet)
    ordered = [(m, n) for m, n in oled_render.BUILTIN_FACE_ORDER] + list(CUSTOM_FACE_ORDER)
    for idx, (mode, name) in enumerate(ordered):
        mono = faces[name]
        rgb = Image.new("RGB", (W, H), (0, 0, 0))
        mp, rp = mono.load(), rgb.load()
        for y in range(H):
            for x in range(W):
                if mp[x, y]:
                    rp[x, y] = (70, 175, 255)
        big = rgb.resize((cell_w, cell_h), Image.NEAREST)
        c, r = idx % cols, idx // cols
        ox = pad_x + c * (cell_w + pad_x)
        oy = pad_y + r * (cell_h + label_h + pad_y)
        sd.text((ox + 2, oy + 2), f"#{mode} {name}", fill=(220, 235, 255))
        sheet.paste(big, (ox, oy + label_h))
    out_path.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(out_path)


def main() -> int:
    parser = argparse.ArgumentParser(description="Install Raana cat OLED faces into OLED_Data.c & custom_faces")
    parser.add_argument("--preview", default="", help="Optional path to save a 3x OLED contact sheet PNG")
    args = parser.parse_args()
    preview = Path(args.preview) if args.preview else None
    res = install_all(preview_path=preview)
    print(res)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
