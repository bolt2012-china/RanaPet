"""Observational invariants: what a real flash of the official sources must reproduce."""

from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LEXICON = ROOT / "voice" / "lexicon.json"


def _lexicon() -> list[dict]:
    return json.loads(LEXICON.read_text(encoding="utf-8"))["items"]


def _byte_of(item: dict) -> int | None:
    serial = item.get("serial")
    return None if not serial else ord(str(serial)[0])


def check(trace: list[dict]) -> list[str]:
    """Return human-readable invariant failures (empty means aligned)."""
    failures: list[str] = []
    items = _lexicon()

    if not trace or trace[0].get("event") != "boot":
        return ["trace does not start with boot"]

    wake = next((i for i in items if i.get("kind") == "wake"), None)
    if wake is None:
        failures.append("lexicon has no wake item")
    else:
        heard = {wake["phrases"][0], *wake.get("sim_phrases", [])}
        voice = [e for e in trace if e.get("event") in ("voice", "uart1") and e.get("text") in heard]
        if not voice:
            failures.append(f"trace never speaks wake phrase {wake['phrases'][0]}")
        else:
            first = voice[0]
            if first.get("reply") != wake.get("reply"):
                failures.append("wake reply mismatch")
            if first.get("awake") is not True and first.get("event") == "voice":
                failures.append("wake did not set awake=true")
            if first.get("byte") != _byte_of(wake):
                failures.append("wake UART byte does not match the lexicon wake serial")

    for event in [e for e in trace if e.get("event") == "uart1"]:
        # Several items may share one byte (e.g. wake / 站立 / 拉娜 all send '1');
        # the event must match at least one of them, including its reply.
        candidates = [i for i in items if _byte_of(i) == event["byte"]]
        if not candidates:
            failures.append(f"uart1 byte {event['byte']:#x} absent from lexicon")
            continue
        if not any(event.get("reply") == c.get("reply") for c in candidates):
            failures.append(f"uart1 {candidates[0]['phrases'][0]} reply mismatch")

    for event in [e for e in trace if e.get("event") == "action"]:
        if event.get("face") != event.get("script", {}).get("face"):
            failures.append(f"action {event.get('action')} face != Face_Config face")
        if event.get("servo_powered") is False:
            pose = event.get("pose", {})
            if any(v is not None for v in pose.values()):
                failures.append(f"{event.get('action')}: unpowered servo reports an angle")

    return failures
