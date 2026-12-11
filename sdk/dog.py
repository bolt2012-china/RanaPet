"""High-level CleverDog SDK shared by scripts, tests, and the AI MCP server."""

from __future__ import annotations

import subprocess
import sys
import time
from pathlib import Path

from hardware import load_calibration, load_spec
from hardware.kinematics import SafetyReport, normalize_pose
from sdk.safety import check_pose
from sdk.transports import (
    HttpSimTransport,
    LoopbackTransport,
    SerialTransport,
    SimTransport,
    Transport,
)

ROOT = Path(__file__).resolve().parents[1]


class CleverDog:
    """Unified AI & engineering interface for CleverDog (sim or real hardware)."""

    def __init__(self, transport: Transport):
        self.transport = transport
        self.spec = load_spec()
        self._build_lookup_tables()

    def _build_lookup_tables(self) -> None:
        self._cmd_by_phrase: dict[str, int] = {}
        self._cmd_by_action: dict[str, int] = {
            "sleep": 0x29,
            "relaxed_getdown": 0x29,
            "sit": 0x30,
            "stand": 0x31,
            "upright": 0x31,
            "lie_down": 0x32,
            "getdown": 0x32,
            "forward": 0x33,
            "advance": 0x33,
            "back": 0x34,
            "left": 0x35,
            "turn_left": 0x35,
            "right": 0x36,
            "turn_right": 0x36,
            "swing": 0x37,
            "speed": 0x38,
            "swing_speed": 0x39,
            "wag_tail": 0x40,
            "jump_up": 0x41,
            "jump_down": 0x42,
            "hello": 0x43,
        }
        for item in self.spec["legacy_single_byte_commands"]:
            b = int(item["byte"], 16)
            self._cmd_by_phrase[item["phrase"]] = b
            if item.get("action"):
                self._cmd_by_action[item["action"]] = b
        self._face_by_name = {f["name"]: f["mode"] for f in self.spec["oled"]["faces"]}
        self._face_by_label = {f["label"]: f["mode"] for f in self.spec["oled"]["faces"]}
        for short, mode in (
            ("sleep", 0),
            ("stare", 1),
            ("happy", 2),
            ("mania", 3),
            ("very_happy", 4),
            ("eyes", 5),
            ("hello", 6),
        ):
            self._face_by_name[short] = mode

    @classmethod
    def connect(
        cls,
        backend: str = "sim",
        *,
        url: str = "http://127.0.0.1:8765",
        base_url: str | None = None,
        port: str = "",
        baud: int = 115200,
        legacy_only: bool = False,
    ) -> "CleverDog":
        b = backend.lower().strip()
        if b == "sim":
            return cls(SimTransport())
        if b == "http":
            return cls(HttpSimTransport(base_url=base_url or url))
        if b == "loopback":
            return cls(LoopbackTransport())
        if b == "serial":
            if not port:
                raise ValueError("serial backend requires port (e.g. COM5)")
            return cls(SerialTransport(port=port, baud=baud, legacy_only=legacy_only))
        raise ValueError(f"unknown backend {backend!r}; choose sim|http|loopback|serial")

    # ----- Introspection --------------------------------------------------

    def ping(self) -> dict:
        return self.transport.ping()

    def get_spec(self) -> dict:
        return load_spec()

    def get_calibration(self) -> dict:
        return load_calibration()

    def get_state(self) -> dict:
        return self.transport.get_state()

    def list_actions(self) -> list[dict]:
        return list(self.spec["legacy_single_byte_commands"])

    def list_faces(self) -> list[dict]:
        return list(self.spec["oled"]["faces"])

    # ----- Safety check ---------------------------------------------------

    def check_pose(
        self,
        angles: dict,
        duration_ms: int = 0,
        clamp: bool = False,
        allow_collision: bool = False,
    ) -> SafetyReport:
        current = self.get_state().get("angles")
        return check_pose(
            target=angles,
            current=current,
            duration_ms=duration_ms,
            clamp=clamp,
            allow_collision=allow_collision,
            calibration=load_calibration(),
        )

    # ----- Real-time control ----------------------------------------------

    def resolve_action_byte(self, action: str | int) -> int:
        if isinstance(action, int):
            return action
        s = action.strip()
        if s in self._cmd_by_phrase:
            return self._cmd_by_phrase[s]
        if s in self._cmd_by_action:
            return self._cmd_by_action[s]
        if s.lower().startswith("0x"):
            return int(s, 16)
        if len(s) == 2 and all(c in "0123456789abcdefABCDEF" for c in s):
            return int(s, 16)
        if len(s) == 1 and s.isascii():
            return ord(s)
        raise ValueError(f"unknown action/command: {action!r}")

    def execute_action(self, action: str | int) -> dict:
        byte = self.resolve_action_byte(action)
        return self.transport.exec_action_byte(byte)

    def hear(self, phrase: str) -> dict:
        return self.transport.hear(phrase)

    def set_servos(
        self,
        angles: dict,
        duration_ms: int = 200,
        *,
        clamp: bool = False,
        allow_collision: bool = False,
        dry_run: bool = False,
    ) -> dict:
        report = self.check_pose(
            angles=angles,
            duration_ms=duration_ms,
            clamp=clamp,
            allow_collision=allow_collision,
        )
        if dry_run:
            return {"ok": True, "dry_run": True, "safety": report.to_dict()}
        req_keys = set(normalize_pose(angles).keys())
        target = {k: report.clamped_angles[k] for k in req_keys}
        res = self.transport.set_servos(target, duration_ms=report.recommended_duration_ms)
        return {**res, "safety": report.to_dict()}

    def play_sequence(
        self,
        keyframes: list[dict],
        *,
        clamp: bool = False,
        allow_collision: bool = False,
        dry_run: bool = False,
        realtime_sleep: bool = False,
    ) -> dict:
        """Execute a sequence of keyframes: [{angles, duration_ms?, hold_ms?, face?, oled_text?}]."""
        if not keyframes:
            raise ValueError("keyframes must be non-empty")
        sim_pose = dict(self.get_state().get("angles") or {"fl": 90, "fr": 90, "rl": 90, "rr": 90, "tail": 90})
        reports = []
        # Sim-Gate: validate EVERY keyframe before moving a single servo.
        for idx, kf in enumerate(keyframes):
            angles = kf.get("angles") or {}
            dur = int(kf.get("duration_ms", 200))
            if angles:
                rep = check_pose(
                    target=angles,
                    current=sim_pose,
                    duration_ms=dur,
                    clamp=clamp,
                    allow_collision=allow_collision,
                    calibration=load_calibration(),
                )
                sim_pose = dict(rep.clamped_angles)
                reports.append({"step": idx, "safety": rep.to_dict()})
            else:
                reports.append({"step": idx, "safety": None})

        if dry_run:
            return {"ok": True, "dry_run": True, "steps": len(keyframes), "reports": reports}

        executed = []
        for idx, kf in enumerate(keyframes):
            if kf.get("face") is not None:
                self.set_face(kf["face"])
            if kf.get("oled_text"):
                txt = kf["oled_text"]
                if isinstance(txt, str):
                    self.draw_oled_text(txt)
                else:
                    self.draw_oled_text(**txt)
            angles = kf.get("angles") or {}
            if angles:
                rep = reports[idx]["safety"]
                req_keys = set(normalize_pose(angles).keys())
                target = {k: rep["clamped_angles"][k] for k in req_keys}
                dur = rep["recommended_duration_ms"]
                self.transport.set_servos(target, duration_ms=dur)
                if realtime_sleep and dur > 0:
                    time.sleep(dur / 1000.0)
            hold_ms = int(kf.get("hold_ms", 0))
            if realtime_sleep and hold_ms > 0:
                time.sleep(hold_ms / 1000.0)
            executed.append(idx)
        return {"ok": True, "executed_steps": len(executed), "reports": reports, "state": self.get_state()}

    def set_face(self, face: str | int) -> dict:
        if isinstance(face, int):
            mode = face
        elif face in self._face_by_name:
            mode = self._face_by_name[face]
        elif face in self._face_by_label:
            mode = self._face_by_label[face]
        else:
            raise ValueError(f"unknown face: {face!r}")
        return self.transport.set_face(mode)

    def draw_oled_text(
        self, text: str, x: int = 0, y: int = 0, font_size: int = 8, clear: bool = True
    ) -> dict:
        return self.transport.oled_text(text=text, x=x, y=y, font_size=font_size, clear=clear)

    def set_calibration(self, servos: dict[str, dict], note: str | None = None) -> dict:
        current = load_calibration()
        merged = dict(current["servos"])
        for sid, entry in servos.items():
            if sid not in merged:
                raise ValueError(f"unknown servo id: {sid}")
            merged[sid] = {**merged[sid], **entry}
        doc = {"servos": merged, "note": note or current.get("note", "")}
        return self.transport.set_calibration(doc)

    def set_watchdog(self, timeout_ms: int) -> dict:
        return self.transport.set_watchdog(timeout_ms)

    def emergency_stop(self, release_pwm: bool = False) -> dict:
        return self.transport.estop(release_pwm=release_pwm)

    def resume(self) -> dict:
        return self.transport.resume()

    # ----- Dev / Sim-to-Real Pipeline -------------------------------------

    @staticmethod
    def run_sim_verification() -> dict:
        proc = subprocess.run(
            [sys.executable, str(ROOT / "sim" / "run_scenarios.py")],
            cwd=str(ROOT),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=60,
        )
        return {
            "ok": proc.returncode == 0,
            "returncode": proc.returncode,
            "stdout": proc.stdout.strip(),
            "stderr": proc.stderr.strip(),
        }

    @staticmethod
    def build_firmware(env: str = "genericSTM32F103C8") -> dict:
        proc = subprocess.run(
            ["pio", "run", "-e", env],
            cwd=str(ROOT / "firmware"),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=180,
        )
        tail = "\n".join(proc.stdout.splitlines()[-15:])
        return {
            "ok": proc.returncode == 0,
            "env": env,
            "returncode": proc.returncode,
            "summary": tail,
            "stderr": proc.stderr.strip()[-1000:],
        }

    def close(self) -> None:
        self.transport.close()
