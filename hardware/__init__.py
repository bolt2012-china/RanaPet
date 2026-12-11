"""Machine-readable hardware digital twin specification, calibration, CAD & kinematics."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

HARDWARE_DIR = Path(__file__).resolve().parent
SPEC_PATH = HARDWARE_DIR / "spec.json"
CALIBRATION_PATH = HARDWARE_DIR / "calibration.json"
CAD_SHELL_PATH = HARDWARE_DIR / "cad_shell.json"


def load_spec() -> dict:
    return json.loads(SPEC_PATH.read_text(encoding="utf-8"))


def load_calibration() -> dict:
    return json.loads(CALIBRATION_PATH.read_text(encoding="utf-8"))


def save_calibration(doc: dict) -> dict:
    """Validate and persist servo trims and soft limits, keeping a one-time .bak."""
    spec = load_spec()
    valid_ids = {a["id"] for a in spec["actuators"]}
    servos = doc.get("servos")
    if not isinstance(servos, dict):
        raise ValueError("calibration.servos must be a dict")
    cleaned: dict[str, dict] = {}
    for sid in valid_ids:
        entry = servos.get(sid)
        if not isinstance(entry, dict):
            raise ValueError(f"missing calibration for actuator {sid}")
        trim = int(entry.get("trim_deg", 0))
        lo = int(entry.get("min_deg", 10))
        hi = int(entry.get("max_deg", 170))
        if not -30 <= trim <= 30:
            raise ValueError(f"{sid} trim_deg {trim} outside -30..30")
        if not (0 <= lo < hi <= 180):
            raise ValueError(f"{sid} limits [{lo}, {hi}] invalid (need 0 <= min < max <= 180)")
        cleaned[sid] = {"trim_deg": trim, "min_deg": lo, "max_deg": hi}
    out = {
        "schema_version": 1,
        "note": doc.get("note") or "Per-servo mechanical zero trim and soft limits (degrees).",
        "servos": cleaned,
    }
    bak = CALIBRATION_PATH.with_suffix(".json.bak")
    if CALIBRATION_PATH.exists() and not bak.exists():
        shutil.copy2(CALIBRATION_PATH, bak)
    CALIBRATION_PATH.write_text(
        json.dumps(out, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return out
