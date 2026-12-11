"""Read the official desktop-pet sources so the simulator follows that firmware faithfully."""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _official_root() -> Path:
    for base in (ROOT / "参考资料", ROOT / "1779162144796820"):
        cand = base / "桌面宠物代码" / "桌面宠物代码(4.2号更新)"
        if cand.is_dir():
            return cand
    return ROOT / "参考资料" / "桌面宠物代码" / "桌面宠物代码(4.2号更新)"


OFFICIAL = _official_root()
HW = OFFICIAL / "HardWare"
# Actions we add on top of the vendor PetAction.c live in firmware/src/ (see custom_actions.c)
CUSTOM_ACTIONS_C = ROOT / "firmware" / "src" / "custom_actions.c"
MAIN_AI_C = ROOT / "firmware" / "src" / "main_ai.c"


def _text(name: str) -> str:
    return (HW / name).read_text(encoding="utf-8", errors="replace")


def _usart1_body() -> str:
    src = _text("BlueTooth.c")
    match = re.search(r"void USART1_IRQHandler\(void\)\s*\{(.*)\nvoid USART3_IRQHandler", src, re.S)
    if not match:
        raise RuntimeError("USART1_IRQHandler not found")
    return match.group(1)


def _brace_block(src: str, open_at: int) -> str:
    depth = 0
    for index in range(open_at, len(src)):
        if src[index] == "{":
            depth += 1
        elif src[index] == "}":
            depth -= 1
            if depth == 0:
                return src[open_at : index + 1]
    raise RuntimeError("unbalanced braces in source")


def byte_commands() -> dict[int, dict]:
    """Byte -> Action_Mode / Face_Mode from the voice USART1 handler."""
    body = _usart1_body()
    found = {}
    for match in re.finditer(r"USART_ReceiveData\(USART1\)==0x([0-9A-Fa-f]+)", body):
        open_at = body.find("{", match.end())
        window = _brace_block(body, open_at)
        top = re.sub(r"\{[^{}]*\}", "", window[1:-1])
        mode = re.search(r"Action_Mode\s*=\s*(\d+)", top)
        face = re.search(r"Face_Mode\s*=\s*(\d+)", top)
        found[int(match.group(1), 16)] = {
            "mode": int(mode.group(1)) if mode else None,
            "face_mode": int(face.group(1)) if face else None,
        }
    if not found:
        raise RuntimeError("BlueTooth.c has no USART1 command bytes")
    return found


def mode_to_action() -> dict[int, str]:
    src = (OFFICIAL / "User" / "main.c").read_text(encoding="utf-8", errors="replace")
    mapping = {}
    for mode, name in re.findall(r"Action_Mode==(\d+)\)\s*\{\s*([A-Za-z_]\w*)\s*\(", src):
        mapping[int(mode)] = name
    # The shipped AI-bridge firmware dispatches the same modes plus our custom ones.
    if MAIN_AI_C.is_file():
        ai_src = MAIN_AI_C.read_text(encoding="utf-8", errors="replace")
        for mode, name in re.findall(r"Action_Mode\s*==\s*(\d+)\s*\)\s*\{\s*([A-Za-z_]\w*)\s*\(", ai_src):
            mapping.setdefault(int(mode), name)
    if not mapping:
        raise RuntimeError("main.c Action_Mode dispatch not found")
    return mapping


def face_images() -> dict[int, str]:
    src = _text("Face_Config.c")
    mapping = {}
    for mode, image in re.findall(
        r"Face_Mode==(\d+)\).*?OLED_ShowImage\([^;]*?(Face_\w+)", src, re.S
    ):
        mapping[int(mode)] = image
    if not mapping:
        raise RuntimeError("Face_Config.c has no faces")
    return mapping


def action_source_files() -> list[Path]:
    """C files that define Action_* functions (vendor PetAction.c first, then ours)."""
    files = [HW / "PetAction.c"]
    if CUSTOM_ACTIONS_C.is_file():
        files.append(CUSTOM_ACTIONS_C)
    return files


def action_bodies() -> dict[str, str]:
    out: dict[str, str] = {}
    for path in action_source_files():
        text = path.read_text(encoding="utf-8", errors="replace")
        parts = re.split(r"void\s+(\w+)\s*\(void\)", text)
        for i in range(1, len(parts), 2):
            out[parts[i]] = parts[i + 1]
    return out


def action_source_path(name: str) -> Path:
    """File that defines function `name` (used by virtual_flash write-back)."""
    for path in reversed(action_source_files()):
        text = path.read_text(encoding="utf-8", errors="replace")
        if re.search(rf"void\s+{re.escape(name)}\s*\(void\)\s*\{{", text):
            return path
    raise RuntimeError(f"no source file defines {name}")


def _loop_samples(start: int, op: str, bound: int) -> list[int]:
    if op in ("<", "<="):
        last = bound - 1 if op == "<" else bound
    else:
        last = bound + 1 if op == ">" else bound
    points = [start]
    mid = (start + last) // 2
    if mid not in (start, last):
        points.append(mid)
    if last != start:
        points.append(last)
    return points


def _strip_else_branch(src: str) -> str:
    """For alternating if(TiaoTurn==0){...}else{...}, execute only the first branch per jump."""
    m = re.search(r"\belse\s*\{", src)
    if not m:
        return src
    open_at = src.find("{", m.start())
    blk = _brace_block(src, open_at)
    return src[: m.start()] + src[open_at + len(blk) :]


def _eval_delay_spec(expr: str) -> dict:
    s = expr.replace(" ", "")
    if s.isdigit():
        return {"delay_ms": int(s), "delay_var": None, "delay_add": 0}
    m = re.match(r"^(SpeedDelay|SwingDelay)(?:\+(\d+))?$", s)
    if m:
        var = m.group(1)
        add = int(m.group(2) or 0)
        default_ms = (200 if var == "SpeedDelay" else 6) + add
        return {"delay_ms": default_ms, "delay_var": var, "delay_add": add}
    return {"delay_ms": 150, "delay_var": None, "delay_add": 0}


_FRAME_TOKEN = re.compile(
    r"Servo_Angle(\d)\s*\(\s*(\d+)\s*\)"
    r"|WServo_Angle\s*\(\s*(\d+)\s*\)"
    r"|Delay_ms\s*\(\s*([^)]+)\s*\)"
    r"|for\s*\(\s*(?:uint8_t|int)\s+i\s*=\s*(\d+)\s*;\s*i\s*([<>]=?)\s*(\d+)\s*;\s*i\s*(?:\+\+|--)\s*\)\s*\{(.*?)\}",
    re.S,
)


def _parse_block_frames(block: str) -> list[dict]:
    """Parse a C block into simultaneous servo keyframes and smooth for-loop sweeps."""
    frames: list[dict] = []
    pending: dict[str, int] = {}

    for m in _FRAME_TOKEN.finditer(block):
        if m.group(1):
            pending[str(int(m.group(1)))] = int(m.group(2))
        elif m.group(3) and m.group(5) is None:
            pending["tail"] = int(m.group(3))
        elif m.group(4):
            dspec = _eval_delay_spec(m.group(4))
            frames.append({"kind": "pose", "set": dict(pending), **dspec})
            pending.clear()
        elif m.group(5) is not None:
            if pending:
                frames.append({"kind": "pose", "set": dict(pending), "delay_ms": 0, "delay_var": None, "delay_add": 0})
                pending.clear()
            start = int(m.group(5))
            op = m.group(6)
            bound = int(m.group(7))
            loop_body = m.group(8)
            end = (bound - 1 if op == "<" else bound) if op in ("<", "<=") else (bound + 1 if op == ">" else bound)
            channels: list[str] = [str(int(ch)) for ch in re.findall(r"Servo_Angle(\d)\s*\(\s*i\s*\)", loop_body)]
            if re.search(r"WServo_Angle\s*\(\s*i\s*\)", loop_body):
                channels.append("tail")
            dm = re.search(r"Delay_ms\s*\(\s*([^)]+)\s*\)", loop_body)
            dspec = _eval_delay_spec(dm.group(1)) if dm else {"delay_ms": 6, "delay_var": "SwingDelay", "delay_add": 0}
            if channels:
                frames.append(
                    {
                        "kind": "sweep",
                        "channels": channels,
                        "start": start,
                        "end": end,
                        "step_delay_ms": dspec["delay_ms"],
                        "delay_var": dspec["delay_var"],
                        "delay_add": dspec["delay_add"],
                    }
                )

    if pending:
        frames.append({"kind": "pose", "set": dict(pending), "delay_ms": 0, "delay_var": None, "delay_add": 0})
    return frames


_TOKEN = re.compile(
    r"Servo_Angle(\d)\s*\(\s*(\d+)\s*\)"
    r"|WServo_Angle\s*\(\s*(\d+)\s*\)"
    r"|for\s*\(\s*(?:uint8_t|int)\s+i\s*=\s*(\d+)\s*;\s*i\s*([<>]=?)\s*(\d+)\s*;\s*i\s*(?:\+\+|--)\s*\)\s*\{(.*?)\}",
    re.S,
)


def action_script(name: str) -> dict:
    bodies = action_bodies()
    if name not in bodies:
        raise RuntimeError(f"PetAction.c has no {name}")
    raw_body = bodies[name]

    # Legacy flat metadata (kept 100% compatible with virtual_flash.py and world.py)
    angles: dict[int, int] = {}
    counts: dict[int, int] = {}
    loops: dict[str, dict] = {}
    steps = []
    tail = None
    for match in _TOKEN.finditer(raw_body):
        if match.group(1):
            channel, angle = int(match.group(1)), int(match.group(2))
            angles.setdefault(channel, angle)
            counts[channel] = counts.get(channel, 0) + 1
            steps.append({"channel": channel, "angle": angle})
            continue
        if match.group(3) and match.group(4) is None:
            angle = int(match.group(3))
            tail = tail or {"start": angle, "end": angle}
            steps.append({"channel": "tail", "angle": angle})
            continue
        start, op, bound = int(match.group(4)), match.group(5), int(match.group(6))
        loop_body = match.group(7)
        channels = [int(ch) for ch in re.findall(r"Servo_Angle(\d)\s*\(\s*i\s*\)", loop_body)]
        wags = bool(re.search(r"WServo_Angle\s*\(\s*i\s*\)", loop_body))
        for sample in _loop_samples(start, op, bound):
            for channel in channels:
                steps.append({"channel": channel, "angle": sample})
            if wags:
                steps.append({"channel": "tail", "angle": sample})
        for channel in channels:
            loops.setdefault(str(channel), {"start": start, "end": bound})
        if wags and tail is None:
            tail = {"start": start, "end": bound}

    # Faithful timeline parsing: split setup vs while(Action_Mode==N) loop, and single branch for Jump
    clean_body = _strip_else_branch(raw_body)
    # Remove WeiBa tail-redirect if-blocks before scanning Action_Mode transitions
    no_weiba = re.sub(r"if\s*\(\s*WeiBa\s*==\s*1\s*\)\s*\{[^{}]*\}", "", clean_body)
    wm = re.search(r"while\s*\(\s*Action_Mode\s*==\s*\d+\s*\)\s*\{", no_weiba)
    if wm:
        open_at = no_weiba.find("{", wm.start())
        while_blk = _brace_block(no_weiba, open_at)
        setup_src = no_weiba[: wm.start()]
        loop_src = while_blk[1:-1]
        setup_frames = _parse_block_frames(setup_src)
        loop_frames = _parse_block_frames(loop_src)
        loops_forever = len(loop_frames) > 0
    else:
        setup_frames = _parse_block_frames(no_weiba)
        loop_frames = []
        loops_forever = False

    # Note: main.c sets WServo_Angle(90) right after Action_relaxed_getdowm()
    if name == "Action_relaxed_getdowm":
        setup_frames.append({"kind": "pose", "set": {"tail": 90}, "delay_ms": 0, "delay_var": None, "delay_add": 0})

    # Detect unconditional follow-up Action_Mode transition (e.g. JumpU -> 2 upright, JumpD -> 12 upright2)
    next_mode_match = re.search(r"Action_Mode\s*=\s*(\d+)\s*;", no_weiba)
    next_mode = int(next_mode_match.group(1)) if (next_mode_match and not loops_forever) else None

    repeats = bool(loops_forever or (tail and tail["start"] != tail["end"] and re.search(r"while\s*\(", raw_body)))
    return {
        "action": name,
        "angles": {str(ch): angle for ch, angle in angles.items()},
        "counts": {str(ch): n for ch, n in counts.items()},
        "loops": loops,
        "tail": tail,
        "repeats": repeats,
        "loops_forever": loops_forever,
        "setup_frames": setup_frames,
        "loop_frames": loop_frames,
        "next_mode": next_mode,
        "steps": steps,
    }
