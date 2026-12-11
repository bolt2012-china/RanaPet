"""Binary AI-Bridge UART frame protocol (1:1 mirror of firmware/src/ai_protocol.c).

Frame layout:
    Request  (Host -> STM32): [0xAA][0x55][SEQ][CMD][LEN][PAYLOAD...][CRC8]
    Response (STM32 -> Host): [0x55][0xAA][SEQ][STATUS][LEN][PAYLOAD...][CRC8]

CRC8 covers [SEQ, CMD/STATUS, LEN, PAYLOAD...] using polynomial 0x07, init 0x00.
Notice 0xAA never collides with legacy SU-03T/JDY-23 single-byte commands (0x29..0x43).
"""

from __future__ import annotations

import struct
from dataclasses import dataclass
from enum import IntEnum

REQ_HDR = b"\xAA\x55"
RESP_HDR = b"\x55\xAA"
MAX_PAYLOAD = 48
PROTOCOL_VERSION = 1


class Cmd(IntEnum):
    PING = 0x01
    GET_STATE = 0x02
    EXEC_ACTION = 0x03
    SET_SERVOS = 0x04
    SET_FACE = 0x05
    OLED_TEXT = 0x06
    SET_CALIBRATION = 0x07
    WATCHDOG_CFG = 0x08
    ESTOP = 0x09
    RESUME = 0x0A


class Status(IntEnum):
    OK = 0x00
    ERR_CRC = 0x01
    ERR_CMD = 0x02
    ERR_ARG = 0x03
    ERR_ESTOP = 0x04
    ERR_LIMIT = 0x05


class ControlMode(IntEnum):
    ACTION = 0
    DIRECT = 1
    ESTOP = 2


@dataclass(frozen=True)
class Frame:
    is_response: bool
    seq: int
    code: int
    payload: bytes


def crc8(data: bytes) -> int:
    crc = 0
    for byte in data:
        crc ^= byte
        for _ in range(8):
            if crc & 0x80:
                crc = ((crc << 1) ^ 0x07) & 0xFF
            else:
                crc = (crc << 1) & 0xFF
    return crc


def encode_request(seq: int, cmd: int, payload: bytes = b"") -> bytes:
    if len(payload) > MAX_PAYLOAD:
        raise ValueError(f"payload too long ({len(payload)} > {MAX_PAYLOAD})")
    body = bytes([seq & 0xFF, int(cmd) & 0xFF, len(payload)]) + payload
    return REQ_HDR + body + bytes([crc8(body)])


def encode_response(seq: int, status: int, payload: bytes = b"") -> bytes:
    if len(payload) > MAX_PAYLOAD:
        raise ValueError(f"payload too long ({len(payload)} > {MAX_PAYLOAD})")
    body = bytes([seq & 0xFF, int(status) & 0xFF, len(payload)]) + payload
    return RESP_HDR + body + bytes([crc8(body)])


def decode_frame(raw: bytes, expect_response: bool | None = None) -> Frame:
    if len(raw) < 6:
        raise ValueError(f"frame too short: {len(raw)} bytes")
    hdr = raw[:2]
    if hdr == REQ_HDR:
        is_resp = False
    elif hdr == RESP_HDR:
        is_resp = True
    else:
        raise ValueError(f"invalid frame header: {hdr.hex()}")
    if expect_response is not None and is_resp != expect_response:
        raise ValueError("unexpected frame direction")
    seq, code, length = raw[2], raw[3], raw[4]
    expected_len = 5 + length + 1
    if len(raw) != expected_len:
        raise ValueError(f"frame length mismatch: got {len(raw)}, expected {expected_len}")
    payload = raw[5 : 5 + length]
    got_crc = raw[5 + length]
    calc_crc = crc8(raw[2 : 5 + length])
    if got_crc != calc_crc:
        raise ValueError(f"CRC mismatch: got 0x{got_crc:02X}, expected 0x{calc_crc:02X}")
    return Frame(is_response=is_resp, seq=seq, code=code, payload=payload)


# ----- Command payload encoders / decoders --------------------------------


def pack_set_servos(
    angles: dict[str, int],
    duration_ms: int = 0,
) -> bytes:
    """Payload: [mask, fl, fr, rl, rr, tail, duration_lo, duration_hi]."""
    order = ("fl", "fr", "rl", "rr", "tail")
    mask = 0
    vals = [90, 90, 90, 90, 90]
    for idx, name in enumerate(order):
        if name in angles:
            a = int(angles[name])
            if not 0 <= a <= 180:
                raise ValueError(f"{name} angle {a} out of 0..180")
            mask |= 1 << idx
            vals[idx] = a
    dur = max(0, min(65535, int(duration_ms)))
    return struct.pack("<BBBBBBH", mask, vals[0], vals[1], vals[2], vals[3], vals[4], dur)


def unpack_set_servos(payload: bytes) -> tuple[dict[str, int], int]:
    if len(payload) != 8:
        raise ValueError("SET_SERVOS payload must be 8 bytes")
    mask, a1, a2, a3, a4, a5, dur = struct.unpack("<BBBBBBH", payload)
    order = ("fl", "fr", "rl", "rr", "tail")
    raw_vals = (a1, a2, a3, a4, a5)
    angles = {order[i]: raw_vals[i] for i in range(5) if mask & (1 << i)}
    return angles, dur


def pack_oled_text(text: str, x: int = 0, y: int = 0, font_size: int = 8, clear: bool = True) -> bytes:
    """Payload: [x, y, font_size(6|8), clear(0|1), len, ascii_bytes...]."""
    encoded = text.encode("ascii", errors="replace")[: MAX_PAYLOAD - 5]
    if font_size not in (6, 8):
        raise ValueError("font_size must be 6 or 8")
    return struct.pack("<BBBBB", x & 0xFF, y & 0xFF, font_size, 1 if clear else 0, len(encoded)) + encoded


def unpack_oled_text(payload: bytes) -> dict:
    if len(payload) < 5:
        raise ValueError("OLED_TEXT payload too short")
    x, y, font_size, clear, length = struct.unpack("<BBBBB", payload[:5])
    if len(payload) != 5 + length:
        raise ValueError("OLED_TEXT length mismatch")
    return {
        "x": x,
        "y": y,
        "font_size": font_size,
        "clear": bool(clear),
        "text": payload[5:].decode("ascii", errors="replace"),
    }


def pack_calibration(cal_servos: dict[str, dict]) -> bytes:
    """Payload: 5x int8 trim, 5x uint8 min, 5x uint8 max (15 bytes)."""
    order = ("fl", "fr", "rl", "rr", "tail")
    trims = [int(cal_servos[k]["trim_deg"]) for k in order]
    mins = [int(cal_servos[k]["min_deg"]) for k in order]
    maxs = [int(cal_servos[k]["max_deg"]) for k in order]
    return struct.pack("<5b5B5B", *trims, *mins, *maxs)


def unpack_calibration(payload: bytes) -> dict[str, dict]:
    if len(payload) != 15:
        raise ValueError("SET_CALIBRATION payload must be 15 bytes")
    vals = struct.unpack("<5b5B5B", payload)
    order = ("fl", "fr", "rl", "rr", "tail")
    return {
        order[i]: {"trim_deg": vals[i], "min_deg": vals[5 + i], "max_deg": vals[10 + i]}
        for i in range(5)
    }


def pack_state(
    control_mode: int,
    action_mode: int,
    face_mode: int,
    angles: tuple[int, int, int, int, int],
    speed_delay: int,
    swing_delay: int,
    weiba: int,
    watchdog_rem_ms: int,
    uptime_ms: int,
) -> bytes:
    """18-byte binary telemetry state payload."""
    return struct.pack(
        "<BBBBBBBBHBBHI",
        control_mode & 0xFF,
        action_mode & 0xFF,
        face_mode & 0xFF,
        angles[0] & 0xFF,
        angles[1] & 0xFF,
        angles[2] & 0xFF,
        angles[3] & 0xFF,
        angles[4] & 0xFF,
        speed_delay & 0xFFFF,
        swing_delay & 0xFF,
        weiba & 0xFF,
        watchdog_rem_ms & 0xFFFF,
        uptime_ms & 0xFFFFFFFF,
    )


def unpack_state(payload: bytes) -> dict:
    if len(payload) != 18:
        raise ValueError(f"STATE payload must be 18 bytes, got {len(payload)}")
    (
        control_mode,
        action_mode,
        face_mode,
        a1,
        a2,
        a3,
        a4,
        a5,
        speed_delay,
        swing_delay,
        weiba,
        wd_rem,
        uptime_ms,
    ) = struct.unpack("<BBBBBBBBHBBHI", payload)
    mode_names = {0: "action", 1: "direct", 2: "estop"}
    return {
        "control_mode": mode_names.get(control_mode, str(control_mode)),
        "action_mode": action_mode,
        "face_mode": face_mode,
        "angles": {"fl": a1, "fr": a2, "rl": a3, "rr": a4, "tail": a5},
        "speed_delay": speed_delay,
        "swing_delay": swing_delay,
        "weiba": weiba,
        "watchdog_remaining_ms": wd_rem,
        "uptime_ms": uptime_ms,
    }
