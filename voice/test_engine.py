"""State-machine tests for the SU-03T voice lexicon and STM32 voice_map.h sync."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from engine import Engine
from gen_firmware_table import OUT, render


def test_voice_engine_state_machine() -> None:
    engine = Engine.from_lexicon()
    assert engine.feed("\u4f60\u559c\u6b22\u4ec0\u4e48", 0) is None
    assert engine.awake is False

    wake = engine.feed("Rana Chan", 10)  # sim phrase; chip phrase is 拉娜昌
    assert wake is not None and wake.serial_byte == b"1"  # wake also stands the cat up
    assert wake.item.reply == "\u6765\u6f14\u51fa\u5427"
    assert wake.item.reply_audio == "sounds/live_yaru.mp3"
    assert engine.awake is True

    forward = engine.feed("\u4f60\u559c\u6b22\u4ec0\u4e48", 12)
    assert forward is not None
    assert forward.serial_byte == b"3"
    assert forward.item.sign == 4
    assert forward.item.action_music == "sounds/matcha_like.mp3"

    meow = engine.feed("\u55b5\u55b5", 13)
    assert meow is not None and meow.serial_byte == b"G" and meow.item.sign is None
    assert meow.item.reply == "\u55b5\u55b5" and meow.item.reply_audio == "sounds/miao.mp3"
    assert engine.feed("\u53eb", 13.1) is None  # old bark command is gone
    for gone in ("\u5de6\u8f6c", "\u53f3\u8f6c", "\u589e\u52a0\u79fb\u901f", "\u5411\u524d\u8df3", "\u5411\u540e\u8df3"):
        assert engine.feed(gone, 13.15) is None, gone  # removed voice commands
    for tail in ("\u706f\u6765\u4e86", "\u6709\u62b9\u8336"):
        wag = engine.feed(tail, 13.16)
        assert wag is not None and wag.serial_byte == b"@" and wag.item.sign == 9

    back = engine.feed("\u6f14\u51fa\u7ed3\u675f", 13.2)
    assert back is not None and back.serial_byte == b"4"
    assert back.item.action_music == "sounds/byebye.mp3"

    name_q = engine.feed("\u4f60\u7684\u540d\u5b57\u662f\u4ec0\u4e48\uff1f", 13.3)
    assert name_q is not None and name_q.serial_byte == b"H" and name_q.item.sign is None
    assert name_q.item.reply_audio == "sounds/name_call.mp3"

    lie_down = engine.feed("\u8db4\u4e0b", 13.4)
    assert lie_down is not None and lie_down.item.action_music == "sounds/boring_woman.mp3"
    swing = engine.feed("\u6447\u6446", 13.5)
    assert swing is not None and swing.item.action_music == "sounds/haruhikage.mp3"

    hello = engine.feed("\u4f60\u597d\u4e50\u5948", 14)
    assert hello is not None and hello.serial_byte == b"C" and hello.item.sign == 13

    rana = engine.feed("Rana", 14.5)
    assert rana is not None and rana.serial_byte == b"F" and rana.item.sign == 2
    assert rana.item.reply == "\u809a\u5b50\u997f\u4e86"
    assert rana.item.reply_audio == "sounds/hungry.mp3"
    assert engine.feed("\u62c9\u5a1c", 14.6) is not None  # chip-side Chinese phrase

    guitar = engine.feed("\u5f39\u5409\u4ed6", 14.7)
    assert guitar is not None and guitar.serial_byte == b"E" and guitar.item.sign == 14
    assert guitar.item.action_music == "sounds/guitar_solo.mp3"
    assert engine.touch is not None and engine.touch["reply_audio"] == "sounds/matcha_candy.mp3"

    assert engine.feed("\u7ad9\u7acb", 14.7 + engine.wake_timeout_sec) is None
    assert engine.awake is False

    on_disk = OUT.read_text(encoding="utf-8")
    assert on_disk == render(), "firmware/src/voice_map.h is stale; run python voice/gen_firmware_table.py"
    assert "0x33U" in on_disk
    assert "0x43U" in on_disk
    for official in ("0x35U", "0x36U", "0x41U", "0x42U"):  # Bluetooth/AI bytes survive voice deletion
        assert official in on_disk


def main() -> None:
    test_voice_engine_state_machine()
    engine = Engine.from_lexicon()
    print("ok", len(engine.items), "items")


if __name__ == "__main__":
    main()
