"""Validate interactive wiring against hardware/wiring_plan.json."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
PLAN_PATH = ROOT / "hardware" / "wiring_plan.json"


def load_plan(path: Path | None = None) -> dict[str, Any]:
    p = path or PLAN_PATH
    return json.loads(p.read_text(encoding="utf-8"))


def _norm_edge(a: str, b: str) -> tuple[str, str]:
    return (a, b) if a <= b else (b, a)


def _wire_set(wires: list[list[str]] | list[tuple[str, str]]) -> set[tuple[str, str]]:
    out: set[tuple[str, str]] = set()
    for w in wires:
        if not w or len(w) < 2:
            continue
        a, b = str(w[0]), str(w[1])
        if a == b:
            continue
        out.add(_norm_edge(a, b))
    return out


def _pin_index(plan: dict[str, Any]) -> dict[str, dict[str, Any]]:
    idx: dict[str, dict[str, Any]] = {}
    for rail in plan.get("rails") or []:
        idx[rail["id"]] = {**rail, "owner": "rail", "owner_label": "供电轨"}
    for board in plan.get("boards") or []:
        for pin in board.get("pins") or []:
            idx[pin["id"]] = {**pin, "owner": board["id"], "owner_label": board["label"]}
    for mod in plan.get("modules") or []:
        for pin in mod.get("pins") or []:
            idx[pin["id"]] = {**pin, "owner": mod["id"], "owner_label": mod["label"]}
    return idx


def _short_risks(user: set[tuple[str, str]], pins: dict[str, dict[str, Any]]) -> list[str]:
    """Detect power-to-ground direct shorts and same-kind power rail collisions."""
    issues: list[str] = []
    power_ids = {pid for pid, meta in pins.items() if meta.get("kind") in ("power", "battery")}
    gnd_ids = {pid for pid, meta in pins.items() if meta.get("kind") == "gnd"}
    for a, b in user:
        if a in power_ids and b in gnd_ids or b in power_ids and a in gnd_ids:
            # Allow intentional battery-/charger GND which are both kind gnd — already filtered
            ka = pins.get(a, {}).get("kind")
            kb = pins.get(b, {}).get("kind")
            if {ka, kb} == {"power", "gnd"} or {ka, kb} == {"battery", "gnd"}:
                # battery.n to gnd rail is OK; battery.p to gnd is bad
                if "battery" in {ka, kb} and (a.endswith(".n") or b.endswith(".n") or a.endswith("bat_n") or b.endswith("bat_n")):
                    continue
                if ka == "power" or kb == "power":
                    issues.append(f"电源短路风险：{a} 直接接到 {b}")
    return issues


def check_wiring(user_wires: list[list[str]] | list[tuple[str, str]], plan: dict[str, Any] | None = None) -> dict[str, Any]:
    plan = plan or load_plan()
    pins = _pin_index(plan)
    user = _wire_set(user_wires)

    unknown: list[str] = []
    for a, b in user:
        if a not in pins:
            unknown.append(a)
        if b not in pins:
            unknown.append(b)
    unknown = sorted(set(unknown))

    net_results: list[dict[str, Any]] = []
    required_ok = True
    optional_ok = True
    mistakes: list[str] = []

    for net in plan.get("nets") or []:
        expected = _wire_set(net.get("wires") or [])
        present = expected & user
        missing = expected - user
        extra_hint = None
        for mist in net.get("common_mistakes") or []:
            mist_set = _wire_set(mist.get("wires") or [])
            if mist_set and mist_set <= user and not (expected <= user):
                mistakes.append(mist.get("message") or f"{net['id']} 常见接错")
                extra_hint = mist.get("message")
        status = "ok" if not missing else ("missing" if net.get("required") else "optional_missing")
        if net.get("required") and missing:
            required_ok = False
        if not net.get("required") and missing and present:
            # partially wired optional net — mark incomplete
            optional_ok = False
            status = "optional_partial"
        elif not net.get("required") and missing:
            optional_ok = optional_ok  # untouched optional stays fine
        net_results.append(
            {
                "id": net["id"],
                "label": net.get("label"),
                "required": bool(net.get("required")),
                "subsystem": net.get("subsystem"),
                "status": status,
                "expected": [list(e) for e in sorted(expected)],
                "present": [list(e) for e in sorted(present)],
                "missing": [list(e) for e in sorted(missing)],
                "hint": extra_hint,
            }
        )

    shorts = _short_risks(user, pins)

    # Subsystem probe summary for virtual power-on
    by_sub: dict[str, list[dict[str, Any]]] = {}
    for nr in net_results:
        by_sub.setdefault(nr["subsystem"] or "other", []).append(nr)

    probes: list[dict[str, Any]] = []
    for sub in plan.get("subsystems") or []:
        sid = sub["id"]
        nets = by_sub.get(sid, [])
        req = [n for n in nets if n["required"]]
        opt = [n for n in nets if not n["required"]]
        req_ok = all(n["status"] == "ok" for n in req) if req else True
        # optional: ok if all present or all untouched
        opt_ok = True
        for n in opt:
            if n["status"] in ("optional_partial",):
                opt_ok = False
            # if user started optional and finished → ok; if untouched → ok
        if not req and opt:
            # purely optional subsystem: pass if fully wired or empty
            fully = all(n["status"] == "ok" for n in opt)
            untouched = all(n["status"] == "optional_missing" for n in opt)
            state = "ok" if fully or untouched else "fail"
            if fully:
                detail = "已接好（可选）"
            elif untouched:
                detail = "未接入（可选，跳过）"
            else:
                detail = "可选模块只接了一部分"
        else:
            state = "ok" if req_ok and opt_ok else "fail"
            detail = sub.get("probe") or ""
            if not req_ok:
                miss = [n["label"] for n in req if n["status"] != "ok"]
                detail = "缺少：" + "、".join(miss)
        probes.append(
            {
                "id": sid,
                "label": sub.get("label"),
                "state": state,
                "detail": detail,
                "required": bool(req),
            }
        )

    missing_hints: list[str] = []
    for nr in net_results:
        if nr["status"] not in ("missing", "optional_partial"):
            continue
        for a, b in nr.get("missing") or []:
            la = pins.get(a, {}).get("label") or a
            lb = pins.get(b, {}).get("label") or b
            oa = pins.get(a, {}).get("owner_label") or pins.get(a, {}).get("owner") or ""
            ob = pins.get(b, {}).get("owner_label") or pins.get(b, {}).get("owner") or ""
            missing_hints.append(f"{nr.get('label') or nr['id']}：应接 {oa} {la} ↔ {ob} {lb}（{a}–{b}）")

    powered = required_ok and not shorts and not unknown
    return {
        "ok": powered,
        "required_ok": required_ok,
        "optional_complete": optional_ok,
        "wire_count": len(user),
        "unknown_pins": unknown,
        "shorts": shorts,
        "mistakes": mistakes,
        "missing_hints": missing_hints,
        "nets": net_results,
        "probes": probes,
        "summary": (
            "接线完整，可以虚拟通电自检。"
            if powered
            else "还有必接网未完成或存在短路/未知引脚，先修正再通电。"
        ),
    }


def expected_wire_count(plan: dict[str, Any] | None = None, *, required_only: bool = True) -> int:
    plan = plan or load_plan()
    edges: set[tuple[str, str]] = set()
    for net in plan.get("nets") or []:
        if required_only and not net.get("required"):
            continue
        edges |= _wire_set(net.get("wires") or [])
    return len(edges)


def all_expected_wires(plan: dict[str, Any] | None = None, *, include_optional: bool = False) -> list[list[str]]:
    plan = plan or load_plan()
    edges: set[tuple[str, str]] = set()
    for net in plan.get("nets") or []:
        if not include_optional and not net.get("required"):
            continue
        edges |= _wire_set(net.get("wires") or [])
    return [list(e) for e in sorted(edges)]
