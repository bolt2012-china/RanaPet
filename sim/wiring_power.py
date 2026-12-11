"""Virtual power-on smoke tests gated by wiring_check probes (independent of the command panel)."""

from __future__ import annotations

import time
from typing import Any

from wiring_check import check_wiring, load_plan
from world import World


def _probe_map(report: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {p["id"]: p for p in report.get("probes") or []}


def _smoke_power(probe: dict[str, Any], report: dict[str, Any]) -> dict[str, Any]:
    if report.get("shorts"):
        return {"id": "power", "label": "电源", "state": "fail", "detail": "；".join(report["shorts"])}
    if probe.get("state") != "ok":
        return {"id": "power", "label": "电源", "state": "fail", "detail": probe.get("detail") or "电源网未接完"}
    return {"id": "power", "label": "电源", "state": "ok", "detail": "主控 5V / 舵机 5V / GND 成网，无电源短路"}


def _smoke_legs(world: World, probe: dict[str, Any]) -> dict[str, Any]:
    if probe.get("state") != "ok":
        return {"id": "legs", "label": "四腿舵机", "state": "fail", "detail": probe.get("detail") or "腿部 PWM/电源未齐"}
    world.logic_5v = True
    world.servo_5v = True
    world.power_on()
    for ch, ang in ((1, 100), (2, 80), (3, 70), (4, 110)):
        world.legs[ch].angle = ang
    bad = [ch for ch in (1, 2, 3, 4) if not world.legs[ch].powered or world.legs[ch].degrees is None]
    if bad:
        return {"id": "legs", "label": "四腿舵机", "state": "fail", "detail": f"通道 {bad} 无舵机电源或角度不可读"}
    return {"id": "legs", "label": "四腿舵机", "state": "ok", "detail": "PA0–PA3 可驱动，角度可读"}


def _smoke_tail(world: World, probe: dict[str, Any]) -> dict[str, Any]:
    if probe.get("state") != "ok":
        return {"id": "tail", "label": "尾巴舵机", "state": "fail", "detail": probe.get("detail") or "尾巴 PWM/电源未齐"}
    world.logic_5v = True
    world.servo_5v = True
    world.power_on()
    world.tail.angle = 120
    if not world.tail.powered or world.tail.degrees is None:
        return {"id": "tail", "label": "尾巴舵机", "state": "fail", "detail": "尾巴舵机无电源或角度不可读"}
    return {"id": "tail", "label": "尾巴舵机", "state": "ok", "detail": "PA6 可驱动，角度可读"}


def _smoke_display(world: World, probe: dict[str, Any]) -> dict[str, Any]:
    if probe.get("state") != "ok":
        return {"id": "display", "label": "OLED", "state": "fail", "detail": "I2C 未通，表情不可用"}
    world.logic_5v = True
    world.power_on()
    world.face = "Face_sleep"
    if world.face != "Face_sleep":
        return {"id": "display", "label": "OLED", "state": "fail", "detail": "表情无法写入"}
    return {"id": "display", "label": "OLED", "state": "ok", "detail": "PB8/PB9 I2C 成对，可切换表情"}


def _smoke_voice(world: World, probe: dict[str, Any], report: dict[str, Any]) -> dict[str, Any]:
    mistakes = [m for m in (report.get("mistakes") or []) if "USART1" in m or "语音" in m]
    if probe.get("state") != "ok":
        detail = mistakes[0] if mistakes else (probe.get("detail") or "语音链路未接完")
        return {"id": "voice", "label": "语音链路", "state": "fail", "detail": detail}
    world.logic_5v = True
    world.servo_5v = True
    world.power_on()
    now = time.monotonic()
    wake = world.hear("Rana Chan", now)
    cmd = world.hear("蹲下", now + 0.5)
    if not (wake.get("moved") or wake.get("action")):
        return {"id": "voice", "label": "语音链路", "state": "fail", "detail": "唤醒词未触发 USART1 命令"}
    if not (cmd.get("moved") or cmd.get("action")):
        return {"id": "voice", "label": "语音链路", "state": "fail", "detail": "USART1 通路自检未执行命令动作"}
    return {"id": "voice", "label": "语音链路", "state": "ok", "detail": "USART1 交叉正确，可唤醒并执行命令"}


def _smoke_bluetooth(world: World, probe: dict[str, Any], report: dict[str, Any]) -> dict[str, Any]:
    state = probe.get("state")
    if state == "ok" and "未接入" in (probe.get("detail") or ""):
        return {"id": "bluetooth", "label": "蓝牙/AI", "state": "skip", "detail": "未接入（可选，跳过）"}
    if state == "ok" and "可选" in (probe.get("detail") or "") and "已接好" not in (probe.get("detail") or ""):
        # untouched optional
        if "未接入" in (probe.get("detail") or "") or "跳过" in (probe.get("detail") or ""):
            return {"id": "bluetooth", "label": "蓝牙/AI", "state": "skip", "detail": probe.get("detail")}
    detail = probe.get("detail") or ""
    if "未接入" in detail or "跳过" in detail:
        return {"id": "bluetooth", "label": "蓝牙/AI", "state": "skip", "detail": detail}
    if state != "ok":
        mistakes = [m for m in (report.get("mistakes") or []) if "USART3" in m or "蓝牙" in m]
        return {"id": "bluetooth", "label": "蓝牙/AI", "state": "fail", "detail": mistakes[0] if mistakes else detail}
    world.logic_5v = True
    world.power_on()
    out = world.bluetooth(bytes([0x31]))
    if not out.get("ok", True) and out.get("error"):
        return {"id": "bluetooth", "label": "蓝牙/AI", "state": "fail", "detail": str(out.get("error"))}
    return {"id": "bluetooth", "label": "蓝牙/AI", "state": "ok", "detail": "USART3 交叉正确，可收单字节命令"}


def _smoke_touch(world: World, probe: dict[str, Any]) -> dict[str, Any]:
    detail = probe.get("detail") or ""
    if "未接入" in detail or "跳过" in detail:
        return {"id": "touch", "label": "触摸", "state": "skip", "detail": detail}
    if probe.get("state") != "ok":
        return {"id": "touch", "label": "触摸", "state": "fail", "detail": detail or "触摸模块只接了一部分"}
    world.logic_5v = True
    world.power_on()
    out = world.touch(time.monotonic())
    if out.get("ignored"):
        return {"id": "touch", "label": "触摸", "state": "fail", "detail": out.get("reason") or "触摸被忽略"}
    return {"id": "touch", "label": "触摸", "state": "ok", "detail": "PA7 上升沿可触发表情/串口帧"}


def power_on_report(wires: list[list[str]] | list[tuple[str, str]]) -> dict[str, Any]:
    """Run wiring check then subsystem smoke tests on a fresh World (does not touch the command panel)."""
    plan = load_plan()
    report = check_wiring(wires, plan)
    probes = _probe_map(report)
    world = World()

    smokes: list[dict[str, Any]] = []
    smokes.append(_smoke_power(probes.get("power", {}), report))
    if report.get("ok"):
        smokes.append(_smoke_legs(world, probes.get("legs", {})))
        smokes.append(_smoke_tail(world, probes.get("tail", {})))
        smokes.append(_smoke_display(world, probes.get("display", {})))
        smokes.append(_smoke_voice(world, probes.get("voice", {}), report))
        smokes.append(_smoke_bluetooth(world, probes.get("bluetooth", {}), report))
        smokes.append(_smoke_touch(world, probes.get("touch", {})))
    else:
        for sid, label in (
            ("legs", "四腿舵机"),
            ("tail", "尾巴舵机"),
            ("display", "OLED"),
            ("voice", "语音链路"),
            ("bluetooth", "蓝牙/AI"),
            ("touch", "触摸"),
        ):
            p = probes.get(sid, {})
            detail = p.get("detail") or "必接网未完成，跳过通电自检"
            if sid in ("bluetooth", "touch") and ("未接入" in detail or "跳过" in detail):
                state = "skip"
            elif not report.get("required_ok"):
                state = "blocked"
            else:
                state = "fail" if p.get("state") == "fail" else "blocked"
            smokes.append({"id": sid, "label": p.get("label") or label, "state": state, "detail": detail})

    hard_fail = any(s["state"] == "fail" for s in smokes)
    blocked = any(s["state"] == "blocked" for s in smokes)
    ok = bool(report.get("ok")) and not hard_fail and not blocked
    return {
        "ok": ok,
        "wiring": report,
        "smokes": smokes,
        "summary": (
            "虚拟通电自检通过，可按同一拓扑装真机。"
            if ok
            else "接线或通电自检未通过，先修正再装真机。"
        ),
    }
