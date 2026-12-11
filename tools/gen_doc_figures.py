"""Generate visual figures for README.md and docs/.

Produces:
  - docs/images/rana_oled_faces.png        (8 custom 128x64 SH1106 OLED faces)
  - docs/images/system_wiring_overview.png (pin-to-pin visual board wiring diagram)

Run:
    python tools/gen_doc_figures.py
"""
from __future__ import annotations

import json
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[1]
OUT_DIR = ROOT / "docs" / "images"


def _pick_font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    candidates = [
        r"C:\Windows\Fonts\msyhbd.ttc" if bold else r"C:\Windows\Fonts\msyh.ttc",
        r"C:\Windows\Fonts\simhei.ttf",
        r"C:\Windows\Fonts\seguisb.ttf" if bold else r"C:\Windows\Fonts\segoeui.ttf",
        "/usr/share/fonts/truetype/noto/NotoSansCJK-Regular.ttc",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    ]
    for p in candidates:
        if Path(p).is_file():
            try:
                return ImageFont.truetype(p, size)
            except OSError:
                continue
    return ImageFont.load_default()


def _render_oled_bitmap(pages: list[int], scale: int = 2) -> Image.Image:
    w, h = 128, 64
    bg = (7, 13, 22)
    fg = (92, 225, 255)
    grid = (13, 22, 36)
    img = Image.new("RGB", (w * scale, h * scale), bg)
    px = img.load()
    for page in range(8):
        for col in range(128):
            byte = pages[page * 128 + col] if (page * 128 + col) < len(pages) else 0
            for bit in range(8):
                y = page * 8 + bit
                on = (byte >> bit) & 1
                color = fg if on else bg
                for dy in range(scale):
                    for dx in range(scale):
                        c = color if on else (grid if (dx == 0 or dy == 0) and scale >= 3 else bg)
                        px[col * scale + dx, y * scale + dy] = c
    return img


def build_oled_faces_grid() -> Path:
    data = json.loads((ROOT / "firmware" / "custom_faces.json").read_text(encoding="utf-8"))
    faces = data.get("faces", [])
    labels = {
        "Face_rana_boring": ("无聊的女人", "口令「趴下」· 0x32"),
        "Face_rana_byebye": ("演出结束 / 拜拜", "口令「演出结束」· 0x34"),
        "Face_rana_haruhikage": ("春日影摇摆", "口令「摇摆」· 0x37"),
        "Face_rana_tail": ("灯来了 / 有抹茶", "口令「有抹茶」· 0x40"),
        "Face_rana_hungry": ("肚子饿了", "口令「拉娜 / Rana」· 0x46"),
        "Face_rana_guitar": ("弹吉他 Solo", "口令「弹吉他」· 0x45"),
        "Face_rana_miao": ("喵喵", "口令「喵喵」· 0x47"),
        "Face_rana_name": ("我的名字是乐奈", "口令「你的名字是什么」· 0x48"),
    }

    scale = 2
    screen_w, screen_h = 128 * scale, 64 * scale
    cols = 4
    rows = max(1, (len(faces) + cols - 1) // cols)

    pad_x, pad_y = 28, 24
    gap_x, gap_y = 20, 20
    header_h = 74
    card_pad = 14
    card_w = screen_w + card_pad * 2
    card_h = screen_h + card_pad * 2 + 52

    W = pad_x * 2 + cols * card_w + (cols - 1) * gap_x
    H = header_h + pad_y + rows * card_h + (rows - 1) * gap_y + pad_y

    canvas = Image.new("RGB", (W, H), (14, 18, 26))
    draw = ImageDraw.Draw(canvas)

    f_title = _pick_font(24, bold=True)
    f_sub = _pick_font(14)
    f_name = _pick_font(15, bold=True)
    f_meta = _pick_font(12)
    f_tag = _pick_font(11)

    draw.rectangle([pad_x, 20, pad_x + 6, 58], fill=(122, 199, 108))
    draw.text((pad_x + 18, 16), "RanaPet · 要乐奈定制 OLED 表情一览 (1.3\" SH1106 128×64)", font=f_title, fill=(240, 245, 250))
    draw.text(
        (pad_x + 18, 46),
        "直接从 firmware/custom_faces.json 真实点阵渲染 · 共 8 套乐奈专属表情（另保留原版 7 套基础表情）",
        font=f_sub,
        fill=(152, 168, 188),
    )

    for idx, face in enumerate(faces):
        r, c = divmod(idx, cols)
        x0 = pad_x + c * (card_w + gap_x)
        y0 = header_h + r * (card_h + gap_y)

        draw.rounded_rectangle(
            [x0, y0, x0 + card_w, y0 + card_h],
            radius=12,
            fill=(23, 30, 43),
            outline=(45, 62, 86),
            width=1,
        )
        bx0, by0 = x0 + card_pad - 3, y0 + card_pad - 3
        bx1, by1 = x0 + card_pad + screen_w + 3, y0 + card_pad + screen_h + 3
        draw.rounded_rectangle([bx0, by0, bx1, by1], radius=5, fill=(4, 8, 14), outline=(56, 130, 178), width=2)

        bmp = _render_oled_bitmap(face["pages"], scale=scale)
        canvas.paste(bmp, (x0 + card_pad, y0 + card_pad))

        name = face["name"]
        mode = face["mode"]
        zh, meta = labels.get(name, (name, f"Face_Mode {mode}"))
        ty = y0 + card_pad + screen_h + 10
        draw.text((x0 + card_pad, ty), zh, font=f_name, fill=(232, 240, 248))
        badge = f"mode {mode}"
        bw = draw.textlength(badge, font=f_tag) + 12
        draw.rounded_rectangle(
            [x0 + card_w - card_pad - bw, ty + 1, x0 + card_w - card_pad, ty + 19],
            radius=8,
            fill=(31, 56, 42),
            outline=(102, 178, 108),
            width=1,
        )
        draw.text((x0 + card_w - card_pad - bw + 6, ty + 3), badge, font=f_tag, fill=(162, 232, 152))
        draw.text((x0 + card_pad, ty + 23), meta, font=f_meta, fill=(146, 164, 184))

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    out = OUT_DIR / "rana_oled_faces.png"
    canvas.save(out)
    return out


def build_wiring_diagram() -> Path:
    """Pin-to-pin visual board diagram with minimal text and clear color-coded wires."""
    W, H = 1440, 820
    img = Image.new("RGB", (W, H), (247, 249, 252))
    d = ImageDraw.Draw(img)

    # Subtle breadboard-style dot grid
    for gx in range(24, W, 28):
        for gy in range(72, H - 56, 28):
            d.point((gx, gy), fill=(224, 230, 238))

    f_title = _pick_font(22, bold=True)
    f_board = _pick_font(15, bold=True)
    f_sub = _pick_font(12, bold=True)
    f_pin = _pick_font(12, bold=True)
    f_tiny = _pick_font(11)

    # Top title bar
    d.rectangle([0, 0, W, 56], fill=(24, 34, 48))
    d.rectangle([0, 0, 8, 56], fill=(104, 196, 108))
    d.text((24, 13), "RanaPet 硬件引脚连接图  (STM32F103C8T6)", font=f_title, fill=(244, 248, 252))

    # Color palette for wires
    C_5V = (214, 51, 51)
    C_3V3 = (232, 118, 26)
    C_GND = (52, 58, 64)
    C_U1_RX = (38, 150, 72)   # B7 -> PA10
    C_U1_TX = (22, 138, 130)  # PA9 -> B6
    C_U3_RX = (112, 72, 200)  # TXD -> PB11
    C_U3_TX = (156, 54, 181)  # PB10 -> RXD
    C_I2C_C = (28, 126, 214)  # PB8 -> SCL
    C_I2C_D = (16, 152, 173)  # PB9 -> SDA
    C_TOUCH = (217, 119, 6)   # OUT -> PA7
    C_PWM = (224, 79, 44)     # Servos PWM

    def pad(cx: int, cy: int, color=(235, 196, 72)):
        d.ellipse([cx - 5, cy - 5, cx + 5, cy + 5], fill=color, outline=(40, 46, 56), width=1)
        d.ellipse([cx - 2, cy - 2, cx + 2, cy + 2], fill=(30, 34, 40))

    def ortho_wire(p1, p2, mid_x, color, width=3, dashed=False):
        x1, y1 = p1
        x2, y2 = p2
        pts = [(x1, y1), (mid_x, y1), (mid_x, y2), (x2, y2)]
        d.line(pts, fill=color, width=width)
        d.ellipse([x1 - 4, y1 - 4, x1 + 4, y1 + 4], fill=color)
        d.ellipse([x2 - 4, y2 - 4, x2 + 4, y2 + 4], fill=color)

    # ================= CENTER: STM32F103C8T6 Blue Pill =================
    mx, my, mw, mh = 560, 118, 310, 560
    # USB connector at top
    d.rounded_rectangle([mx + 122, my - 18, mx + 188, my + 8], radius=4, fill=(195, 202, 212), outline=(90, 98, 110), width=2)
    d.text((mx + 139, my - 15), "USB", font=f_tiny, fill=(52, 58, 68))
    # Blue PCB
    d.rounded_rectangle([mx, my, mx + mw, my + mh], radius=12, fill=(24, 72, 150), outline=(14, 46, 102), width=3)
    # MCU IC square cleanly centered between left & right pin labels
    ic_x, ic_y, ic_s = mx + 111, my + 218, 88
    d.rounded_rectangle([ic_x, ic_y, ic_x + ic_s, ic_y + ic_s], radius=6, fill=(32, 36, 42), outline=(160, 170, 184), width=2)
    d.text((ic_x + 12, ic_y + 20), "STM32", font=f_board, fill=(230, 236, 244))
    d.text((ic_x + 9, ic_y + 42), "F103C8T6", font=f_sub, fill=(176, 192, 214))
    d.text((ic_x + 18, ic_y + 62), "72 MHz", font=f_tiny, fill=(138, 158, 184))

    # BOOT0/1 jumper visual near top
    d.rounded_rectangle([mx + 114, my + 24, mx + 196, my + 58], radius=4, fill=(18, 54, 116), outline=(92, 140, 210), width=1)
    d.rectangle([mx + 122, my + 31, mx + 142, my + 51], fill=(240, 196, 36))
    d.text((mx + 148, my + 33), "BOOT0", font=f_tiny, fill=(235, 240, 248))

    # SWD header at bottom
    d.rounded_rectangle([mx + 98, my + mh - 36, mx + 212, my + mh - 8], radius=4, fill=(18, 54, 116), outline=(92, 140, 210), width=1)
    d.text((mx + 110, my + mh - 30), "SWD (ST-Link)", font=f_tiny, fill=(220, 232, 248))

    # Left pins on STM32
    left_pins = [
        ("PA9 (TX1)", 175),
        ("PA10 (RX1)", 215),
        ("PB10 (TX3)", 350),
        ("PB11 (RX3)", 390),
        ("PB8 (SCL)", 525),
        ("PB9 (SDA)", 565),
        ("3.3V", 615),
    ]
    mcu_l = {}
    for label, py in left_pins:
        px = mx + 14
        pad(px, py)
        d.text((px + 12, py - 8), label, font=f_pin, fill=(242, 247, 255))
        mcu_l[label] = (px - 6, py)

    # Right pins on STM32
    right_pins = [
        ("PA7 (触摸)", 175),
        ("PA0 (左前)", 265),
        ("PA1 (右前)", 320),
        ("PA2 (左后)", 375),
        ("PA3 (右后)", 430),
        ("PA6 (尾巴)", 485),
        ("5V", 575),
        ("GND", 615),
    ]
    mcu_r = {}
    for label, py in right_pins:
        px = mx + mw - 14
        pad(px, py)
        tw = d.textlength(label, font=f_pin)
        d.text((px - 12 - tw, py - 8), label, font=f_pin, fill=(242, 247, 255))
        mcu_r[label] = (px + 6, py)

    # ================= LEFT MODULES =================
    # 1. SU-03T Voice Board (top-left)
    sx, sy, sw, sh = 55, 100, 275, 165
    d.rounded_rectangle([sx, sy, sx + sw, sy + sh], radius=10, fill=(32, 112, 62), outline=(20, 78, 42), width=2)
    d.text((sx + 14, sy + 12), "SU-03T 语音板", font=f_board, fill=(255, 255, 255))
    d.text((sx + 14, sy + 34), "9600 bps · 板载功放", font=f_tiny, fill=(208, 242, 218))
    # Mini speaker icon inside SU-03T
    d.rounded_rectangle([sx + 18, sy + 64, sx + 122, sy + 145], radius=8, fill=(22, 82, 46), outline=(126, 206, 152), width=1)
    d.ellipse([sx + 38, sy + 76, sx + 82, sy + 120], fill=(40, 46, 54), outline=(180, 190, 200), width=2)
    d.ellipse([sx + 52, sy + 90, sx + 68, sy + 106], fill=(120, 130, 142))
    d.text((sx + 28, sy + 124), "8Ω 喇叭直连", font=f_tiny, fill=(228, 248, 234))

    su_pins = [("B6 (RX)", sy + 75), ("B7 (TX)", sy + 115), ("5V / GND", sy + 146)]
    su_p = {}
    for lbl, py in su_pins:
        px = sx + sw - 14
        pad(px, py)
        tw = d.textlength(lbl, font=f_pin)
        d.text((px - 12 - tw, py - 8), lbl, font=f_pin, fill=(248, 252, 248))
        su_p[lbl] = (px + 6, py)

    # 2. JDY-23 Bluetooth (mid-left)
    bx, by, bw, bh = 55, 300, 275, 135
    d.rounded_rectangle([bx, by, bx + bw, by + bh], radius=10, fill=(84, 68, 166), outline=(54, 42, 118), width=2)
    d.text((bx + 14, by + 12), "JDY-23 蓝牙模块", font=f_board, fill=(255, 255, 255))
    d.text((bx + 14, by + 34), "115200 bps · BLE", font=f_tiny, fill=(224, 218, 252))
    # Antenna zigzag graphic
    ant = [(bx + 22, by + 106), (bx + 22, by + 76), (bx + 36, by + 76), (bx + 36, by + 100),
           (bx + 50, by + 100), (bx + 50, by + 76), (bx + 64, by + 76), (bx + 64, by + 106)]
    d.line(ant, fill=(242, 206, 92), width=3)

    bt_pins = [("RXD", by + 50), ("TXD", by + 90), ("VCC / GND", by + 118)]
    bt_p = {}
    for lbl, py in bt_pins:
        px = bx + bw - 14
        pad(px, py)
        tw = d.textlength(lbl, font=f_pin)
        d.text((px - 12 - tw, py - 8), lbl, font=f_pin, fill=(248, 246, 255))
        bt_p[lbl] = (px + 6, py)

    # 3. 1.3" SH1106 OLED (bottom-left)
    ox, oy, ow, oh = 55, 470, 275, 175
    d.rounded_rectangle([ox, oy, ox + ow, oy + oh], radius=10, fill=(24, 56, 92), outline=(14, 38, 66), width=2)
    d.text((ox + 14, oy + 10), "1.3\" SH1106 OLED", font=f_board, fill=(255, 255, 255))
    # Mini OLED glass showing Rana eyes
    gx0, gy0, gx1, gy1 = ox + 16, oy + 40, ox + 178, oy + 126
    d.rounded_rectangle([gx0, gy0, gx1, gy1], radius=5, fill=(6, 12, 22), outline=(74, 172, 214), width=2)
    # Cute cat eyes + w mouth
    d.ellipse([gx0 + 28, gy0 + 24, gx0 + 60, gy0 + 56], fill=(92, 225, 255))
    d.ellipse([gx0 + 38, gy0 + 32, gx0 + 50, gy0 + 48], fill=(6, 12, 22))
    d.ellipse([gx0 + 102, gy0 + 24, gx0 + 134, gy0 + 56], fill=(92, 225, 255))
    d.ellipse([gx0 + 112, gy0 + 32, gx0 + 124, gy0 + 48], fill=(6, 12, 22))
    d.arc([gx0 + 66, gy0 + 56, gx0 + 81, gy0 + 70], 0, 180, fill=(92, 225, 255), width=2)
    d.arc([gx0 + 81, gy0 + 56, gx0 + 96, gy0 + 70], 0, 180, fill=(92, 225, 255), width=2)
    d.text((ox + 18, oy + 138), "4 针 I2C (GND 开头)", font=f_tiny, fill=(186, 224, 248))

    ol_pins = [("SCL", oy + 55), ("SDA", oy + 95), ("VCC (3.3V)", oy + 145)]
    ol_p = {}
    for lbl, py in ol_pins:
        px = ox + ow - 14
        pad(px, py)
        tw = d.textlength(lbl, font=f_pin)
        d.text((px - 12 - tw, py - 8), lbl, font=f_pin, fill=(242, 248, 255))
        ol_p[lbl] = (px + 6, py)

    # ================= RIGHT MODULES =================
    # 4. TTP223 Touch Module (top-right)
    tx, ty, tw_b, th = 1090, 105, 290, 108
    d.rounded_rectangle([tx, ty, tx + tw_b, ty + th], radius=10, fill=(178, 52, 46), outline=(126, 30, 26), width=2)
    d.text((tx + 82, ty + 14), "TTP223 触摸模块", font=f_board, fill=(255, 255, 255))
    d.text((tx + 82, ty + 38), "3.3V · 摸头彩蛋", font=f_tiny, fill=(252, 224, 218))
    # Touch pad circle icon
    d.ellipse([tx + 214, ty + 52, tx + 266, ty + 100], fill=(214, 174, 72), outline=(255, 232, 160), width=2)
    d.text((tx + 227, ty + 68), "摸", font=f_board, fill=(84, 48, 12))

    pad(tx + 14, ty + 70)
    d.text((tx + 26, ty + 62), "I/O", font=f_pin, fill=(255, 248, 244))
    touch_out = (tx + 8, ty + 70)

    # 5. 5× SG90 Servos (mid-right)
    sv_x, sv_w, sv_h = 1090, 290, 44
    servos = [
        ("左前腿 FL", "PA0 (左前)", 243),
        ("右前腿 FR", "PA1 (右前)", 298),
        ("左后腿 RL", "PA2 (左后)", 353),
        ("右后腿 RR", "PA3 (右后)", 408),
        ("尾巴 Tail", "PA6 (尾巴)", 463),
    ]
    servo_in = []
    for name, mcu_key, sy0 in servos:
        d.rounded_rectangle([sv_x, sy0, sv_x + sv_w, sy0 + sv_h], radius=8, fill=(38, 118, 206), outline=(24, 78, 146), width=2)
        # Servo horn icon on right
        d.ellipse([sv_x + sv_w - 42, sy0 + 10, sv_x + sv_w - 18, sy0 + 34], fill=(242, 245, 248), outline=(70, 82, 98), width=1)
        d.ellipse([sv_x + sv_w - 33, sy0 + 19, sv_x + sv_w - 27, sy0 + 25], fill=(90, 100, 114))
        pad(sv_x + 14, sy0 + 22)
        d.text((sv_x + 28, sy0 + 13), f"SG90  {name}", font=f_sub, fill=(255, 255, 255))
        d.text((sv_x + 178, sy0 + 14), "5V / GND", font=f_tiny, fill=(208, 232, 255))
        servo_in.append((mcu_key, (sv_x + 8, sy0 + 22)))

    # 6. Power Supply (bottom-right)
    px0, py0, pw_b, ph_b = 1090, 540, 290, 128
    d.rounded_rectangle([px0, py0, px0 + pw_b, py0 + ph_b], radius=10, fill=(64, 74, 88), outline=(38, 46, 56), width=2)
    d.text((px0 + 82, py0 + 12), "电源轨 (≥ 2A)", font=f_board, fill=(255, 255, 255))
    d.text((px0 + 82, py0 + 36), "3.7V 锂电池 → 5V 升压", font=f_tiny, fill=(214, 224, 236))
    d.text((px0 + 82, py0 + 58), "建议并 1000µF 电容", font=f_tiny, fill=(255, 222, 138))
    d.text((px0 + 82, py0 + 86), "直供 5 路舵机 + SU-03T + 主控", font=f_tiny, fill=(198, 212, 228))

    pad(px0 + 14, py0 + 35, (235, 92, 92))
    d.text((px0 + 26, py0 + 27), "5V+", font=f_pin, fill=(255, 198, 198))
    pad(px0 + 14, py0 + 75, (150, 158, 168))
    d.text((px0 + 26, py0 + 67), "GND", font=f_pin, fill=(228, 232, 238))
    pwr_5v = (px0 + 8, py0 + 35)
    pwr_gnd = (px0 + 8, py0 + 75)

    # ================= DRAW PIN-TO-PIN WIRES =================
    # SU-03T <-> STM32 USART1 (TX<->RX)
    ortho_wire(su_p["B6 (RX)"], mcu_l["PA9 (TX1)"], 455, C_U1_TX, 3)
    ortho_wire(su_p["B7 (TX)"], mcu_l["PA10 (RX1)"], 495, C_U1_RX, 3)

    # JDY-23 <-> STM32 USART3 (TX<->RX)
    ortho_wire(bt_p["RXD"], mcu_l["PB10 (TX3)"], 455, C_U3_TX, 3)
    ortho_wire(bt_p["TXD"], mcu_l["PB11 (RX3)"], 495, C_U3_RX, 3)

    # OLED <-> STM32 I2C + 3.3V
    ortho_wire(ol_p["SCL"], mcu_l["PB8 (SCL)"], 455, C_I2C_C, 3)
    ortho_wire(ol_p["SDA"], mcu_l["PB9 (SDA)"], 495, C_I2C_D, 3)
    ortho_wire(ol_p["VCC (3.3V)"], mcu_l["3.3V"], 525, C_3V3, 3)

    # Wire callout pills (short, scannable)
    def pill(cx, cy, txt, col):
        tw = d.textlength(txt, font=f_tiny)
        d.rounded_rectangle([cx - tw / 2 - 7, cy - 10, cx + tw / 2 + 7, cy + 10], radius=5, fill=(255, 255, 255), outline=col, width=2)
        d.text((cx - tw / 2, cy - 7), txt, font=f_tiny, fill=col)

    pill(440, 175, "PA9 → B6 (播音触发)", C_U1_TX)
    pill(440, 215, "B7 → PA10 (语音指令)", C_U1_RX)
    pill(440, 246, "接 5V 电源轨 + GND", C_5V)
    pill(440, 350, "PB10 → RXD", C_U3_TX)
    pill(440, 390, "TXD → PB11", C_U3_RX)
    pill(440, 418, "接 3.3V/5V + GND", C_GND)
    pill(440, 525, "PB8 → SCL", C_I2C_C)
    pill(440, 565, "PB9 — SDA", C_I2C_D)
    pill(440, 615, "3.3V + GND", C_3V3)

    # Touch -> PA7
    ortho_wire(mcu_r["PA7 (触摸)"], touch_out, 980, C_TOUCH, 3)
    pill(980, 175, "PA7 ← 触摸信号", C_TOUCH)

    # 5× Servos PWM -> PA0..PA3, PA6
    for idx, (mcu_key, pt) in enumerate(servo_in):
        ortho_wire(mcu_r[mcu_key], pt, 945 + idx * 14, C_PWM, 3)
    pill(980, 240, "5 路 50Hz PWM", C_PWM)

    # Power 5V & GND to STM32 + bus up to Servos
    ortho_wire(mcu_r["5V"], pwr_5v, 975, C_5V, 4)
    ortho_wire(mcu_r["GND"], pwr_gnd, 1005, C_GND, 4)
    # 5V & GND vertical power bus feeding the 5 servos
    d.line([(1060, 575), (1060, 265)], fill=C_5V, width=3)
    d.ellipse([1056, 571, 1064, 579], fill=C_5V)
    d.line([(1072, 615), (1072, 265)], fill=C_GND, width=3)
    d.ellipse([1068, 611, 1076, 619], fill=C_GND)
    for _, (_, sy_mid) in servo_in:
        d.line([(1060, sy_mid - 7), (1090, sy_mid - 7)], fill=C_5V, width=2)
        d.line([(1072, sy_mid + 7), (1090, sy_mid + 7)], fill=C_GND, width=2)
    pill(975, 575, "5V 独立轨", C_5V)
    pill(975, 615, "全系统共地 GND", C_GND)

    # ================= BOTTOM LEGEND BAR =================
    d.rectangle([0, H - 52, W, H], fill=(236, 241, 248))
    d.line([0, H - 52, W, H - 52], fill=(204, 214, 226), width=1)
    legends = [
        (C_5V, "5V 电源轨（舵机/语音/主控，切勿接 3.3V）"),
        (C_3V3, "3.3V（OLED / 触摸）"),
        (C_GND, "GND（全模块共地）"),
        (C_U1_RX, "USART 交叉（TX 接 RX）"),
        (C_PWM, "5 路舵机 PWM（先归中 90° 再装腿）"),
    ]
    lx = 36
    ly = H - 32
    for col, text in legends:
        d.line([(lx, ly + 8), (lx + 24, ly + 8)], fill=col, width=4)
        d.text((lx + 32, ly), text, font=f_tiny, fill=(44, 54, 68))
        lx += int(d.textlength(text, font=f_tiny)) + 64

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    out = OUT_DIR / "system_wiring_overview.png"
    img.save(out)
    return out


if __name__ == "__main__":
    p1 = build_oled_faces_grid()
    p2 = build_wiring_diagram()
    print("Generated:", p1)
    print("Generated:", p2)
