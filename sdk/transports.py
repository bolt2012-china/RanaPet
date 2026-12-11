"""Pluggable transports: in-process Sim, HTTP live Sim panel, binary Loopback, Serial."""

from __future__ import annotations

import json
import sys
import time
import urllib.request
from abc import ABC, abstractmethod
from pathlib import Path

from hardware import load_calibration, load_spec, save_calibration
from hardware.kinematics import ID_TO_CHANNEL, normalize_pose
from sdk.protocol import (
    PROTOCOL_VERSION,
    Cmd,
    ControlMode,
    Status,
    decode_frame,
    encode_request,
    encode_response,
    pack_calibration,
    pack_oled_text,
    pack_set_servos,
    pack_state,
    unpack_calibration,
    unpack_oled_text,
    unpack_set_servos,
    unpack_state,
)

ROOT = Path(__file__).resolve().parents[1]


def _ensure_sim_import() -> None:
    sim_dir = str(ROOT / "sim")
    if sim_dir not in sys.path:
        sys.path.insert(0, sim_dir)


class Transport(ABC):
    backend_name: str = "abstract"

    @abstractmethod
    def ping(self) -> dict: ...

    @abstractmethod
    def get_state(self) -> dict: ...

    @abstractmethod
    def exec_action_byte(self, byte: int) -> dict: ...

    @abstractmethod
    def set_servos(self, angles: dict[str, int], duration_ms: int = 0) -> dict: ...

    @abstractmethod
    def set_face(self, face_mode: int) -> dict: ...

    @abstractmethod
    def oled_text(
        self, text: str, x: int = 0, y: int = 0, font_size: int = 8, clear: bool = True
    ) -> dict: ...

    @abstractmethod
    def set_calibration(self, cal_doc: dict) -> dict: ...

    @abstractmethod
    def set_watchdog(self, timeout_ms: int) -> dict: ...

    @abstractmethod
    def estop(self, release_pwm: bool = False) -> dict: ...

    @abstractmethod
    def resume(self) -> dict: ...

    def hear(self, phrase: str) -> dict:
        raise NotImplementedError("hear() is supported on simulation transports")

    def close(self) -> None:
        pass


class SimTransport(Transport):
    """In-process digital twin backed by sim/world.py."""

    backend_name = "sim"

    def __init__(self):
        _ensure_sim_import()
        from world import World

        self.world = World()
        self.world.power_on()
        self.started = time.monotonic()
        self.control_mode = "action"
        self.estopped = False
        self.pwm_released = False
        self.watchdog_ms = int(load_spec()["safety"]["default_watchdog_ms"])
        self.last_cmd_ts = time.monotonic()
        self.oled_overlay_text: dict | None = None
        self.calibration = load_calibration()
        self._face_by_mode = {
            f["mode"]: f["name"] for f in load_spec()["oled"]["faces"]
        }
        self._mode_by_face = {v: k for k, v in self._face_by_mode.items()}

    def _current_angles(self) -> dict[str, int]:
        return {
            "fl": int(self.world.legs[1].angle),
            "fr": int(self.world.legs[2].angle),
            "rl": int(self.world.legs[3].angle),
            "rr": int(self.world.legs[4].angle),
            "tail": int(self.world.tail.angle),
        }

    def ping(self) -> dict:
        return {
            "ok": True,
            "backend": self.backend_name,
            "protocol_version": PROTOCOL_VERSION,
            "capabilities": ["action", "direct_servo", "oled_text", "calibration", "watchdog", "estop"],
        }

    def get_state(self) -> dict:
        w = self.world
        elapsed = int((time.monotonic() - self.started) * 1000)
        since_cmd = int((time.monotonic() - self.last_cmd_ts) * 1000)
        wd_rem = max(0, self.watchdog_ms - since_cmd) if self.watchdog_ms > 0 else 0
        return {
            "backend": self.backend_name,
            "mcu_on": w.mcu_on,
            "logic_5v": w.logic_5v,
            "servo_5v": w.servo_5v and not self.pwm_released,
            "control_mode": "estop" if self.estopped else self.control_mode,
            "action_mode": w.sign,
            "face": w.face,
            "face_mode": self._mode_by_face.get(w.face, 0),
            "oled_text": self.oled_overlay_text,
            "awake": w.voice.awake,
            "angles": self._current_angles(),
            "watchdog_ms": self.watchdog_ms,
            "watchdog_remaining_ms": wd_rem,
            "uptime_ms": elapsed,
            "calibration": self.calibration["servos"],
        }

    def exec_action_byte(self, byte: int) -> dict:
        if self.estopped:
            raise RuntimeError("Robot is in ESTOP state; call resume() first")
        self.last_cmd_ts = time.monotonic()
        self.control_mode = "action"
        self.oled_overlay_text = None
        res = self.world.bluetooth(bytes([byte & 0xFF]))
        return {"ok": True, "result": res, "state": self.get_state()}

    def set_servos(self, angles: dict[str, int], duration_ms: int = 0) -> dict:
        if self.estopped:
            raise RuntimeError("Robot is in ESTOP state; call resume() first")
        self.last_cmd_ts = time.monotonic()
        self.control_mode = "direct"
        norm = normalize_pose(angles)
        for sid, angle in norm.items():
            ch = "tail" if sid == "tail" else ID_TO_CHANNEL[sid]
            self.world.set_angle(ch, angle)
        self.world.trace.append(
            {"event": "direct_servos", "angles": norm, "duration_ms": int(duration_ms)}
        )
        return {"ok": True, "duration_ms": int(duration_ms), "state": self.get_state()}

    def set_face(self, face_mode: int) -> dict:
        if face_mode not in self._face_by_mode:
            raise ValueError(f"unknown face_mode: {face_mode}")
        self.last_cmd_ts = time.monotonic()
        self.world.face = self._face_by_mode[face_mode]
        self.oled_overlay_text = None
        self.world.trace.append({"event": "set_face", "face": self.world.face, "face_mode": face_mode})
        return {"ok": True, "face": self.world.face, "state": self.get_state()}

    def oled_text(
        self, text: str, x: int = 0, y: int = 0, font_size: int = 8, clear: bool = True
    ) -> dict:
        self.last_cmd_ts = time.monotonic()
        self.oled_overlay_text = {
            "text": text,
            "x": x,
            "y": y,
            "font_size": font_size,
            "clear": clear,
        }
        self.world.trace.append({"event": "oled_text", **self.oled_overlay_text})
        return {"ok": True, "oled_text": self.oled_overlay_text, "state": self.get_state()}

    def set_calibration(self, cal_doc: dict) -> dict:
        saved = save_calibration(cal_doc)
        self.calibration = saved
        return {"ok": True, "calibration": saved}

    def set_watchdog(self, timeout_ms: int) -> dict:
        self.watchdog_ms = max(0, min(65535, int(timeout_ms)))
        self.last_cmd_ts = time.monotonic()
        return {"ok": True, "watchdog_ms": self.watchdog_ms}

    def estop(self, release_pwm: bool = False) -> dict:
        self.estopped = True
        self.control_mode = "estop"
        self.pwm_released = bool(release_pwm)
        self.oled_overlay_text = {"text": "ESTOP", "x": 36, "y": 24, "font_size": 8, "clear": True}
        self.world.trace.append({"event": "estop", "release_pwm": self.pwm_released})
        return {"ok": True, "state": self.get_state()}

    def resume(self) -> dict:
        self.estopped = False
        self.pwm_released = False
        self.control_mode = "action"
        self.oled_overlay_text = None
        self.last_cmd_ts = time.monotonic()
        self.world.trace.append({"event": "resume"})
        return {"ok": True, "state": self.get_state()}

    def hear(self, phrase: str) -> dict:
        if self.estopped:
            raise RuntimeError("Robot is in ESTOP state; call resume() first")
        now = time.monotonic() - self.started
        res = self.world.hear(phrase, now)
        return {"ok": True, "result": res, "state": self.get_state()}


class HttpSimTransport(Transport):
    """Talks to a running sim/server.py so AI actions animate live in the browser."""

    backend_name = "http"

    def __init__(self, base_url: str = "http://127.0.0.1:8765", timeout: float = 5.0):
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout

    def _req(self, path: str, payload: dict | None = None) -> dict:
        url = self.base_url + path
        if payload is None:
            req = urllib.request.Request(url, method="GET")
        else:
            req = urllib.request.Request(
                url,
                data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            body = exc.read().decode("utf-8", errors="replace")
            try:
                msg = json.loads(body).get("error", body)
            except Exception:
                msg = body
            raise RuntimeError(f"HTTP {exc.code}: {msg}") from exc

    def ping(self) -> dict:
        st = self._req("/state")
        return {
            "ok": True,
            "backend": self.backend_name,
            "url": self.base_url,
            "mcu_on": st.get("mcu_on", True),
        }

    def get_state(self) -> dict:
        raw = self._req("/state")
        angles = {
            "fl": raw["legs"][0]["angle"],
            "fr": raw["legs"][1]["angle"],
            "rl": raw["legs"][2]["angle"],
            "rr": raw["legs"][3]["angle"],
            "tail": raw["tail"]["angle"],
        }
        return {
            "backend": self.backend_name,
            "mcu_on": raw["mcu_on"],
            "logic_5v": raw["logic_5v"],
            "servo_5v": raw["servo_5v"],
            "control_mode": raw.get("control_mode", "action"),
            "action_mode": raw["sign"],
            "face": raw["face"],
            "oled_text": raw.get("oled_text"),
            "awake": raw["awake"],
            "angles": angles,
            "calibration": raw.get("calibration", load_calibration()["servos"]),
        }

    def exec_action_byte(self, byte: int) -> dict:
        res = self._req("/act", {"kind": "bluetooth", "hex": f"{byte:02X}"})
        return {"ok": True, "result": res, "state": self.get_state()}

    def set_servos(self, angles: dict[str, int], duration_ms: int = 0) -> dict:
        res = self._req(
            "/act",
            {"kind": "servos", "angles": normalize_pose(angles), "duration_ms": int(duration_ms)},
        )
        return {"ok": True, "result": res, "state": self.get_state()}

    def set_face(self, face_mode: int) -> dict:
        res = self._req("/act", {"kind": "face", "face_mode": int(face_mode)})
        return {"ok": True, "result": res, "state": self.get_state()}

    def oled_text(
        self, text: str, x: int = 0, y: int = 0, font_size: int = 8, clear: bool = True
    ) -> dict:
        res = self._req(
            "/act",
            {"kind": "oled_text", "text": text, "x": x, "y": y, "font_size": font_size, "clear": clear},
        )
        return {"ok": True, "result": res, "state": self.get_state()}

    def set_calibration(self, cal_doc: dict) -> dict:
        res = self._req("/calibration", cal_doc)
        return {"ok": True, "calibration": res}

    def set_watchdog(self, timeout_ms: int) -> dict:
        return self._req("/act", {"kind": "watchdog", "timeout_ms": int(timeout_ms)})

    def estop(self, release_pwm: bool = False) -> dict:
        res = self._req("/act", {"kind": "estop", "release_pwm": bool(release_pwm)})
        return {"ok": True, "result": res, "state": self.get_state()}

    def resume(self) -> dict:
        res = self._req("/act", {"kind": "resume"})
        return {"ok": True, "result": res, "state": self.get_state()}

    def hear(self, phrase: str) -> dict:
        res = self._req("/act", {"kind": "hear", "text": phrase})
        return {"ok": True, "result": res, "state": self.get_state()}


class _FirmwareLoopbackDevice:
    """Exact byte-level Python mirror of firmware/src/ai_protocol.c for testing."""

    def __init__(self):
        self.control_mode = ControlMode.ACTION
        self.action_mode = 0
        self.face_mode = 0
        self.angles = {"fl": 20, "fr": 20, "rl": 160, "rr": 160, "tail": 90}
        self.speed_delay = 200
        self.swing_delay = 6
        self.weiba = 0
        self.watchdog_ms = 5000
        self.last_rx_ms = 0
        self.uptime_ms = 0
        self.pwm_released = False
        self.oled_text_state: dict | None = None
        self.calibration = load_calibration()["servos"]
        self._cmd_map = {
            int(c["byte"], 16): (c["action_mode"], c["face_mode"])
            for c in load_spec()["legacy_single_byte_commands"]
        }

    def tick(self, delta_ms: int) -> None:
        self.uptime_ms += int(delta_ms)
        if (
            self.control_mode == ControlMode.DIRECT
            and self.watchdog_ms > 0
            and (self.uptime_ms - self.last_rx_ms) >= self.watchdog_ms
        ):
            self.angles = {"fl": 90, "fr": 90, "rl": 90, "rr": 90, "tail": 90}
            self.control_mode = ControlMode.ACTION
            self.action_mode = 2
            self.face_mode = 5

    def handle_frame(self, raw: bytes) -> bytes:
        try:
            frame = decode_frame(raw, expect_response=False)
        except ValueError:
            return encode_response(0, Status.ERR_CRC)

        self.last_rx_ms = self.uptime_ms
        cmd = frame.code
        seq = frame.seq
        p = frame.payload

        if cmd == Cmd.PING:
            return encode_response(seq, Status.OK, bytes([PROTOCOL_VERSION, 0x3F]))
        if cmd == Cmd.GET_STATE:
            rem = (
                max(0, self.watchdog_ms - (self.uptime_ms - self.last_rx_ms))
                if self.watchdog_ms > 0
                else 0
            )
            payload = pack_state(
                int(self.control_mode),
                self.action_mode,
                self.face_mode,
                (
                    self.angles["fl"],
                    self.angles["fr"],
                    self.angles["rl"],
                    self.angles["rr"],
                    self.angles["tail"],
                ),
                self.speed_delay,
                self.swing_delay,
                self.weiba,
                rem,
                self.uptime_ms,
            )
            return encode_response(seq, Status.OK, payload)
        if cmd == Cmd.ESTOP:
            self.control_mode = ControlMode.ESTOP
            self.pwm_released = bool(p and p[0])
            self.oled_text_state = {"text": "ESTOP", "x": 36, "y": 24, "font_size": 8, "clear": True}
            return encode_response(seq, Status.OK)
        if cmd == Cmd.RESUME:
            self.control_mode = ControlMode.ACTION
            self.pwm_released = False
            self.oled_text_state = None
            return encode_response(seq, Status.OK)
        if cmd == Cmd.WATCHDOG_CFG:
            if len(p) != 2:
                return encode_response(seq, Status.ERR_ARG)
            self.watchdog_ms = p[0] | (p[1] << 8)
            return encode_response(seq, Status.OK)
        if cmd == Cmd.SET_CALIBRATION:
            try:
                self.calibration = unpack_calibration(p)
            except ValueError:
                return encode_response(seq, Status.ERR_ARG)
            return encode_response(seq, Status.OK)

        if self.control_mode == ControlMode.ESTOP:
            return encode_response(seq, Status.ERR_ESTOP)

        if cmd == Cmd.EXEC_ACTION:
            if len(p) != 1 or p[0] not in self._cmd_map:
                return encode_response(seq, Status.ERR_ARG)
            mode, fmode = self._cmd_map[p[0]]
            if mode is not None:
                self.action_mode = mode
            if fmode is not None:
                self.face_mode = fmode
            self.control_mode = ControlMode.ACTION
            return encode_response(seq, Status.OK)
        if cmd == Cmd.SET_SERVOS:
            try:
                angles, _dur = unpack_set_servos(p)
            except ValueError:
                return encode_response(seq, Status.ERR_ARG)
            for k, val in angles.items():
                lo = self.calibration[k]["min_deg"]
                hi = self.calibration[k]["max_deg"]
                if not lo <= val <= hi:
                    return encode_response(seq, Status.ERR_LIMIT)
            for k, val in angles.items():
                self.angles[k] = val
            self.control_mode = ControlMode.DIRECT
            return encode_response(seq, Status.OK)
        if cmd == Cmd.SET_FACE:
            if len(p) != 1 or p[0] > 6:
                return encode_response(seq, Status.ERR_ARG)
            self.face_mode = p[0]
            self.oled_text_state = None
            return encode_response(seq, Status.OK)
        if cmd == Cmd.OLED_TEXT:
            try:
                self.oled_text_state = unpack_oled_text(p)
            except ValueError:
                return encode_response(seq, Status.ERR_ARG)
            return encode_response(seq, Status.OK)
        return encode_response(seq, Status.ERR_CMD)


class FramedTransportBase(Transport):
    """Shared binary protocol client for LoopbackTransport and SerialTransport."""

    def __init__(self):
        self._seq = 0
        self._face_by_mode = {
            f["mode"]: f["name"] for f in load_spec()["oled"]["faces"]
        }

    @abstractmethod
    def _exchange_bytes(self, frame: bytes) -> bytes: ...

    def _call(self, cmd: Cmd, payload: bytes = b"") -> bytes:
        self._seq = (self._seq + 1) & 0xFF
        req = encode_request(self._seq, cmd, payload)
        resp_raw = self._exchange_bytes(req)
        resp = decode_frame(resp_raw, expect_response=True)
        if resp.seq != self._seq:
            raise RuntimeError(f"sequence mismatch: expected {self._seq}, got {resp.seq}")
        if resp.code != Status.OK:
            raise RuntimeError(f"firmware returned status {Status(resp.code).name} (0x{resp.code:02X})")
        return resp.payload

    def ping(self) -> dict:
        p = self._call(Cmd.PING)
        return {
            "ok": True,
            "backend": self.backend_name,
            "protocol_version": p[0] if len(p) >= 1 else 0,
            "capabilities_mask": p[1] if len(p) >= 2 else 0,
        }

    def get_state(self) -> dict:
        st = unpack_state(self._call(Cmd.GET_STATE))
        st["backend"] = self.backend_name
        st["face"] = self._face_by_mode.get(st["face_mode"], f"Face_{st['face_mode']}")
        return st

    def exec_action_byte(self, byte: int) -> dict:
        self._call(Cmd.EXEC_ACTION, bytes([byte & 0xFF]))
        return {"ok": True, "state": self.get_state()}

    def set_servos(self, angles: dict[str, int], duration_ms: int = 0) -> dict:
        self._call(Cmd.SET_SERVOS, pack_set_servos(normalize_pose(angles), duration_ms))
        return {"ok": True, "duration_ms": int(duration_ms), "state": self.get_state()}

    def set_face(self, face_mode: int) -> dict:
        self._call(Cmd.SET_FACE, bytes([int(face_mode) & 0xFF]))
        return {"ok": True, "state": self.get_state()}

    def oled_text(
        self, text: str, x: int = 0, y: int = 0, font_size: int = 8, clear: bool = True
    ) -> dict:
        self._call(Cmd.OLED_TEXT, pack_oled_text(text, x, y, font_size, clear))
        return {"ok": True, "text": text}

    def set_calibration(self, cal_doc: dict) -> dict:
        saved = save_calibration(cal_doc)
        self._call(Cmd.SET_CALIBRATION, pack_calibration(saved["servos"]))
        return {"ok": True, "calibration": saved}

    def set_watchdog(self, timeout_ms: int) -> dict:
        t = max(0, min(65535, int(timeout_ms)))
        self._call(Cmd.WATCHDOG_CFG, bytes([t & 0xFF, (t >> 8) & 0xFF]))
        return {"ok": True, "watchdog_ms": t}

    def estop(self, release_pwm: bool = False) -> dict:
        self._call(Cmd.ESTOP, bytes([1 if release_pwm else 0]))
        return {"ok": True, "state": self.get_state()}

    def resume(self) -> dict:
        self._call(Cmd.RESUME)
        return {"ok": True, "state": self.get_state()}


class LoopbackTransport(FramedTransportBase):
    """In-memory binary frame loopback transport for testing the AI-bridge protocol."""

    backend_name = "loopback"

    def __init__(self):
        super().__init__()
        self.device = _FirmwareLoopbackDevice()

    def _exchange_bytes(self, frame: bytes) -> bytes:
        return self.device.handle_frame(frame)


class SerialTransport(FramedTransportBase):
    """Physical STM32 USART3 / JDY-23 / USB-TTL link at 115200 baud."""

    backend_name = "serial"

    def __init__(self, port: str, baud: int = 115200, timeout: float = 1.0, legacy_only: bool = False):
        super().__init__()
        try:
            import serial  # type: ignore
        except ImportError as exc:
            raise RuntimeError(
                "pyserial is required for physical serial control: pip install pyserial"
            ) from exc
        self.port_name = port
        self.baud = baud
        self.legacy_only = legacy_only
        self._ser = serial.Serial(port, baudrate=baud, timeout=timeout)

    def _exchange_bytes(self, frame: bytes) -> bytes:
        self._ser.reset_input_buffer()
        self._ser.write(frame)
        self._ser.flush()
        # Synchronize on 0x55 0xAA response header.
        deadline = time.monotonic() + (self._ser.timeout or 1.0)
        state = 0
        while time.monotonic() < deadline:
            b = self._ser.read(1)
            if not b:
                continue
            val = b[0]
            if state == 0 and val == 0x55:
                state = 1
            elif state == 1:
                if val == 0xAA:
                    hdr_rest = self._ser.read(3)
                    if len(hdr_rest) < 3:
                        raise TimeoutError("incomplete response header from STM32")
                    length = hdr_rest[2]
                    tail = self._ser.read(length + 1)
                    if len(tail) < length + 1:
                        raise TimeoutError("incomplete response payload from STM32")
                    return b"\x55\xAA" + hdr_rest + tail
                state = 1 if val == 0x55 else 0
        raise TimeoutError(f"no AI-bridge response on {self.port_name} @ {self.baud}")

    def exec_action_byte(self, byte: int) -> dict:
        if self.legacy_only:
            self._ser.write(bytes([byte & 0xFF]))
            self._ser.flush()
            return {"ok": True, "legacy_byte": f"0x{byte:02X}"}
        return super().exec_action_byte(byte)

    def close(self) -> None:
        if self._ser and self._ser.is_open:
            self._ser.close()
