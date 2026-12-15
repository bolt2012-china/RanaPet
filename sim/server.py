"""Local digital-twin panel server: adjust the virtual dog, connect AI via HTTP/MCP, or virtual flash.

    python sim/server.py            # http://127.0.0.1:8765
    python sim/server.py --port 9000

GET  /state          current hardware + firmware contract + AI telemetry + safety check
GET  /spec           digitized hardware/spec.json
GET  /cad            extracted STEP geometry (hardware/cad_shell.json)
GET  /shell_mesh     tessellated printed-shell mesh for the 3D twin (hardware/shell_mesh.json)
GET  /tail_mesh      printable cat-tail mesh for the 3D twin (hardware/tail_mesh.json)
GET  /wiring         interactive wiring bench (separate from the command panel)
GET  /wiring/plan    hardware/wiring_plan.json
GET  /wiring/expected  expected wire edges (required and/or optional)
POST /wiring/check   {"wires":[["a","b"],...]} validate against the plan
POST /wiring/power_on  check + subsystem smoke tests on a fresh World
GET  /calibration    per-servo trim offsets and soft limits
POST /calibration    update calibration (optional {"persist": true} saves hardware/calibration.json)
GET  /face/Face_sleep PNG plus 128x64 pixels (page-column, bit 0 = top)
POST /act            {"kind": "hear"|"touch"|"bluetooth"|"power"|"key"|"servo"|"servos"|"face"|"oled_text"|"watchdog"|"estop"|"resume", ...}
POST /oled           {"name": "Face_sleep", "pixels": [[0|1]*128]*64} writes OLED_Data.c
POST /virtual_flash  {"poses": {action: {angles, replace_all, loops, tail}}, "lexicon": {...}, "reload": true}
POST /reload         rebuild the plant from the current sources
POST /replay         rerun scenarios; returns invariant failures + trace
GET  /voice/sounds   list wav/mp3 under voice/sounds/
POST /voice/sounds/upload  {"filename": "x.wav", "data_b64": "..."}
GET  /voice/sounds/<name>  serve a sound file for <audio> preview
"""

from __future__ import annotations

import argparse
import base64
import json
import mimetypes
import sys
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlparse

ROOT = Path(__file__).resolve().parents[1]
SIM_DIR = Path(__file__).resolve().parent
for p in (str(ROOT), str(SIM_DIR)):
    if p not in sys.path:
        sys.path.insert(0, p)

import invariants
import oled_render
import virtual_flash
from world import World

from hardware import load_calibration, load_spec, save_calibration
from hardware.kinematics import validate_pose

WEB = SIM_DIR / "web" / "index.html"
WIRING_WEB = SIM_DIR / "web" / "wiring.html"
WIRING_PLAN_PATH = ROOT / "hardware" / "wiring_plan.json"
CAD_PATH = ROOT / "hardware" / "cad_shell.json"
SHELL_MESH_PATH = ROOT / "hardware" / "shell_mesh.json"
TAIL_MESH_PATH = ROOT / "hardware" / "tail_mesh.json"

_SERVO_NAME_TO_CH = {"fl": 1, "fr": 2, "rl": 3, "rr": 4, "tail": "tail"}
_FACE_NAMES = [
    "Face_sleep",
    "Face_stare",
    "Face_happy",
    "Face_mania",
    "Face_very_happy",
    "Face_eyes",
    "Face_hello",
]
_FACE_ALIASES = {
    "sleep": 0,
    "stare": 1,
    "happy": 2,
    "mania": 3,
    "very_happy": 4,
    "eyes": 5,
    "hello": 6,
}


def _json_bytes(payload) -> bytes:
    return json.dumps(payload, ensure_ascii=False, indent=2).encode("utf-8")


class Panel:
    def __init__(self):
        self.world = World()
        self.world.power_on()
        self.started = time.monotonic()
        self.spec = load_spec()
        self.calibration = load_calibration()
        self.control_mode = "action"  # action | direct | estop
        self.oled_text: dict | None = None
        self.watchdog_ms = int(self.spec.get("safety", {}).get("default_watchdog_ms", 5000))
        self.version = 1
        self._cad_summary = self._load_cad_summary()

    def _load_cad_summary(self) -> dict:
        if CAD_PATH.is_file():
            try:
                raw = json.loads(CAD_PATH.read_text(encoding="utf-8"))
                return {
                    "available": True,
                    "source": raw.get("source"),
                    "size_mm": raw.get("size_mm"),
                    "vertex_count": raw.get("vertex_count"),
                    "total_straight_edges": raw.get("total_straight_edges"),
                    "segment_count": len(raw.get("segments") or []),
                }
            except Exception:
                pass
        return {"available": False, "size_mm": None}

    def _current_angles_dict(self) -> dict[str, int]:
        w = self.world
        return {
            "fl": int(w.legs[1].angle),
            "fr": int(w.legs[2].angle),
            "rl": int(w.legs[3].angle),
            "rr": int(w.legs[4].angle),
            "tail": int(w.tail.angle),
        }

    def _touch(self) -> None:
        self.version += 1

    # ----- read side -----------------------------------------------------

    def state(self) -> dict:
        fw = virtual_flash.current_state()
        w = self.world
        legs = []
        for channel, servo in w.legs.items():
            legs.append(
                {
                    "channel": channel,
                    "name": servo.name,
                    "pin": servo.pin,
                    "angle": servo.angle,
                    "deg": None if servo.degrees is None else round(servo.degrees, 1),
                    "powered": servo.powered,
                }
            )
        cur_angles = self._current_angles_dict()
        s_rep = validate_pose(
            cur_angles,
            current=cur_angles,
            spec=self.spec,
            calibration=self.calibration,
        ).to_dict()
        clr = s_rep.get("min_clearance_mm") or {}
        s_rep["left_clearance_mm"] = clr.get("left")
        s_rep["right_clearance_mm"] = clr.get("right")
        safety = s_rep
        return {
            "version": self.version,
            "control_mode": self.control_mode,
            "watchdog_ms": self.watchdog_ms,
            "oled_text": self.oled_text,
            "mcu_on": w.mcu_on,
            "logic_5v": w.logic_5v,
            "servo_5v": w.servo_5v,
            "led": w.led,
            "sign": w.sign,
            "face": w.face,
            "awake": w.voice.awake,
            "speed_delay": w.speed_delay,
            "swing_delay": w.swing_delay,
            "legs": legs,
            "tail": {
                "name": w.tail.name,
                "pin": w.tail.pin,
                "angle": w.tail.angle,
                "deg": None if w.tail.degrees is None else round(w.tail.degrees, 1),
                "powered": w.tail.powered,
            },
            "angles": cur_angles,
            "safety": safety,
            "calibration": self.calibration,
            "cad": self._cad_summary,
            "keys": w.keys,
            "oled": w.oled,
            "actions": fw["actions"],
            "faces": fw["faces"],
            "face_catalog": fw["face_catalog"],
            "lexicon": fw["lexicon"],
            "trace_tail": w.trace[-12:],
        }

    # ----- calibration ---------------------------------------------------

    def update_calibration(self, payload: dict) -> dict:
        cal = json.loads(json.dumps(self.calibration))
        # Support either full calibration document ({"servos": {...}}) or partial ({"trims": ..., "soft_limits": ...})
        if isinstance(payload.get("servos"), dict):
            for k, cfg in payload["servos"].items():
                if k not in cal["servos"]:
                    raise ValueError(f"unknown servo {k!r}")
                tr = int(cfg.get("trim_deg", cal["servos"][k]["trim_deg"]))
                lo = int(cfg.get("min_deg", cal["servos"][k]["min_deg"]))
                hi = int(cfg.get("max_deg", cal["servos"][k]["max_deg"]))
                if not -30 <= tr <= 30 or not (0 <= lo < hi <= 180):
                    raise ValueError(f"invalid calibration for {k}: {cfg}")
                cal["servos"][k]["trim_deg"] = tr
                cal["servos"][k]["min_deg"] = lo
                cal["servos"][k]["max_deg"] = hi
        trims = payload.get("trims") or {}
        soft_limits = payload.get("soft_limits") or {}
        for k, v in trims.items():
            if k not in cal["servos"]:
                raise ValueError(f"unknown servo {k!r}")
            iv = int(v)
            if not -30 <= iv <= 30:
                raise ValueError(f"trim for {k} out of range -30..30")
            cal["servos"][k]["trim_deg"] = iv
        for k, lim in soft_limits.items():
            if k not in cal["servos"]:
                raise ValueError(f"unknown servo {k!r}")
            lo, hi = int(lim[0]), int(lim[1])
            if not (0 <= lo < hi <= 180):
                raise ValueError(f"invalid soft limits for {k}: {lim}")
            cal["servos"][k]["min_deg"] = lo
            cal["servos"][k]["max_deg"] = hi
        if payload.get("persist", False):
            save_calibration(cal)
        self.calibration = cal
        self.world.trace.append({"event": "calibration", "persist": bool(payload.get("persist", False))})
        self._touch()
        return {"ok": True, "calibration": self.calibration, "persisted": bool(payload.get("persist", False))}

    # ----- act side ------------------------------------------------------

    def act(self, payload: dict) -> dict:
        kind = payload.get("kind")
        w = self.world
        now = time.monotonic() - self.started

        if kind == "estop":
            self.control_mode = "estop"
            release_pwm = bool(payload.get("release_pwm", True))
            if release_pwm:
                w.servo_5v = False
                for servo in (*w.legs.values(), w.tail):
                    servo.powered = False
            self.oled_text = {"text": "ESTOP", "x": 36, "y": 24, "font": 8, "clear": True}
            w.trace.append({"event": "estop", "release_pwm": release_pwm})
            self._touch()
            return {"ok": True, "control_mode": self.control_mode, "release_pwm": release_pwm}

        if kind == "resume":
            self.control_mode = "action"
            self.oled_text = None
            w.servo_5v = True
            for servo in (*w.legs.values(), w.tail):
                servo.powered = True
            w.bluetooth(bytes([0x31]))
            w.trace.append({"event": "resume"})
            self._touch()
            return {"ok": True, "control_mode": self.control_mode, "angles": self._current_angles_dict()}

        if kind == "watchdog":
            t = int(payload.get("timeout_ms", 5000))
            if not 0 <= t <= 65535:
                raise ValueError("timeout_ms must be 0..65535")
            self.watchdog_ms = t
            w.trace.append({"event": "watchdog", "timeout_ms": t})
            self._touch()
            return {"ok": True, "watchdog_ms": t}

        if kind == "power":
            rail = payload.get("rail")
            on = bool(payload.get("on"))
            if rail == "logic":
                w.logic_5v = on
            elif rail == "servo":
                w.servo_5v = on
                for servo in (*w.legs.values(), w.tail):
                    servo.powered = on
            else:
                raise ValueError("rail must be logic|servo")
            w.power_on()
            self._touch()
            return {"logic_5v": w.logic_5v, "servo_5v": w.servo_5v, "mcu_on": w.mcu_on}

        if kind == "key":
            pin = payload.get("pin")
            if pin not in w.keys:
                raise ValueError("pin must be PA7|PA12")
            w.keys[pin] = bool(payload.get("pressed"))
            w.trace.append({"event": "key", "pin": pin, "pressed": w.keys[pin]})
            self._touch()
            return w.keys

        if kind == "touch":
            # Firmware only reacts to the touch sensor in normal (action) control mode.
            if self.control_mode != "action":
                w.trace.append({"event": "touch_ignored", "reason": f"control mode {self.control_mode}"})
                self._touch()
                return {
                    "touched": False,
                    "reason": f"control_{self.control_mode}",
                    "reply": None,
                    "reply_audio": None,
                }
            self.oled_text = None
            res = w.touch(now)
            self._touch()
            return res

        if self.control_mode == "estop":
            raise ValueError("Device is in ESTOP; call resume before issuing motion/display commands")

        if kind == "hear":
            self.control_mode = "action"
            self.oled_text = None
            res = w.hear(str(payload.get("text", "")), now)
            self._touch()
            return res

        if kind == "bluetooth":
            self.control_mode = "action"
            self.oled_text = None
            raw = str(payload.get("hex", "")).replace(" ", "")
            data = bytes.fromhex(raw)
            res = w.bluetooth(data)
            self._touch()
            return res

        if kind == "servo":
            angle = int(payload["angle"])
            if not 0 <= angle <= 180:
                raise ValueError("angle 0..180")
            channel = payload.get("channel")
            applied = w.set_angle(channel if channel == "tail" else int(channel), angle)
            self.control_mode = "direct"
            w.trace.append({"event": "manual_servo", "channel": channel, "angle": applied})
            self._touch()
            return {"channel": channel, "angle": applied, "deg": applied}

        if kind == "servos":
            req_angles = payload.get("angles") or {}
            duration_ms = int(payload.get("duration_ms", 200))
            merged = self._current_angles_dict()
            for name, val in req_angles.items():
                if name not in _SERVO_NAME_TO_CH:
                    raise ValueError(f"unknown servo {name!r}")
                merged[name] = int(val)
            s_rep = validate_pose(
                merged,
                current=self._current_angles_dict(),
                duration_ms=duration_ms,
                spec=self.spec,
                calibration=self.calibration,
            ).to_dict()
            clr = s_rep.get("min_clearance_mm") or {}
            s_rep["left_clearance_mm"] = clr.get("left")
            s_rep["right_clearance_mm"] = clr.get("right")
            safety = s_rep
            if not safety["ok"]:
                raise ValueError("Safety violation: " + "; ".join(safety["errors"]))
            for name, val in req_angles.items():
                ch = _SERVO_NAME_TO_CH[name]
                w.set_angle(ch, int(val))
            self.control_mode = "direct"
            w.trace.append({"event": "ai_servos", "angles": req_angles, "duration_ms": duration_ms})
            self._touch()
            return {
                "ok": True,
                "control_mode": self.control_mode,
                "angles": self._current_angles_dict(),
                "safety": safety,
            }

        if kind == "face":
            face = payload.get("face") if "face" in payload else payload.get("face_mode")
            cat = oled_render.face_catalog()
            by_mode = {int(c["mode"]): c["name"] for c in cat}
            by_name = {c["name"]: int(c["mode"]) for c in cat}
            if isinstance(face, int):
                fid = face
            else:
                key = str(face).strip().lower()
                if key.isdigit():
                    fid = int(key)
                elif key in _FACE_ALIASES:
                    fid = _FACE_ALIASES[key]
                elif str(face) in by_name:
                    fid = by_name[str(face)]
                elif ("Face_" + str(face).strip()) in by_name:
                    fid = by_name["Face_" + str(face).strip()]
                else:
                    raise ValueError(f"unknown face {face!r}")
            if fid not in by_mode:
                raise ValueError(f"face id not found: {fid}")
            w.face = by_mode[fid]
            self.oled_text = None
            w.trace.append({"event": "ai_face", "face": w.face, "face_id": fid})
            self._touch()
            return {"ok": True, "face": w.face, "face_id": fid}

        if kind == "oled_text":
            text = str(payload.get("text", ""))[:40]
            x = max(0, min(127, int(payload.get("x", 0))))
            y = max(0, min(63, int(payload.get("y", 24))))
            font_raw = payload.get("font") if "font" in payload else payload.get("font_size", 8)
            font = 6 if int(font_raw) == 6 else 8
            clear = bool(payload.get("clear", True))
            self.oled_text = {"text": text, "x": x, "y": y, "font": font, "clear": clear}
            w.trace.append({"event": "ai_oled_text", **self.oled_text})
            self._touch()
            return {"ok": True, "oled_text": self.oled_text}

        raise ValueError(f"unknown act kind {kind!r}")

    # ----- virtual flash --------------------------------------------------

    def virtual_flash(self, payload: dict) -> dict:
        patch = virtual_flash.Patch(
            poses=payload.get("poses") or {},
            lexicon=payload.get("lexicon"),
        )
        summary = virtual_flash.apply(patch)
        if payload.get("reload", True):
            self.reload_program()
            self.world.trace.append({"event": "virtual_flash", **summary})
        self._touch()
        return {**summary, "mcu_on": self.world.mcu_on}

    def reload_program(self) -> dict:
        """Drop the in-memory plant and read PetAction.c / lexicon again."""
        oled_render.bitmap.cache_clear()
        logic, servo = self.world.logic_5v, self.world.servo_5v
        self.world = World()
        self.world.logic_5v, self.world.servo_5v = logic, servo
        self.world.power_on()
        self.control_mode = "action"
        self.oled_text = None
        self.calibration = load_calibration()
        self.world.trace.append({"event": "reload"})
        self._touch()
        return {"reloaded": True}

    def replay(self) -> dict:
        import run_scenarios

        trace = run_scenarios.scenario_voice_and_bluetooth()
        trace += run_scenarios.scenario_servo_rail()
        failures = invariants.check(trace)
        out = ROOT / "sim" / "last_trace.json"
        out.write_text(json.dumps(trace, ensure_ascii=False, indent=2), encoding="utf-8")
        return {"ok": not failures, "failures": failures, "events": len(trace)}


class Handler(BaseHTTPRequestHandler):
    panel: Panel

    def log_message(self, *args):  # quiet
        pass

    def _send(self, payload, status=200, content_type="application/json"):
        body = payload if isinstance(payload, bytes) else _json_bytes(payload)
        self.send_response(status)
        self.send_header("Content-Type", content_type + "; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _read_json(self) -> dict:
        length = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(length) if length else b"{}"
        return json.loads(raw.decode("utf-8"))

    def do_GET(self):
        path = urlparse(self.path).path
        if path in ("/", "/index.html"):
            self._send(WEB.read_bytes(), content_type="text/html")
        elif path in ("/wiring", "/wiring.html"):
            if WIRING_WEB.is_file():
                self._send(WIRING_WEB.read_bytes(), content_type="text/html")
            else:
                self._send({"error": "wiring.html missing"}, status=404)
        elif path == "/wiring/plan":
            if WIRING_PLAN_PATH.is_file():
                self._send(WIRING_PLAN_PATH.read_bytes(), content_type="application/json")
            else:
                self._send({"error": "wiring_plan.json missing"}, status=404)
        elif path == "/wiring/expected":
            from wiring_check import all_expected_wires, expected_wire_count, load_plan

            qs = urlparse(self.path).query
            include_optional = "optional=1" in qs or "optional=true" in qs
            plan = load_plan()
            self._send(
                {
                    "ok": True,
                    "include_optional": include_optional,
                    "required_count": expected_wire_count(plan, required_only=True),
                    "wires": all_expected_wires(plan, include_optional=include_optional),
                }
            )
        elif path == "/state":
            self._send(self.panel.state())
        elif path == "/spec":
            self._send(self.panel.spec)
        elif path == "/calibration":
            self._send(self.panel.calibration)
        elif path == "/shell_mesh":
            if SHELL_MESH_PATH.is_file():
                self._send(SHELL_MESH_PATH.read_bytes(), content_type="application/json")
            else:
                self._send({"error": "shell_mesh.json not generated; run python hardware/step_mesh.py"}, status=404)
        elif path == "/tail_mesh":
            if TAIL_MESH_PATH.is_file():
                self._send(TAIL_MESH_PATH.read_bytes(), content_type="application/json")
            else:
                self._send({"error": "tail_mesh.json not generated; run python hardware/tail_mesh.py"}, status=404)
        elif path == "/cad":
            if CAD_PATH.is_file():
                self._send(CAD_PATH.read_bytes(), content_type="application/json")
            else:
                self._send({"error": "cad_shell.json not generated"}, status=404)
        elif path == "/voice/sounds":
            from voice.audio_assets import audio_budget, list_sounds
            from voice.su03t_project import LEXICON_PATH

            lex = json.loads(LEXICON_PATH.read_text(encoding="utf-8"))
            self._send({"ok": True, "sounds": list_sounds(), "budget": audio_budget(lex)})
        elif path.startswith("/voice/sounds/"):
            from voice.audio_assets import ALLOWED_EXT, SOUNDS_DIR, ensure_sounds_dir

            ensure_sounds_dir()
            name = unquote(path.rsplit("/", 1)[-1])
            safe = Path(name).name
            target = (SOUNDS_DIR / safe).resolve()
            if (
                target.parent != SOUNDS_DIR.resolve()
                or not target.is_file()
                or target.suffix.lower() not in ALLOWED_EXT
            ):
                self._send({"error": "sound not found"}, status=404)
            else:
                ctype = mimetypes.guess_type(str(target))[0] or "application/octet-stream"
                self._send(target.read_bytes(), content_type=ctype)
        elif path == "/voice/su03t/status":
            from voice.su03t_flash import list_serial_ports, list_su03t_firmwares
            from voice.su03t_project import LEXICON_PATH, OUT_DIR, validate_lexicon

            lex = json.loads(LEXICON_PATH.read_text(encoding="utf-8"))
            latest_json = OUT_DIR / "su03t_cleverdog_latest.json"
            binding_json = OUT_DIR / "audio_binding.json"
            self._send(
                {
                    "ok": True,
                    "firmwares": list_su03t_firmwares(),
                    "ports": list_serial_ports(),
                    "latest_export": str(latest_json) if latest_json.is_file() else None,
                    "audio_binding": str(binding_json) if binding_json.is_file() else None,
                    "validation": validate_lexicon(lex),
                }
            )
        elif path.startswith("/face/"):
            name = path.rsplit("/", 1)[-1].split("?")[0]
            try:
                self._send(
                    {
                        "name": name,
                        "png": oled_render.png_data_url(name),
                        "pixels": oled_render.bitmap(name),
                    }
                )
            except KeyError:
                self._send({"error": "unknown face"}, status=404)
        else:
            self._send({"error": "not found"}, status=404)

    def do_POST(self):
        try:
            path = urlparse(self.path).path
            payload = self._read_json()
            if path == "/act":
                self._send(self.panel.act(payload))
            elif path == "/wiring/check":
                from wiring_check import check_wiring

                wires = payload.get("wires") or []
                if not isinstance(wires, list):
                    raise ValueError("wires must be a list of [a,b] edges")
                self._send(check_wiring(wires))
            elif path == "/wiring/power_on":
                from wiring_power import power_on_report

                wires = payload.get("wires") or []
                if not isinstance(wires, list):
                    raise ValueError("wires must be a list of [a,b] edges")
                self._send(power_on_report(wires))
            elif path == "/calibration":
                self._send(self.panel.update_calibration(payload))
            elif path == "/virtual_flash":
                self._send(self.panel.virtual_flash(payload))
            elif path == "/reload":
                self._send(self.panel.reload_program())
            elif path == "/replay":
                self._send(self.panel.replay())
            elif path == "/oled":
                name = str(payload.get("name", ""))
                pixels = payload.get("pixels")
                oled_render.replace_bitmap(name, pixels)
                self.panel.world._merge_custom_extensions()
                self.panel._touch()
                self._send({"name": name, "bytes": 1024, "c": oled_render.format_c_array(name, pixels)})
            elif path == "/oled/create":
                name = str(payload.get("name", ""))
                pixels = payload.get("pixels")
                created = oled_render.create_face(name, pixels)
                self.panel.world._merge_custom_extensions()
                self.panel._touch()
                self._send({"ok": True, **created})
            elif path == "/oled/delete":
                name = str(payload.get("name", ""))
                deleted = oled_render.delete_face(name)
                self.panel.world._merge_custom_extensions()
                self.panel._touch()
                self._send({"ok": True, **deleted})
            elif path == "/voice/sounds/upload":
                from voice.audio_assets import save_uploaded_sound

                filename = str(payload.get("filename") or "")
                raw_b64 = payload.get("data_b64")
                if not filename or not raw_b64:
                    raise ValueError("filename and data_b64 are required")
                data = base64.b64decode(raw_b64)
                self._send(save_uploaded_sound(filename, data))
            elif path == "/voice/su03t/export":
                from voice.gen_firmware_table import generate_voice_map
                from voice.su03t_project import export_su03t_project

                exp = export_su03t_project(
                    enable_self_study=bool(payload.get("enable_self_study", False)),
                    volume=payload.get("volume"),
                    speed=payload.get("speed"),
                    sensitivity=str(payload.get("sensitivity", "middle")),
                )
                stm32 = generate_voice_map() if payload.get("sync_stm32", True) else None
                self._send({**exp, "stm32_voice_map": stm32})
            elif path == "/voice/su03t/flash":
                from voice.su03t_flash import launch_flash_tool, prepare_flash_plan

                bin_path = payload.get("bin_path") or None
                com_port = payload.get("com_port") or None
                if payload.get("launch", False):
                    if not bin_path:
                        raise ValueError("bin_path is required when launch=true")
                    self._send(launch_flash_tool(bin_path, com_port=com_port))
                else:
                    self._send(
                        prepare_flash_plan(
                            bin_path=bin_path,
                            com_port=com_port,
                            stage_tool=bool(payload.get("stage_tool", True)),
                        )
                    )
            else:
                self._send({"error": "not found"}, status=404)
        except (ValueError, KeyError, json.JSONDecodeError) as exc:
            self._send({"error": str(exc)}, status=400)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--host", default="127.0.0.1")
    args = parser.parse_args()
    Handler.panel = Panel()
    server = ThreadingHTTPServer((args.host, args.port), Handler)
    print(f"CleverDog panel: http://{args.host}:{args.port}")
    server.serve_forever()


if __name__ == "__main__":
    main()
