"""Replay the official-kit dog and check the phenomena the firmware must repeat."""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import invariants
from contract import byte_commands, mode_to_action
from world import World

ROOT = Path(__file__).resolve().parents[1]
LEXICON = ROOT / "voice" / "lexicon.json"


def expect(cond: bool, message: str) -> None:
    if not cond:
        raise SystemExit(message)


def _lexicon() -> list[dict]:
    return json.loads(LEXICON.read_text(encoding="utf-8"))["items"]


def _phrase(items: list[dict], phrase: str) -> dict:
    for item in items:
        if phrase in item["phrases"]:
            return item
    raise SystemExit(f"lexicon has no {phrase}")


def scenario_voice_and_bluetooth() -> list[dict]:
    items = _lexicon()
    wake = next(i for i in items if i.get("kind") == "wake")
    forward = _phrase(items, "你喜欢什么")
    stand = _phrase(items, "站立")

    dog = World()
    dog.power_on()

    idle = dog.hear(forward["phrases"][0], now=0)
    expect(idle["moved"] is False, "command before wake must not move")

    dog.hear(wake["phrases"][0], now=1)
    expect(
        dog.trace[-1]["event"] == "action" or dog.trace[-2]["event"] == "uart1",
        "wake sends the stand byte",
    )
    expect(dog.sign == wake["sign"] == 2, "wake stands the cat up (Action_Mode 2)")

    moved = dog.hear(forward["phrases"][0], now=2)
    expect(moved["moved"] is True and moved["sign"] == forward["sign"], "command Action_Mode mismatch")

    dog.bluetooth(bytes([ord(forward["serial"])]))
    expect(dog.trace[-1]["action"] == moved["action"], "bluetooth byte != voice forward")

    dog.bluetooth(bytes([ord(stand["serial"])]))
    expect(dog.sign == stand["sign"], "bluetooth stand Action_Mode")

    later = 3 + dog.voice.wake_timeout_sec
    expect(dog.hear(forward["phrases"][0], now=later)["moved"] is False, "wake timeout")
    return dog.trace


def scenario_servo_rail() -> list[dict]:
    items = _lexicon()
    wake = next(i for i in items if i.get("kind") == "wake")
    sit = _phrase(items, "蹲下")
    dog = World()
    dog.servo_5v = False
    dog.power_on()
    dog.hear(wake["phrases"][0], now=0)
    dog.hear(sit["phrases"][0], now=1)
    last = dog.trace[-1]
    expect(last["event"] == "action" and last["servo_powered"] is False, "logic runs, servos unpowered")
    expect(all(v is None for v in dog.pose().values()), "unpowered servos hold no angle")
    return dog.trace


def scenario_sources_agree() -> None:
    vendor = byte_commands()
    commands = World().commands  # vendor BlueTooth.c + custom lexicon bytes (e.g. 'E' guitar)
    actions = mode_to_action()
    for item in _lexicon():
        if not item.get("serial"):
            continue
        byte = ord(item["serial"])
        expect(byte in commands, f"sim has no command for {item['serial']}")
        if byte in vendor:
            expect(commands[byte]["mode"] == vendor[byte]["mode"], f"custom entry overrides vendor byte {item['serial']}")
        mode = commands[byte]["mode"]
        expect(mode == item["sign"], f"lexicon/BlueTooth mismatch {item['serial']}")
        if mode is not None:
            expect(mode in actions, f"main.c missing Action_Mode {mode}")


def main() -> None:
    scenario_sources_agree()
    trace = scenario_voice_and_bluetooth()
    trace += scenario_servo_rail()
    failures = invariants.check(trace)
    out = ROOT / "sim" / "last_trace.json"
    out.write_text(json.dumps(trace, ensure_ascii=False, indent=2), encoding="utf-8")
    if failures:
        for failure in failures:
            print("INVARIANT FAIL:", failure)
        raise SystemExit(f"{len(failures)} invariant(s) failed, trace {out}")
    print(f"scenarios ok, invariants ok, trace {out}")
    for event in trace:
        if event["event"] in {"boot", "uart1", "uart3", "action", "voice"}:
            brief = {k: event[k] for k in event if k not in {"script", "pose"}}
            print(json.dumps(brief, ensure_ascii=False))


if __name__ == "__main__":
    main()
