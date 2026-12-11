"""Safety guardrails enforced in software before sending commands to hardware."""

from __future__ import annotations

from hardware import load_calibration, load_spec
from hardware.kinematics import SafetyReport, validate_pose


class SafetyError(ValueError):
    """Raised when a requested pose or sequence violates mechanical limits."""

    def __init__(self, report: SafetyReport):
        self.report = report
        super().__init__("; ".join(report.errors))


def check_pose(
    target: dict,
    current: dict[str, int] | None = None,
    duration_ms: int = 0,
    clamp: bool = False,
    allow_collision: bool = False,
    calibration: dict | None = None,
) -> SafetyReport:
    report = validate_pose(
        target=target,
        current=current,
        duration_ms=duration_ms,
        spec=load_spec(),
        calibration=calibration or load_calibration(),
        clamp=clamp,
    )
    if not report.ok:
        non_collision = [e for e in report.errors if "interference" not in e]
        if non_collision or not allow_collision:
            raise SafetyError(report)
    return report
