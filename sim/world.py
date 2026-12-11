"""Hardware plant wired like the official desktop pet.

USART1 is the SU-03T. USART3 is the JDY-23 at 115200 and uses the same
single-byte commands. Legs are TIM2 PA0-PA3. The tail is TIM3 PA6.
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "voice"))

from engine import Engine  # noqa: E402

from contract import (  # noqa: E402
    action_script,
    byte_commands,
    face_images,
    mode_to_action,
)


def _voice_audio_payload(decision) -> dict:
    if decision is None:
        return {"reply_audio": None, "action_music": None}
    return {
        "reply_audio": decision.item.reply_audio,
        "action_music": decision.item.action_music,
    }


class Servo:
    def __init__(self, name: str, pin: str):
        self.name = name
        self.pin = pin
        self.angle = 90
        self.powered = True

    @property
    def degrees(self) -> float | None:
        if not self.powered:
            return None
        return float(self.angle)


class World:
    def __init__(self):
        self.logic_5v = True
        self.servo_5v = True
        self.mcu_on = False
        self.sign = 0
        self.led = False
        self.face = None
        self.trace: list[dict] = []
        self.voice = Engine.from_lexicon(ROOT / "voice" / "lexicon.json")
        self.commands = byte_commands()
        self.actions = mode_to_action()
        self.faces = face_images()
        self._merge_custom_extensions()
        self.legs = {
            1: Servo("左上", "PA0 TIM2_CH1"),
            2: Servo("右上", "PA1 TIM2_CH2"),
            3: Servo("左下", "PA2 TIM2_CH3"),
            4: Servo("右下", "PA3 TIM2_CH4"),
        }
        self.tail = Servo("尾巴", "PA6 TIM3_CH1")
        self.keys = {"PA7": False, "PA12": True}
        self.oled = "SH1106 1.3in 128x64"
        self.speed_delay = 200
        self.swing_delay = 6

    def _merge_custom_extensions(self) -> None:
        """Merge user-created OLED faces (Face_Mode >= 7) and custom lexicon commands."""
        import json
        import oled_render

        for entry in oled_render.face_catalog():
            self.faces[int(entry["mode"])] = entry["name"]

        lex_path = ROOT / "voice" / "lexicon.json"
        if not lex_path.is_file():
            return
        try:
            doc = json.loads(lex_path.read_text(encoding="utf-8"))
        except Exception:
            return
        default_face_by_mode = {
            0: 0, 1: 1, 2: 5, 3: 1, 4: 2, 5: 2, 6: 2, 7: 2,
            8: 4, 9: 1, 10: 2, 11: 2, 12: 5, 13: 6, 14: 4,
        }
        for item in doc.get("items", []):
            if item.get("kind") != "command":
                continue
            raw_ser = item.get("serial")
            if not raw_ser:
                continue
            s = str(raw_ser)
            if s.lower().startswith("0x"):
                b = int(s, 16) & 0xFF
            elif len(s) == 1:
                b = ord(s) & 0xFF
            elif len(s) == 2 and all(c in "0123456789abcdefABCDEF" for c in s):
                b = int(s, 16) & 0xFF
            else:
                continue
            if b in (0x38, 0x39):
                continue
            sign = item.get("sign")
            face_raw = item.get("face_mode")
            if sign is None and face_raw is None:
                continue
            existing = self.commands.get(b)
            mode_val = int(sign) if sign is not None else (existing["mode"] if existing else None)
            if face_raw is not None:
                face_val = int(face_raw)
            elif existing and existing.get("face_mode") is not None:
                face_val = existing["face_mode"]
            else:
                face_val = default_face_by_mode.get(mode_val, 5)
            self.commands[b] = {
                "mode": mode_val,
                "face_mode": face_val,
                "reply_audio": item.get("reply_audio") or None,
                "action_music": item.get("action_music") or None,
            }

    def power_on(self) -> None:
        if not self.logic_5v:
            self.mcu_on = False
            self.trace.append({"event": "mcu_off", "reason": "logic buck off"})
            return
        self.mcu_on = True
        for servo in (*self.legs.values(), self.tail):
            servo.powered = self.servo_5v
            servo.angle = 90
        # main() shows Face_sleep, then the loop runs Action_Mode 0.
        self.face = "Face_sleep"
        script = action_script(self.actions[0])
        self._apply_script(script)
        self.trace.append({"event": "boot", "face": self.face, "pose": self.pose()})

    def hear(self, text: str, now: float) -> dict:
        decision = self.voice.feed(text, now)
        if decision is None or not decision.serial_byte:
            reply = None if decision is None else decision.item.reply
            reason = "spoken" if decision is not None else ("asleep" if not self.voice.awake else "unknown")
            audio = _voice_audio_payload(decision)
            self.trace.append(
                {
                    "event": "voice",
                    "text": text,
                    "reply": reply,
                    "awake": self.voice.awake,
                    "byte": None,
                    "reason": reason,
                    **audio,
                }
            )
            return {
                "moved": False,
                "reply": reply,
                "awake": self.voice.awake,
                "reason": reason,
                "script": None,
                **audio,
            }
        byte = decision.serial_byte[0]
        audio = _voice_audio_payload(decision)
        self.trace.append(
            {
                "event": "uart1",
                "text": text,
                "reply": decision.item.reply,
                "byte": byte,
                "sign": decision.item.sign,
                **audio,
            }
        )
        script = self._dispatch(byte)
        return {
            "moved": script is not None,
            "reply": decision.item.reply,
            "sign": decision.item.sign,
            "action": None if script is None else script["action"],
            "script": script,
            "awake": True,
            "reason": None if script is not None else "speed",
            **audio,
        }

    def touch(self, now: float) -> dict:
        """PA7 touch sensor (TTP223) rising edge, as firmware/src/ai_protocol.c handles it.

        The STM32 shows the touch face and sends the lexicon `touch.uart_frame` to the
        SU-03T, which plays the bound clip. Ignored while the MCU is off and inside the
        cooldown window, like the firmware.
        """
        cfg = self.voice.touch
        if cfg is None:
            self.trace.append({"event": "touch_ignored", "reason": "no touch block in lexicon"})
            return {"touched": False, "reason": "disabled", "reply": None, "reply_audio": None}
        if not self.mcu_on:
            self.trace.append({"event": "dropped", "reason": "touch while mcu off"})
            return {"touched": False, "reason": "mcu_off", "reply": None, "reply_audio": None}
        cooldown = float(cfg.get("cooldown_ms", 1500)) / 1000.0
        last = getattr(self, "_last_touch", None)
        if last is not None and (now - last) < cooldown:
            self.trace.append({"event": "touch_ignored", "reason": "cooldown"})
            return {"touched": False, "reason": "cooldown", "reply": None, "reply_audio": None}
        self._last_touch = now
        face_mode = cfg.get("face_mode")
        if face_mode is not None:
            self.face = self.faces.get(int(face_mode), self.face)
        reply = cfg.get("reply") or None
        reply_audio = cfg.get("reply_audio") or None
        frame = str(cfg.get("uart_frame", "AA 55 81 55 AA"))
        self.trace.append(
            {
                "event": "touch",
                "pin": cfg.get("pin", "PA7"),
                "face": self.face,
                "uart_frame": frame,
                "reply": reply,
                "reply_audio": reply_audio,
            }
        )
        return {
            "touched": True,
            "reason": None,
            "reply": reply,
            "reply_audio": reply_audio,
            "face": self.face,
            "uart_frame": frame,
        }

    def bluetooth(self, payload: bytes) -> dict:
        if len(payload) != 1:
            raise ValueError("official JDY-23 frames are 1 byte, same as SU-03T")
        byte = payload[0]
        cmd_meta = self.commands.get(byte) if self.mcu_on else None
        reply_audio = cmd_meta.get("reply_audio") if cmd_meta else None
        action_music = cmd_meta.get("action_music") if cmd_meta else None
        uart_frame = f"AA 55 {(byte | 0x80):02X} 55 AA" if (reply_audio or action_music) else None
        self.trace.append(
            {
                "event": "uart3",
                "hex": payload.hex(),
                "byte": byte,
                "uart_frame": uart_frame,
                "reply_audio": reply_audio,
                "action_music": action_music,
            }
        )
        script = self._dispatch(byte)
        return {
            "moved": script is not None,
            "sign": None if byte not in self.commands else self.commands[byte]["mode"],
            "action": None if script is None else script["action"],
            "script": script,
            "reason": None if script is not None else "bt",
            "reply_audio": reply_audio,
            "action_music": action_music,
            "uart_frame": uart_frame,
        }

    def _dispatch(self, byte: int) -> dict | None:
        if not self.mcu_on:
            self.trace.append({"event": "dropped", "byte": byte})
            return None
        command = self.commands.get(byte)
        if command is None:
            self.trace.append({"event": "unknown_byte", "byte": byte})
            return None
        self.led = not self.led
        if command["face_mode"] is not None:
            self.face = self.faces.get(command["face_mode"], self.face)
        mode = command["mode"]
        if mode is None:
            if byte == 0x38:
                if self.speed_delay == 120:
                    self.face = self.faces.get(3, self.face)
                if self.speed_delay > 100:
                    self.speed_delay -= 20
                else:
                    self.face = self.faces.get(2, self.face)
                    self.speed_delay = 200
                self.trace.append(
                    {
                        "event": "speed",
                        "byte": byte,
                        "face": self.face,
                        "speed_delay": self.speed_delay,
                        "swing_delay": self.swing_delay,
                    }
                )
                return None
            if byte == 0x39:
                if self.swing_delay == 4:
                    self.face = self.faces.get(3, self.face)
                if self.swing_delay > 3:
                    self.swing_delay -= 1
                else:
                    self.face = self.faces.get(4, self.face)
                    self.swing_delay = 9
                self.trace.append(
                    {
                        "event": "speed",
                        "byte": byte,
                        "face": self.face,
                        "speed_delay": self.speed_delay,
                        "swing_delay": self.swing_delay,
                    }
                )
                return None
            # Face-only custom command (changes OLED face without disturbing leg posture)
            self.trace.append({"event": "face_only", "byte": byte, "face": self.face})
            return {
                "action": "FaceOnly",
                "face": self.face,
                "loops_forever": False,
                "setup_frames": [],
                "loop_frames": [],
                "post_frames": [],
                "steps": [],
            }
        self.sign = mode
        action = self.actions[mode]
        script = action_script(action)
        script["face"] = self.face
        script["speed_delay"] = self.speed_delay
        script["swing_delay"] = self.swing_delay
        if script.get("next_mode") is not None and script["next_mode"] in self.actions:
            follow = action_script(self.actions[script["next_mode"]])
            script["post_frames"] = follow["setup_frames"]
            script["next_action"] = follow["action"]
        else:
            script["post_frames"] = []
            script["next_action"] = None
        self._apply_script(script)
        self.trace.append(
            {
                "event": "action",
                "sign": mode,
                "action": action,
                "face": self.face,
                "servo_powered": self.servo_5v,
                "script": script,
                "pose": self.pose(),
            }
        )
        return script

    def _apply_script(self, script: dict) -> None:
        if not self.servo_5v:
            return
        all_frames = list(script.get("setup_frames") or []) + list(script.get("loop_frames") or []) + list(script.get("post_frames") or [])
        if all_frames:
            for fr in all_frames:
                if fr["kind"] == "pose":
                    for ch_k, ang in fr["set"].items():
                        if ch_k == "tail":
                            self.tail.angle = int(ang)
                        elif int(ch_k) in self.legs:
                            self.legs[int(ch_k)].angle = int(ang)
                elif fr["kind"] == "sweep":
                    for ch_k in fr["channels"]:
                        if ch_k == "tail":
                            self.tail.angle = int(fr["end"])
                        elif int(ch_k) in self.legs:
                            self.legs[int(ch_k)].angle = int(fr["end"])
            return
        for step in script["steps"]:
            channel = step["channel"]
            if channel == "tail":
                self.tail.angle = step["angle"]
            elif channel in self.legs:
                self.legs[channel].angle = step["angle"]

    def set_angle(self, channel, angle: int) -> int:
        if channel == "tail":
            if self.tail.powered:
                self.tail.angle = angle
            return self.tail.angle
        servo = self.legs[int(channel)]
        if servo.powered:
            servo.angle = angle
        return servo.angle

    def pose(self) -> dict:
        servos = list(self.legs.values()) + [self.tail]
        return {
            servo.name: None if not servo.powered else {"angle": servo.angle, "deg": servo.degrees}
            for servo in servos
        }
