"""Kinematic model and mechanical safety checks for CleverDog.

Coordinate convention (in mm, body frame):
- +z points toward the dog's head (front)
- +y points upward
- +x points to the dog's right
- Logical leg angle: 90 deg = foot straight down (-y), 0 deg = foot swung
  forward (+z), 180 deg = foot swung backward (-z).
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

from hardware import load_calibration, load_spec

CHANNEL_TO_ID = {1: "fl", 2: "fr", 3: "rl", 4: "rr", 5: "tail", "tail": "tail"}
ID_TO_CHANNEL = {"fl": 1, "fr": 2, "rl": 3, "rr": 4, "tail": 5}


@dataclass
class SafetyReport:
    ok: bool
    clamped_angles: dict[str, int]
    physical_pwm_angles: dict[str, int]
    warnings: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    min_clearance_mm: dict[str, float] = field(default_factory=dict)
    recommended_duration_ms: int = 0

    def to_dict(self) -> dict:
        return {
            "ok": self.ok,
            "clamped_angles": self.clamped_angles,
            "physical_pwm_angles": self.physical_pwm_angles,
            "warnings": self.warnings,
            "errors": self.errors,
            "min_clearance_mm": self.min_clearance_mm,
            "recommended_duration_ms": self.recommended_duration_ms,
        }


def normalize_pose(raw: dict) -> dict[str, int]:
    """Accept keys like 'fl', '1', 1, 'tail', 5 -> canonical ids."""
    out: dict[str, int] = {}
    for key, value in raw.items():
        if key in ID_TO_CHANNEL:
            sid = str(key)
        elif isinstance(key, int) and key in CHANNEL_TO_ID:
            sid = CHANNEL_TO_ID[key]
        elif isinstance(key, str) and key.isdigit() and int(key) in CHANNEL_TO_ID:
            sid = CHANNEL_TO_ID[int(key)]
        else:
            raise ValueError(f"unknown actuator key: {key!r}")
        out[sid] = int(round(float(value)))
    return out


def leg_tip_yz(mount_y: float, mount_z: float, link_len: float, angle_deg: float) -> tuple[float, float]:
    """Foot tip (y, z) in mm. 90 deg -> (mount_y - L, mount_z); 0 deg -> (mount_y, mount_z + L)."""
    rad = math.radians(90.0 - angle_deg)
    y = mount_y - link_len * math.cos(rad)
    z = mount_z + link_len * math.sin(rad)
    return y, z


def validate_pose(
    target: dict,
    current: dict[str, int] | None = None,
    duration_ms: int = 0,
    spec: dict | None = None,
    calibration: dict | None = None,
    clamp: bool = False,
) -> SafetyReport:
    """Check soft limits, leg-to-leg clearance, and brownout slew duration."""
    spec = spec or load_spec()
    calibration = calibration or load_calibration()
    actuators = {a["id"]: a for a in spec["actuators"]}
    cal_servos = calibration["servos"]
    safety = spec["safety"]

    merged = dict(current or {aid: a["neutral_deg"] for aid, a in actuators.items()})
    requested = normalize_pose(target)

    warnings: list[str] = []
    errors: list[str] = []
    clamped: dict[str, int] = dict(merged)
    physical: dict[str, int] = {}

    for sid, angle in requested.items():
        lo = int(cal_servos[sid]["min_deg"])
        hi = int(cal_servos[sid]["max_deg"])
        if angle < lo or angle > hi:
            if clamp:
                new_val = max(lo, min(hi, angle))
                warnings.append(f"{sid} clamped from {angle} to {new_val} (soft limits {lo}..{hi})")
                angle = new_val
            else:
                errors.append(f"{sid} angle {angle} outside soft limits [{lo}, {hi}]")
        clamped[sid] = angle

    for sid, angle in clamped.items():
        trim = int(cal_servos[sid]["trim_deg"])
        phys = max(0, min(180, angle + trim))
        if actuators[sid]["mirrored_in_pwm"]:
            phys = 180 - phys
        physical[sid] = phys

    # Ipsilateral front/rear foot-tip collision check (left: fl vs rl, right: fr vs rr).
    min_clearance_cfg = float(safety["min_leg_tip_clearance_mm"])
    clearances: dict[str, float] = {}
    for side, front_id, rear_id in (("left", "fl", "rl"), ("right", "fr", "rr")):
        fa, ra = actuators[front_id], actuators[rear_id]
        fy, fz = leg_tip_yz(fa["mount_mm"]["y"], fa["mount_mm"]["z"], fa["link_length_mm"], clamped[front_id])
        ry, rz = leg_tip_yz(ra["mount_mm"]["y"], ra["mount_mm"]["z"], ra["link_length_mm"], clamped[rear_id])
        dist = round(math.hypot(fy - ry, fz - rz), 2)
        clearances[side] = dist
        if dist < min_clearance_cfg:
            errors.append(
                f"{side} leg interference: {front_id}={clamped[front_id]}deg and "
                f"{rear_id}={clamped[rear_id]}deg tip distance {dist}mm < {min_clearance_cfg}mm"
            )

    # Slew rate & simultaneous current-spike (brownout) guard.
    combined_delta = 0
    min_slew_ms = 0
    for sid, angle in requested.items():
        prev = int(merged.get(sid, actuators[sid]["neutral_deg"]))
        delta = abs(angle - prev)
        combined_delta += delta
        max_spd = float(actuators[sid]["max_speed_deg_per_sec"])
        min_slew_ms = max(min_slew_ms, int(math.ceil(delta / max_spd * 1000.0)))

    rec_duration = max(int(duration_ms), min_slew_ms)
    if combined_delta > int(safety["max_combined_step_deg_without_ramp"]):
        min_ramp = int(safety["min_ramp_ms_for_large_move"])
        if rec_duration < min_ramp:
            warnings.append(
                f"combined servo delta {combined_delta}deg exceeds brownout threshold; "
                f"ramping duration increased to {min_ramp}ms"
            )
            rec_duration = min_ramp

    return SafetyReport(
        ok=len(errors) == 0,
        clamped_angles=clamped,
        physical_pwm_angles=physical,
        warnings=warnings,
        errors=errors,
        min_clearance_mm=clearances,
        recommended_duration_ms=rec_duration,
    )
