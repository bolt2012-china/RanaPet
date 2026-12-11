"""Virtual wiring bench: plan validation, common mistakes, and HTTP APIs."""

from __future__ import annotations

import json
import sys
import threading
from http.server import ThreadingHTTPServer
from pathlib import Path
from urllib import request

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "sim"))

import sim.server as sim_server  # noqa: E402
from wiring_check import all_expected_wires, check_wiring, load_plan  # noqa: E402
from wiring_power import power_on_report  # noqa: E402


def test_required_wires_pass_check_and_power_on():
    plan = load_plan()
    wires = all_expected_wires(plan, include_optional=False)
    report = check_wiring(wires, plan)
    assert report["ok"] is True
    assert report["required_ok"] is True
    assert not report["shorts"]
    assert not report["mistakes"]
    assert not report["unknown_pins"]
    probes = {p["id"]: p for p in report["probes"]}
    assert probes["power"]["state"] == "ok"
    assert probes["legs"]["state"] == "ok"
    assert probes["voice"]["state"] == "ok"
    assert "未接入" in probes["bluetooth"]["detail"] or probes["bluetooth"]["state"] == "ok"

    powered = power_on_report(wires)
    assert powered["ok"] is True
    by_id = {s["id"]: s for s in powered["smokes"]}
    assert by_id["power"]["state"] == "ok"
    assert by_id["legs"]["state"] == "ok"
    assert by_id["voice"]["state"] == "ok"
    assert by_id["bluetooth"]["state"] == "skip"
    assert by_id["touch"]["state"] == "skip"


def test_usart1_tx_tx_mistake_detected():
    plan = load_plan()
    wires = []
    for a, b in all_expected_wires(plan, include_optional=False):
        pair = {a, b}
        if pair == {"su03t.rx", "mcu.PA9"} or pair == {"su03t.tx", "mcu.PA10"}:
            continue
        wires.append([a, b])
    wires += [["su03t.rx", "mcu.PA10"], ["su03t.tx", "mcu.PA9"]]
    report = check_wiring(wires, plan)
    assert report["ok"] is False
    assert any("USART1" in m for m in report["mistakes"])


def test_missing_oled_fails_display_probe():
    plan = load_plan()
    wires = [
        [a, b]
        for a, b in all_expected_wires(plan, include_optional=False)
        if "oled." not in a and "oled." not in b
    ]
    report = check_wiring(wires, plan)
    assert report["ok"] is False
    probes = {p["id"]: p for p in report["probes"]}
    assert probes["display"]["state"] == "fail"
    assert report["missing_hints"]
    assert any("OLED" in h for h in report["missing_hints"])


def test_wiring_http_endpoints():
    sim_server.Handler.panel = sim_server.Panel()
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), sim_server.Handler)
    port = httpd.server_address[1]
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{port}"

    def get(path: str):
        with request.urlopen(base + path, timeout=5) as r:
            raw = r.read()
            ctype = r.headers.get("Content-Type", "")
            if "json" in ctype:
                return json.loads(raw.decode("utf-8"))
            return raw

    def post(path: str, payload: dict):
        req = request.Request(
            base + path,
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with request.urlopen(req, timeout=10) as r:
            return json.loads(r.read().decode("utf-8"))

    try:
        html = get("/wiring")
        text = html.decode("utf-8")
        assert "虚拟接线台" in text
        assert "btnPower" in text

        plan = get("/wiring/plan")
        assert plan["title"]
        assert plan["nets"]

        expected = get("/wiring/expected")
        assert expected["ok"] is True
        assert expected["required_count"] == len(expected["wires"])
        assert expected["required_count"] > 10

        check = post("/wiring/check", {"wires": expected["wires"]})
        assert check["ok"] is True

        powered = post("/wiring/power_on", {"wires": expected["wires"]})
        assert powered["ok"] is True
        assert powered["wiring"]["ok"] is True
        assert any(s["id"] == "voice" and s["state"] == "ok" for s in powered["smokes"])
    finally:
        httpd.shutdown()
