"""Generate crisp visual figures for README.md and docs/.

Produces:
  - docs/images/rana_oled_faces.png        (8 custom 128x64 SH1106 OLED faces)
  - docs/images/system_wiring_overview.png (clean hardware wiring block diagram)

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

    scale = 2  # 256 x 128 OLED screen per card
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

    # Matcha accent bar
    draw.rectangle([pad_x, 20, pad_x + 6, 58], fill=(122, 199, 108))
    draw.text((pad_x + 18, 16), "RanaPet · 要乐奈定制 OLED 表情一览 (1.3\" SH1106 128×64)", font=f_title, fill=(240, 245, 250))
    draw.text(
        (pad_x + 18, 46),
        "直接从 firmware/custom_faces.json 真实点阵渲染 · 共 8 套乐奈专属表情（另保留官方 7 套基础表情）",
        font=f_sub,
        fill=(152, 168, 188),
    )

    for idx, face in enumerate(faces):
        r, c = divmod(idx, cols)
        x0 = pad_x + c * (card_w + gap_x)
        y0 = header_h + r * (card_h + gap_y)

        # Card body
        draw.rounded_rectangle(
            [x0, y0, x0 + card_w, y0 + card_h],
            radius=12,
            fill=(23, 30, 43),
            outline=(45, 62, 86),
            width=1,
        )
        # OLED glass bezel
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
    W, H = 1360, 780
    img = Image.new("RGB", (W, H), (249, 251, 253))
    d = ImageDraw.Draw(img)

    f_title = _pick_font(24, bold=True)
    f_sub = _pick_font(14)
    f_box_t = _pick_font(16, bold=True)
    f_box_s = _pick_font(13)
    f_wire = _pick_font(13, bold=True)
    f_note = _pick_font(13)

    # Header
    d.rectangle([32, 22, 38, 62], fill=(78, 154, 72))
    d.text((50, 18), "RanaPet 硬件接线总览（STM32F103C8T6 核心板）", font=f_title, fill=(22, 30, 42))
    d.text(
        (50, 49),
        "核心原则：全系统共地（GND 相通）· 串口全部交叉接（TX 接 RX）· 舵机直接走 5V 电源轨，不接 STM32 的 3.3V",
        font=f_sub,
        fill=(92, 106, 122),
    )

    def box(x, y, w, h, title, lines, fill, border, title_bg):
        d.rounded_rectangle([x, y, x + w, y + h], radius=10, fill=fill, outline=border, width=2)
        d.rounded_rectangle([x, y, x + w, y + 34], radius=10, fill=title_bg)
        d.rectangle([x, y + 20, x + w, y + 34], fill=title_bg)
        d.line([x, y + 34, x + w, y + 34], fill=border, width=1)
        d.text((x + 12, y + 7), title, font=f_box_t, fill=(255, 255, 255))
        yy = y + 44
        for line in lines:
            d.text((x + 12, yy), line, font=f_box_s, fill=(32, 42, 54))
            yy += 21

    # Center MCU
    mcu = (470, 140, 420, 460)
    box(
        *mcu,
        "STM32F103C8T6 最小系统板（72 MHz）",
        [
            "左侧通信与显示接口：",
            "  • PA9  (USART1_TX)  → 发语音播报帧给 SU-03T",
            "  • PA10 (USART1_RX)  ← 收 SU-03T 语音单字节",
            "  • PB10 (USART3_TX)  → 蓝牙模块 RX",
            "  • PB11 (USART3_RX)  ← 蓝牙模块 TX（115200）",
            "  • PB8  (SCL) / PB9 (SDA)  <-> 1.3\" SH1106 OLED",
            "",
            "右侧感知与舵机 PWM（50 Hz）：",
            "  • PA7  (数字输入)   ← TTP223 触摸模块 OUT",
            "  • PA0  (TIM2_CH1)   → 左前腿（左上 Servo1）",
            "  • PA1  (TIM2_CH2)   → 右前腿（右上 Servo2）",
            "  • PA2  (TIM2_CH3)   → 左后腿（左下 Servo3）",
            "  • PA3  (TIM2_CH4)   → 右后腿（右下 Servo4）",
            "  • PA6  (TIM3_CH1)   → 尾巴（Tail）",
            "",
            "电源与烧录：",
            "  • 5V / GND 接电池升压 5V 轨；SWDIO/SWCLK 接 ST-Link",
            "  • 若无 ST-Link：CH340 接 PA9/PA10 + BOOT0 置 1 烧录",
        ],
        fill=(242, 247, 255),
        border=(46, 102, 184),
        title_bg=(38, 88, 166),
    )

    # Left column modules
    su = (40, 100, 320, 170)
    box(
        *su,
        "SU-03T 离线语音模块（9600 bps）",
        [
            "• 供电：5V / GND",
            "• B7 (TX) → 接 STM32 PA10 (RX)",
            "• B6 (RX) ← 接 STM32 PA9  (TX)",
            "• SPK+/SPK- 直连 8Ω 喇叭（板载功放）",
            "• 烧录用 B6/B7 接 CH340 + 小扳手",
        ],
        fill=(243, 251, 244),
        border=(66, 148, 82),
        title_bg=(56, 134, 72),
    )

    bt = (40, 300, 320, 145)
    box(
        *bt,
        "JDY-23 蓝牙透传模块（115200 bps）",
        [
            "• 供电：3.3V~5V（按模块丝印）+ GND",
            "• TXD → 接 STM32 PB11 (RX)",
            "• RXD ← 接 STM32 PB10 (TX)",
            "• 手机蓝牙发单字节与语音协议完全通用",
        ],
        fill=(245, 245, 255),
        border=(94, 88, 182),
        title_bg=(82, 76, 168),
    )

    oled = (40, 475, 320, 140)
    box(
        *oled,
        "1.3 寸 I2C OLED（SH1106 128×64）",
        [
            "• 供电：3.3V / GND",
            "• SCL ← 接 STM32 PB8",
            "• SDA <-> 接 STM32 PB9",
            "• 买错成 0.96 寸 SSD1306 会花屏/偏移",
        ],
        fill=(238, 250, 254),
        border=(36, 132, 174),
        title_bg=(28, 118, 158),
    )

    # Right column modules
    touch = (1000, 100, 320, 135)
    box(
        *touch,
        "TTP223 触摸传感器（头顶彩蛋）",
        [
            "• 供电：3.3V / GND",
            "• I/O (OUT) → 接 STM32 PA7",
            "• 摸头触发：换开心表情 + 播「吃抹茶糖」",
            "• 1.5 秒冷却防连触（支持高电平触发）",
        ],
        fill=(255, 248, 238),
        border=(204, 126, 36),
        title_bg=(188, 112, 28),
    )

    servos = (1000, 265, 320, 180)
    box(
        *servos,
        "5 路 SG90 180° 舵机（四腿 + 尾巴）",
        [
            "• 棕线 = GND · 红线 = 5V 独立轨 · 橙线 = 信号",
            "• 左前(左上) = PA0  |  右前(右上) = PA1",
            "• 左后(左下) = PA2  |  右后(右下) = PA3",
            "• 尾巴(Tail) = PA6 (TIM3_CH1)",
            "• 首次装舵臂先通电归中 90°，再拧紧螺丝",
        ],
        fill=(255, 244, 244),
        border=(196, 68, 68),
        title_bg=(178, 56, 56),
    )

    pwr = (1000, 475, 320, 140)
    box(
        *pwr,
        "供电与防重启（14500 / 18650 电池）",
        [
            "• 3.7V 锂电池 → 充放电 5V 升压模块",
            "• 5V 至少 2A 输出（防 5 舵机齐动掉压复位）",
            "• 建议 5V 并联 470~1000µF 电解电容稳压",
            "• 主控 / 语音 / 蓝牙 / 舵机全部共 GND",
        ],
        fill=(248, 248, 248),
        border=(100, 110, 122),
        title_bg=(82, 92, 104),
    )

    def wire(x1, y1, x2, y2, color, label, mid_x=None, ly_off=-18):
        mid = mid_x if mid_x is not None else (x1 + x2) // 2
        d.line([(x1, y1), (mid, y1), (mid, y2), (x2, y2)], fill=color, width=3)
        d.ellipse([x1 - 4, y1 - 4, x1 + 4, y1 + 4], fill=color)
        d.ellipse([x2 - 4, y2 - 4, x2 + 4, y2 + 4], fill=color)
        tw = d.textlength(label, font=f_wire)
        lx = mid - tw / 2
        ly = (y1 + y2) / 2 + ly_off
        d.rounded_rectangle([lx - 5, ly - 2, lx + tw + 5, ly + 17], radius=4, fill=(255, 255, 255), outline=color, width=1)
        d.text((lx, ly), label, font=f_wire, fill=color)

    # Wires Left -> Center (staggered mid_x to avoid overlap)
    wire(360, 185, 470, 212, (56, 134, 72), "PA9/PA10", mid_x=415, ly_off=-26)
    wire(360, 372, 470, 260, (82, 76, 168), "PB10/PB11", mid_x=400, ly_off=10)
    wire(360, 545, 470, 298, (28, 118, 158), "PB8/PB9", mid_x=435, ly_off=60)

    # Wires Center -> Right
    wire(890, 345, 1000, 175, (188, 112, 28), "PA7", mid_x=935, ly_off=-40)
    wire(890, 415, 1000, 355, (178, 56, 56), "5×PWM", mid_x=955, ly_off=8)
    wire(890, 545, 1000, 545, (82, 92, 104), "5V+GND", mid_x=945, ly_off=-24)

    # Bottom checklist bar
    d.rounded_rectangle([40, 638, 1320, 756], radius=10, fill=(255, 252, 236), outline=(212, 176, 78), width=2)
    d.text((60, 650), "小白防踩坑 3 条铁律（通电前必看）：", font=f_box_t, fill=(142, 96, 14))
    d.text((60, 678), "1. SU-03T 的 B7(TX) 接 STM32 PA10(RX)，B6(RX) 接 PA9(TX) — 接成 TX-TX 会完全没反应；刷机前先拔语音板或给主板断电。", font=f_note, fill=(64, 56, 36))
    d.text((60, 702), "2. 蓝牙发指令和摸头想要出声，必须接通 PA9 -> B6，且 SU-03T 烧录 v6 固件（串口触发帧为 字节|0x80，如触摸 AA 55 81 55 AA）。", font=f_note, fill=(64, 56, 36))
    d.text((60, 726), "3. 首次安装舵机臂前，先给主板通电让 5 路舵机自动回到 90° 中立位，再套上腿部舵臂拧螺丝，避免通电撞限位扫齿。", font=f_note, fill=(64, 56, 36))

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    out = OUT_DIR / "system_wiring_overview.png"
    img.save(out)
    return out


if __name__ == "__main__":
    p1 = build_oled_faces_grid()
    p2 = build_wiring_diagram()
    print("Generated:", p1)
    print("Generated:", p2)
