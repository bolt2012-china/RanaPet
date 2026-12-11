"""Write panel choices back into the official desktop-pet sources.

Saving a pose edits the first Servo_AngleN(number) in that PetAction function.
A channel flagged replace_all has every literal of that channel rewritten.
A tail or leg for-loop has its first start/bound pair rewritten. Lexicon
edits stay in voice/lexicon.json. This does not generate a chip firmware
table and does not touch the old keil5 tree.
"""

from __future__ import annotations

import json
import re
import shutil
from dataclasses import dataclass, field
from pathlib import Path

from contract import HW, action_bodies, action_script, action_source_path, byte_commands, face_images, mode_to_action

ROOT = Path(__file__).resolve().parents[1]
PET = HW / "PetAction.c"
LEXICON = ROOT / "voice" / "lexicon.json"


@dataclass
class Patch:
    # action -> {angles: {channel: int}, replace_all: [channel], loops: {channel: {start, end}}, tail: {start, end}}
    poses: dict[str, dict] = field(default_factory=dict)
    lexicon: dict | None = None


def _backup(path: Path) -> None:
    backup = path.with_suffix(path.suffix + ".bak")
    if not backup.exists():
        shutil.copy2(path, backup)


def _action_faces() -> dict[str, str]:
    modes = mode_to_action()
    faces = face_images()
    found = {}
    for command in byte_commands().values():
        if command["mode"] is None or command["face_mode"] is None:
            continue
        found[modes[command["mode"]]] = faces[command["face_mode"]]
    # Custom actions (e.g. Action_Guitar) get their face from voice/lexicon.json
    try:
        lex = json.loads(LEXICON.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        lex = {}
    for item in lex.get("items", []):
        sign, face = item.get("sign"), item.get("face_mode")
        if sign is None or face is None or int(sign) not in modes:
            continue
        image = faces.get(int(face))
        if image:
            found.setdefault(modes[int(sign)], image)
    return found


def current_state() -> dict:
    import oled_render

    faces = _action_faces()
    actions = {}
    for name in action_bodies():
        if not name.startswith("Action_"):
            continue
        script = action_script(name)
        actions[name] = {
            "angles": script["angles"],
            "counts": script["counts"],
            "loops": script["loops"],
            "tail": script["tail"],
            "face": faces.get(name),
        }
    return {
        "actions": actions,
        "faces": oled_render.faces(),
        "face_catalog": oled_render.face_catalog(),
        "lexicon": json.loads(LEXICON.read_text(encoding="utf-8")),
    }


def _angle(value, label: str) -> int:
    number = int(value)
    if not 0 <= number <= 180:
        raise ValueError(f"{label} {number} outside 0..180")
    return number


def _replace_function(src: str, name: str, new_body: str) -> str:
    """Swap one function's body, keeping every function that follows it."""
    head = re.search(r"void\s+" + re.escape(name) + r"\s*\(void\)", src)
    if head is None:
        raise ValueError(f"source has no {name}")
    nxt = re.search(r"void\s+\w+\s*\(void\)", src[head.end():])
    end = head.end() + nxt.start() if nxt else len(src)
    return src[: head.end()] + new_body + src[end:]


def _patch_angles(body: str, angles: dict, replace_all: set[str]) -> str:
    for channel, angle in angles.items():
        if channel not in {"1", "2", "3", "4"}:
            raise ValueError(f"leg channel must be 1..4, got {channel}")
        number = _angle(angle, f"Servo_Angle{channel}")
        pattern = re.compile(rf"(Servo_Angle{channel}\s*\(\s*)\d+(\s*\))")
        count = 0 if channel in replace_all else 1
        body, replaced = pattern.subn(rf"\g<1>{number}\2", body, count=count)
        if replaced == 0:
            raise ValueError(f"PetAction has no Servo_Angle{channel}(number) to replace")
    return body


def _patch_loop(body: str, channel: str, start: int, end: int) -> str:
    pattern = re.compile(
        rf"(for\s*\(\s*(?:uint8_t|int)\s+i\s*=\s*)\d+"
        rf"(\s*;\s*i\s*[<>]=?\s*)\d+"
        rf"(\s*;\s*i\s*(?:\+\+|--)\s*\)\s*\{{(?:(?!\}}).)*?Servo_Angle{channel}\s*\(\s*i\s*\))",
        re.S,
    )
    body, replaced = pattern.subn(rf"\g<1>{start}\g<2>{end}\g<3>", body, count=1)
    if replaced != 1:
        raise ValueError(f"PetAction has no Servo_Angle{channel}(i) loop")
    return body


def _insert_tail(body: str, start: int, end: int) -> str:
    if start == end:
        block = f"\n\tWServo_Angle({start});"
    elif start < end:
        block = (
            f"\n\tfor(uint8_t i={start};i<{end};i++)\n"
            f"\t{{\n\t\tWServo_Angle(i);\n\t}}"
        )
    else:
        block = (
            f"\n\tfor(uint8_t i={start};i>{end};i--)\n"
            f"\t{{\n\t\tWServo_Angle(i);\n\t}}"
        )
    return re.sub(r"\{", "{" + block, body, count=1)


def _patch_tail(body: str, start: int, end: int) -> str:
    loop = re.compile(
        r"(for\s*\(\s*uint8_t\s+i\s*=\s*)\d+(\s*;\s*i\s*[<>]=?\s*)\d+"
        r"(\s*;\s*i\s*(?:\+\+|--)\s*\)\s*\{(?:(?!\}).)*?WServo_Angle\s*\(\s*i\s*\))",
        re.S,
    )
    body, replaced = loop.subn(rf"\g<1>{start}\g<2>{end}\g<3>", body, count=1)
    if replaced == 1:
        return body
    literal = re.compile(r"(WServo_Angle\s*\(\s*)\d+(\s*\))")
    body, replaced = literal.subn(rf"\g<1>{start}\2", body, count=1)
    if replaced == 1:
        return body
    # Holding one angle in a function that never touches the tail does not
    # need a new line. A range does: that is the wag.
    if start == end:
        return body
    return _insert_tail(body, start, end)


def _validate_lexicon(doc: dict) -> dict:
    from voice.su03t_project import validate_lexicon as _validate_full

    result = _validate_full(doc, require_audio_files=True)
    if not result["ok"]:
        raise ValueError("; ".join(result["errors"]))
    # Normalize empty audio fields to null for clean JSON
    for item in doc.get("items") or []:
        for key in ("reply_audio", "action_music"):
            if key in item and (item[key] is None or item[key] == ""):
                item.pop(key, None)
        if "face_mode" in item and item["face_mode"] is None:
            item.pop("face_mode", None)
    return doc


def apply(patch: Patch) -> dict:
    changed = []
    if patch.poses:
        sources: dict[Path, str] = {}
        bodies = action_bodies()
        for action, spec in patch.poses.items():
            if action not in bodies:
                raise ValueError(f"no source defines {action}")
            path = action_source_path(action)
            src = sources.get(path)
            if src is None:
                src = path.read_text(encoding="utf-8")
            body = bodies[action]
            angles = {str(ch): value for ch, value in (spec.get("angles") or {}).items()}
            replace_all = {str(ch) for ch in (spec.get("replace_all") or [])}
            body = _patch_angles(body, angles, replace_all)
            for channel, bounds in (spec.get("loops") or {}).items():
                body = _patch_loop(
                    body,
                    str(channel),
                    _angle(bounds["start"], "loop start"),
                    _angle(bounds["end"], "loop end"),
                )
            if spec.get("tail"):
                body = _patch_tail(
                    body,
                    _angle(spec["tail"]["start"], "tail start"),
                    _angle(spec["tail"]["end"], "tail end"),
                )
            sources[path] = _replace_function(src, action, body)
        for path, src in sources.items():
            _backup(path)
            path.write_text(src, encoding="utf-8", newline="\n")
            changed.append(path.name)
    if patch.lexicon is not None:
        doc = _validate_lexicon(patch.lexicon)
        _backup(LEXICON)
        LEXICON.write_text(json.dumps(doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        changed.append(LEXICON.name)
        try:
            from voice.gen_firmware_table import generate_voice_map

            generate_voice_map()
            changed.append("voice_map.h")
        except Exception:
            pass
    return {"changed": changed}
