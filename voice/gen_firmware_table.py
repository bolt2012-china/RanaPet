"""Generate firmware/src/voice_map.h from voice/lexicon.json for STM32 AI-Bridge.

Replaces the old keil5/HARDWARE/VOICE/voice_cmd.c Tianwen generator so custom
SU-03T serial bytes edited in voice/lexicon.json automatically sync into
STM32 firmware/src/ai_protocol.c when compiled with PlatformIO.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LEXICON = Path(__file__).with_name("lexicon.json")
OUT_HEADER = ROOT / "firmware" / "src" / "voice_map.h"
OUT = OUT_HEADER

# Default OLED Face_Mode for each Action_Mode (matches official BlueTooth.c)
_DEFAULT_FACE_FOR_ACTION = {
    0: 0,   # Face_sleep
    1: 1,   # Face_stare
    2: 5,   # Face_eyes
    3: 1,   # Face_stare
    4: 2,   # Face_happy
    5: 2,   # Face_happy
    6: 2,   # Face_happy
    7: 2,   # Face_happy
    8: 4,   # Face_very_happy
    9: 1,   # Face_stare (wag tail)
    10: 2,  # Face_happy
    11: 2,  # Face_happy
    12: 5,  # Face_eyes
    13: 6,  # Face_hello
    14: 4,  # Face_very_happy (guitar, custom_actions.c)
}


def _serial_byte(raw_serial) -> int | None:
    if raw_serial is None or raw_serial == "":
        return None
    s = str(raw_serial)
    if s.lower().startswith("0x"):
        return int(s, 16) & 0xFF
    if len(s) == 1:
        return ord(s) & 0xFF
    if len(s) == 2 and all(c in "0123456789abcdefABCDEF" for c in s):
        return int(s, 16) & 0xFF
    raise ValueError(f"serial must be a single byte or 2-hex-digit string, got {raw_serial!r}")


# Bytes the vendor BlueTooth.c always understands (Bluetooth / AI app buttons), whether or
# not a voice phrase is bound to them. Removing a phrase from lexicon.json must not
# remove the byte from the firmware. (byte, Action_Mode, face). 0x38/0x39 (speed only)
# are handled directly in ai_protocol.c, so they are not listed here.
_OFFICIAL_BYTES = (
    (0x29, 0, 0), (0x30, 1, 1), (0x31, 2, 5), (0x32, 3, 1), (0x33, 4, 2),
    (0x34, 5, 2), (0x35, 6, 2), (0x36, 7, 2), (0x37, 8, 4),
    (0x40, 9, 1), (0x41, 10, 2), (0x42, 11, 2), (0x43, 13, 6),
)


def render_voice_map_header(lexicon: dict | None = None) -> str:
    data = lexicon if lexicon is not None else json.loads(LEXICON.read_text(encoding="utf-8"))
    rows: list[str] = []
    seen_bytes: set[int] = set()
    for byte, act, face in _OFFICIAL_BYTES:
        seen_bytes.add(byte)
        tail = 1 if (byte == 0x40 or act == 9) else 0
        rows.append(f"    {{ 0x{byte:02X}U, 0x{act:04X}U, {face}U, {tail}U, 0U }}, /* official */")
    official_rows = dict(zip((b for b, _, _ in _OFFICIAL_BYTES), range(len(rows))))
    for item in data.get("items", []):
        if item.get("kind") != "command":
            continue
        b = _serial_byte(item.get("serial"))
        sign = item.get("sign")
        face_raw = item.get("face_mode")
        if b is None:
            continue
        if sign is None and face_raw is None:
            continue
        if b in (0x38, 0x39):
            continue  # speed bytes are handled directly in ai_protocol.c
        if b in seen_bytes and b not in official_rows:
            continue
        act = 0xFFFF if sign is None else int(sign)
        face = int(face_raw) if face_raw is not None else _DEFAULT_FACE_FOR_ACTION.get(act, 5)
        is_tail_toggle = 1 if (b == 0x40 or act == 9) else 0
        has_audio = 1 if (item.get("reply_audio") or item.get("action_music")) else 0
        row = f"    {{ 0x{b:02X}U, 0x{act:04X}U, {face}U, {is_tail_toggle}U, {has_audio}U }}, /* id={item.get('id')} */"
        if b in official_rows:
            # first lexicon item bound to an official byte overrides its default entry
            rows[official_rows.pop(b)] = row
        else:
            seen_bytes.add(b)
            rows.append(row)

    body = "\n".join(rows)
    touch = data.get("touch") if isinstance(data.get("touch"), dict) else None
    if touch:
        face = touch.get("face_mode")
        face = 4 if face is None else int(face)
        cooldown = int(touch.get("cooldown_ms", 1500))
        frame = _parse_frame(touch.get("uart_frame", "AA 55 81 55 AA"))
        touch_block = (
            "/* Touch sensor on PA7 (TTP223 OUT, active high). STM32 plays the face and\n"
            " * sends this frame to the SU-03T over USART1; configure the matching\n"
            " * serial-receive trigger on smartpi.cn (see docs/ SU03T guide, touch section). */\n"
            "#define TOUCH_ENABLED 1\n"
            f"#define TOUCH_FACE_MODE {face}U\n"
            f"#define TOUCH_COOLDOWN_MS {cooldown}U\n"
            f"#define TOUCH_FRAME_LEN {len(frame)}U\n"
            "#define TOUCH_FRAME_BYTES { " + ", ".join(f"0x{b:02X}U" for b in frame) + " }\n\n"
        )
    else:
        touch_block = "#define TOUCH_ENABLED 0\n\n"
    return (
        "#ifndef __VOICE_MAP_H\n"
        "#define __VOICE_MAP_H\n\n"
        "#include <stdint.h>\n\n"
        "/* Auto-generated from voice/lexicon.json by voice/gen_firmware_table.py.\n"
        " * Do not edit manually; re-run: python voice/gen_firmware_table.py\n"
        " */\n\n"
        "typedef struct {\n"
        "    uint8_t byte;\n"
        "    uint16_t action_mode;\n"
        "    uint16_t face_mode;\n"
        "    uint8_t toggle_tail;\n"
        "    uint8_t has_audio;\n"
        "} VoiceLexiconEntry_t;\n\n"
        "static const VoiceLexiconEntry_t kVoiceLexiconMap[] = {\n"
        f"{body}\n"
        "};\n\n"
        "#define VOICE_LEXICON_COUNT (sizeof(kVoiceLexiconMap) / sizeof(kVoiceLexiconMap[0]))\n\n"
        f"{touch_block}"
        "#endif\n"
    )


def _parse_frame(raw) -> list[int]:
    parts = str(raw).replace(",", " ").split()
    frame = [int(p, 16) & 0xFF for p in parts]
    if not 1 <= len(frame) <= 16:
        raise ValueError(f"touch.uart_frame must be 1..16 hex bytes, got {raw!r}")
    return frame


def generate_voice_map(out_path: Path | None = None) -> dict:
    target = out_path or OUT_HEADER
    text = render_voice_map_header()
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text, encoding="utf-8", newline="\n")
    count = text.count("/* id=")
    return {"ok": True, "header": str(target), "mapped_commands": count}


render = render_voice_map_header


def main() -> int:
    parser = argparse.ArgumentParser(description="Generate firmware/src/voice_map.h from voice/lexicon.json")
    parser.add_argument("--out", default="", help="Optional custom output path")
    args = parser.parse_args()
    res = generate_voice_map(Path(args.out) if args.out else None)
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
