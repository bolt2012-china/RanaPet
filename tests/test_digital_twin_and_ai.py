"""End-to-end automated verification for CleverDog digital twin, SDK, firmware, and MCP."""
from __future__ import annotations

import asyncio
import base64
import json
import sys
import threading
import time
from http.server import ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import pytest

from ai_mcp.server import create_server
from hardware import load_calibration, load_spec
from hardware.kinematics import leg_tip_yz, validate_pose
from sdk.dog import CleverDog
from sdk.protocol import (
    Cmd,
    ControlMode,
    Status,
    crc8,
    decode_frame,
    encode_request,
    encode_response,
    pack_calibration,
    pack_oled_text,
    pack_set_servos,
    unpack_state,
)
from sdk.safety import SafetyError
from sim import server as sim_server


# ---------- P0: Hardware Spec, CAD, Kinematics ----------


def test_hardware_spec_and_calibration_valid():
    spec = load_spec()
    cal = load_calibration()
    assert spec["mcu"]["part"] == "STM32F103C8T6"
    assert len(spec["actuators"]) == 5
    assert [a["id"] for a in spec["actuators"]] == ["fl", "fr", "rl", "rr", "tail"]
    assert len(spec["legacy_single_byte_commands"]) == 15
    assert len(spec["oled"]["faces"]) == 7
    for sid in ("fl", "fr", "rl", "rr", "tail"):
        c = cal["servos"][sid]
        assert -30 <= c["trim_deg"] <= 30
        assert 0 <= c["min_deg"] < c["max_deg"] <= 180


def test_cad_shell_extracted():
    cad_path = ROOT / "hardware" / "cad_shell.json"
    assert cad_path.is_file()
    data = json.loads(cad_path.read_text(encoding="utf-8"))
    assert data["vertex_count"] > 100
    assert data["total_straight_edges"] > 100
    assert len(data["segments"]) > 100
    sx, sy, sz = data["size_mm"]
    assert 95.0 <= sx <= 115.0
    assert 50.0 <= sy <= 70.0
    assert 55.0 <= sz <= 75.0


def test_kinematics_limits_collision_and_ramp():
    spec = load_spec()
    cal = load_calibration()

    # Neutral stand is safe
    ok_res = validate_pose(
        {"fl": 90, "fr": 90, "rl": 90, "rr": 90, "tail": 90},
        spec=spec,
        calibration=cal,
    )
    assert ok_res.ok is True
    assert ok_res.min_clearance_mm["left"] >= 50.0
    assert ok_res.min_clearance_mm["right"] >= 50.0

    # Soft limit violation
    lim_res = validate_pose(
        {"fl": 2, "fr": 90, "rl": 90, "rr": 90, "tail": 90},
        spec=spec,
        calibration=cal,
    )
    assert lim_res.ok is False
    assert any("soft limits" in e for e in lim_res.errors)

    # Same-side leg interference (fl swings backward 165, rl swings forward 15)
    clash = validate_pose(
        {"fl": 165, "fr": 90, "rl": 15, "rr": 90, "tail": 90},
        spec=spec,
        calibration=cal,
    )
    assert clash.ok is False
    assert clash.min_clearance_mm["left"] < 22.0
    assert any("interference" in e for e in clash.errors)

    # Simultaneous medium move across all 5 servos triggers brownout ramp guard
    ramp = validate_pose(
        {"fl": 130, "fr": 130, "rl": 130, "rr": 130, "tail": 130},
        current={"fl": 90, "fr": 90, "rl": 90, "rr": 90, "tail": 90},
        duration_ms=0,
        spec=spec,
        calibration=cal,
    )
    assert ramp.ok is True
    assert ramp.recommended_duration_ms >= 200
    assert len(ramp.warnings) >= 1

    # Tip geometry sanity check
    fl_act = next(a for a in spec["actuators"] if a["id"] == "fl")
    y90, z90 = leg_tip_yz(fl_act["mount_mm"]["y"], fl_act["mount_mm"]["z"], fl_act["link_length_mm"], 90)
    assert y90 < 0


# ---------- P1: Binary Protocol & SDK Transports ----------


def test_binary_protocol_roundtrip_and_crc_detection():
    payload = pack_set_servos({"fl": 80, "tail": 120}, duration_ms=300)
    frame = encode_request(seq=7, cmd=Cmd.SET_SERVOS, payload=payload)
    parsed = decode_frame(frame, expect_response=False)
    assert parsed.seq == 7
    assert parsed.code == int(Cmd.SET_SERVOS)
    assert parsed.payload == payload

    # Flip one bit -> CRC must reject
    bad = bytearray(frame)
    bad[-2] ^= 0x01
    with pytest.raises(ValueError, match="CRC mismatch"):
        decode_frame(bytes(bad), expect_response=False)

    # Calibration & OLED text packers
    cal_bytes = pack_calibration(load_calibration()["servos"])
    assert len(cal_bytes) == 15
    txt_bytes = pack_oled_text("HI DOG", x=10, y=20, font_size=8, clear=True)
    assert txt_bytes[:5] == bytes([10, 20, 8, 1, 6])
    assert crc8(b"\x01\x02\x03") == crc8(b"\x01\x02\x03")


@pytest.mark.parametrize("backend", ["sim", "loopback"])
def test_sdk_end_to_end_sim_and_loopback(backend: str):
    dog = CleverDog.connect(backend)
    try:
        assert dog.ping()["ok"] is True

        # Legacy action
        dog.execute_action("stand")
        assert dog.get_state()["action_mode"] == 2

        # Direct servo move
        res = dog.set_servos({"fl": 75, "fr": 105, "tail": 60}, duration_ms=250)
        assert res["ok"] is True
        assert res["state"]["angles"]["fl"] == 75
        assert res["state"]["angles"]["tail"] == 60

        # Sequence with Sim-Gate pre-check: bad second step must prevent even first step
        before = dog.get_state()["angles"].copy()
        with pytest.raises(SafetyError):
            dog.play_sequence(
                [
                    {"angles": {"fl": 90, "fr": 90}, "duration_ms": 200},
                    {"angles": {"fl": 165, "rl": 15}, "duration_ms": 200},
                ]
            )
        assert dog.get_state()["angles"] == before

        # Valid sequence executes all steps
        seq_res = dog.play_sequence(
            [
                {"angles": {"fl": 80, "fr": 100, "tail": 50}, "duration_ms": 100, "face": "happy"},
                {"angles": {"fl": 90, "fr": 90, "tail": 90}, "duration_ms": 100, "oled_text": "DONE"},
            ]
        )
        assert seq_res["ok"] is True
        assert seq_res["executed_steps"] == 2

        # ESTOP blocks motion until resume
        dog.emergency_stop(release_pwm=True)
        assert dog.get_state()["control_mode"] == "estop"
        with pytest.raises(RuntimeError):
            dog.set_servos({"fl": 90})
        dog.resume()
        assert dog.get_state()["control_mode"] != "estop"
    finally:
        dog.close()


def test_loopback_watchdog_timeout_returns_safe_stand():
    dog = CleverDog.connect("loopback")
    try:
        dog.set_watchdog(1000)
        dog.set_servos({"fl": 60, "fr": 120, "tail": 40}, duration_ms=100)
        assert dog.get_state()["control_mode"] == "direct"
        # Simulate 1200ms with no AI heartbeat
        dog.transport.device.tick(1200)
        st = dog.get_state()
        assert st["control_mode"] == "action"
        assert st["angles"] == {"fl": 90, "fr": 90, "rl": 90, "rr": 90, "tail": 90}
    finally:
        dog.close()


# ---------- P4: HTTP Sim Server + HttpSimTransport ----------


def test_http_sim_server_and_transport():
    sim_server.Handler.panel = sim_server.Panel()
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), sim_server.Handler)
    port = httpd.server_address[1]
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    try:
        dog = CleverDog.connect("http", base_url=f"http://127.0.0.1:{port}")
        assert dog.ping()["ok"] is True
        dog.execute_action("0x31")
        st = dog.get_state()
        assert st["action_mode"] == 2
        dog.set_servos({"fl": 70, "fr": 110, "tail": 55}, duration_ms=200)
        st2 = dog.get_state()
        assert st2["control_mode"] == "direct"
        assert st2["angles"]["fl"] == 70
        assert st2["angles"]["fr"] == 110
        assert st2["angles"]["tail"] == 55
        dog.draw_oled_text("HTTP AI", x=10, y=24)
        assert dog.get_state()["oled_text"]["text"] == "HTTP AI"
        dog.emergency_stop(release_pwm=True)
        assert dog.get_state()["control_mode"] == "estop"
        with pytest.raises(RuntimeError):
            dog.set_servos({"fl": 90})
        dog.resume()
        assert dog.get_state()["control_mode"] == "action"
    finally:
        httpd.shutdown()
        httpd.server_close()


# ---------- P2: Firmware Artifacts ----------


def test_firmware_dual_targets_built():
    for env in ("genericSTM32F103C8", "official_stock"):
        bin_path = ROOT / "firmware" / ".pio" / "build" / env / "firmware.bin"
        assert bin_path.is_file(), f"Missing built firmware: {bin_path}"
        assert 10_000 < bin_path.stat().st_size < 65_536


# ---------- P3: MCP Server Tools & Resources ----------


def test_mcp_server_tools_and_resources():
    async def _run():
        srv = create_server(backend="loopback")
        tools = await srv.list_tools()
        names = {t.name for t in tools}
        assert len(tools) == 25
        for required in (
            "ping",
            "get_hardware_spec",
            "get_state",
            "check_pose_safety",
            "execute_action",
            "set_servos",
            "play_sequence",
            "draw_oled_text",
            "emergency_stop",
            "resume",
            "patch_firmware_pose",
            "run_sim_verification",
            "build_firmware",
            "flash_firmware_plan",
            "get_voice_lexicon",
            "update_voice_lexicon",
            "export_su03t_project",
            "list_su03t_firmwares_and_ports",
            "su03t_flash_plan",
        ):
            assert required in names

        resources = await srv.list_resources()
        uris = {str(r.uri) for r in resources}
        assert uris == {
            "cleverdog://spec",
            "cleverdog://calibration",
            "cleverdog://state",
            "cleverdog://cad",
        }

        # Safe check + blocked collision check through MCP
        r_bad = await srv.call_tool("set_servos", {"fl": 165, "rl": 15})
        assert r_bad.structured_content["ok"] is False
        assert "interference" in r_bad.structured_content["error"]

        r_ok = await srv.call_tool("set_servos", {"fl": 80, "fr": 100, "tail": 45, "duration_ms": 200})
        assert r_ok.structured_content["ok"] is True

        # Dry-run firmware patch never edits disk
        r_patch = await srv.call_tool(
            "patch_firmware_pose",
            {"action": "Action_upright", "fl": 90, "fr": 90, "rl": 90, "rr": 90, "dry_run": True},
        )
        assert r_patch.structured_content["ok"] is True
        assert r_patch.structured_content["dry_run"] is True

        # Flash plan never auto-flashes
        r_plan = await srv.call_tool("flash_firmware_plan", {"env": "genericSTM32F103C8"})
        assert r_plan.structured_content["ok"] is True
        assert r_plan.structured_content["auto_flashed"] is False

        # Voice lexicon + SU-03T MCP tools
        r_lex = await srv.call_tool("get_voice_lexicon", {})
        assert r_lex.structured_content["ok"] is True
        assert r_lex.structured_content["validation"]["ok"] is True

        r_upd = await srv.call_tool(
            "update_voice_lexicon",
            {"wake_words": ["\u5c0f\u72d7\u5c0f\u72d7"], "dry_run": True},
        )
        assert r_upd.structured_content["ok"] is True
        assert r_upd.structured_content["dry_run"] is True

        r_fw = await srv.call_tool("list_su03t_firmwares_and_ports", {})
        assert r_fw.structured_content["ok"] is True
        assert len(r_fw.structured_content["firmwares"]) >= 1

        r_splan = await srv.call_tool("su03t_flash_plan", {"stage_tool": False})
        assert r_splan.structured_content["ok"] is True
        assert r_splan.structured_content["auto_flashed"] is False

    asyncio.run(_run())


# ---------- V1-V3: SU-03T Voice Export, Anti-Brick Flash, STM32 Voice Map ----------


def test_su03t_project_export_and_self_study(tmp_path: Path):
    from voice.su03t_project import export_su03t_project, validate_lexicon

    custom_lex = {
        "wake_timeout_sec": 180,
        "serial_baud": 9600,
        "items": [
            {"id": 0, "kind": "wake", "phrases": ["\u5c0f\u72d7\u5c0f\u72d7"], "reply": "\u6c6a\u6c6a", "serial": None, "sign": None},
            {"id": 1, "kind": "command", "phrases": ["\u524d\u8fdb"], "reply": "", "serial": "3", "sign": 4},
            {"id": 2, "kind": "command", "phrases": ["\u7ad9\u7acb", "\u505c"], "reply": "", "serial": "1", "sign": 2},
        ],
    }
    assert validate_lexicon(custom_lex)["ok"] is True

    out_file = tmp_path / "custom_su03t.json"
    res = export_su03t_project(custom_lex, out_path=out_file, enable_self_study=True, volume=60)
    assert res["ok"] is True
    assert res["enable_self_study"] is True
    assert res["wake_words"] == ["\u5c0f\u72d7\u5c0f\u72d7"]
    assert res["audio_binding"]["bindings"] == []

    doc = json.loads(out_file.read_text(encoding="utf-8"))
    ver = doc["_ver_list"][0]
    wk = json.loads(ver["wakeup"])
    assert wk["wakeupWord"][0]["word"] == "\u5c0f\u72d7\u5c0f\u72d7"
    st = json.loads(ver["study_config"])
    assert st["open"] == "1"
    acts = json.loads(ver["action_config"])
    sent_hex = [a["ctrl_items"][0]["params"]["data"] for a in acts if a["ctrl_items"]]
    assert "33" in sent_hex and "31" in sent_hex

    # Duplicate phrase must fail validation
    bad_lex = {
        "items": [
            {"id": 0, "kind": "wake", "phrases": ["\u4f60\u597d"]},
            {"id": 1, "kind": "command", "phrases": ["\u4f60\u597d"], "serial": "3", "sign": 4},
        ]
    }
    assert validate_lexicon(bad_lex)["ok"] is False


def test_audio_assets_validate_and_binding_export(tmp_path: Path):
    from voice.audio_assets import list_sounds, normalize_audio_ref, save_uploaded_sound
    from voice.su03t_project import OUT_DIR, export_su03t_project, validate_lexicon

    assert normalize_audio_ref("live_yaru.mp3") == "sounds/live_yaru.mp3"
    sounds = list_sounds()
    assert any(s["name"] == "live_yaru.mp3" for s in sounds)

    bad_ext = {
        "wake_timeout_sec": 180,
        "items": [
            {
                "id": 0,
                "kind": "wake",
                "phrases": ["\u4f60\u597d\u5c0f\u667a"],
                "reply": "\u6211\u5728",
                "reply_audio": "sounds/nope.txt",
            }
        ],
    }
    v_bad = validate_lexicon(bad_ext, require_audio_files=False)
    assert v_bad["ok"] is False
    assert any("wav or .mp3" in e for e in v_bad["errors"])

    missing = {
        "wake_timeout_sec": 180,
        "items": [
            {
                "id": 0,
                "kind": "wake",
                "phrases": ["\u4f60\u597d\u5c0f\u667a"],
                "reply": "\u6211\u5728",
                "reply_audio": "sounds/does_not_exist_zzz.wav",
            }
        ],
    }
    v_miss = validate_lexicon(missing, require_audio_files=True)
    assert v_miss["ok"] is False
    assert any("not found" in e for e in v_miss["errors"])

    # Real lexicon with placeholders must export wake reply binding + advance music binding
    lex = json.loads((ROOT / "voice" / "lexicon.json").read_text(encoding="utf-8"))
    out_file = tmp_path / "with_audio.json"
    res = export_su03t_project(lex, out_path=out_file, enable_self_study=False)
    assert res["ok"] is True
    binding_path = Path(res["audio_binding_json"])
    assert binding_path.is_file()
    assert binding_path.resolve() == (OUT_DIR / "audio_binding.json").resolve()
    purposes = {b["purpose"] for b in res["audio_binding"]["bindings"]}
    assert "reply" in purposes and "music" in purposes
    wake_binds = [b for b in res["audio_binding"]["bindings"] if b["purpose"] == "reply" and b["kind"] == "wake"]
    assert wake_binds and wake_binds[0]["local_file"] == "sounds/live_yaru.mp3"
    music_binds = [b for b in res["audio_binding"]["bindings"] if b["purpose"] == "music"]
    assert any("matcha_like" in b["local_file"] for b in music_binds)

    cmd = json.loads(json.loads(out_file.read_text(encoding="utf-8"))["_ver_list"][0]["cmd"])
    advance = next(w for w in cmd["cmdWord"] if "\u4f60\u559c\u6b22\u4ec0\u4e48" in w["word"])
    assert "\u914d\u4e50" in advance["reply"] or advance["reply"]  # music binding token or text

    uploaded = save_uploaded_sound("unit_clip.wav", b"RIFF" + b"\x00" * 40)
    assert uploaded["ref"].startswith("sounds/")
    assert (ROOT / "voice" / uploaded["ref"]).is_file()
    (ROOT / "voice" / uploaded["ref"]).unlink()


def test_voice_sounds_http_api():
    import threading
    import urllib.error
    import urllib.request

    from sim.server import Handler, ThreadingHTTPServer, Panel

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    Handler.panel = Panel()
    port = server.server_address[1]
    t = threading.Thread(target=server.serve_forever, daemon=True)
    t.start()
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/voice/sounds", timeout=5) as r:
            data = json.loads(r.read().decode("utf-8"))
        assert data["ok"] is True
        assert any(s["name"] == "live_yaru.mp3" for s in data["sounds"])
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/voice/sounds/live_yaru.mp3", timeout=5) as r:
            body = r.read()
        assert len(body) > 1000  # mp3 payload
        # Upload tiny wav
        payload = json.dumps(
            {
                "filename": "panel_upload_test.wav",
                "data_b64": base64.b64encode(b"RIFF" + b"\x00" * 60).decode("ascii"),
            }
        ).encode("utf-8")
        req = urllib.request.Request(
            f"http://127.0.0.1:{port}/voice/sounds/upload",
            data=payload,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=5) as r:
            up = json.loads(r.read().decode("utf-8"))
        assert up["ok"] is True
        uploaded = ROOT / "voice" / up["ref"]
        assert uploaded.is_file()
        uploaded.unlink()
    finally:
        server.shutdown()


def test_su03t_flash_antibrick_and_plan():
    from voice.su03t_flash import list_su03t_firmwares, prepare_flash_plan, validate_su03t_update_bin

    fws = list_su03t_firmwares()
    assert any(f["ok"] and "_update" in f["name"] for f in fws)

    # Anti-brick guard MUST reject non-*_update.bin programmer image
    stock_base = next(
        (ROOT / name for name in ("参考资料", "1779162144796820") if (ROOT / name).is_dir()),
        ROOT / "参考资料",
    )
    stock_release = next(stock_base.rglob("jx_su_03t_release.bin"))
    bad = validate_su03t_update_bin(stock_release)
    assert bad["ok"] is False
    assert any("ANTI-BRICK" in e for e in bad["errors"])

    # Valid *_update.bin produces verified non-auto-flashing plan
    plan = prepare_flash_plan(stage_tool=False)
    assert plan["ok"] is True
    assert plan["auto_flashed"] is False
    assert "SU03T_B7" in plan["wiring_h4_download_header"]


def test_stm32_voice_map_header_and_http_su03t_endpoints():
    import urllib.request
    from voice.gen_firmware_table import render_voice_map_header

    hdr = render_voice_map_header()
    assert "kVoiceLexiconMap[]" in hdr
    assert "0x33U" in hdr and "0x40U" in hdr

    sim_server.Handler.panel = sim_server.Panel()
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), sim_server.Handler)
    port = httpd.server_address[1]
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/voice/su03t/status", timeout=5) as r:
            st = json.loads(r.read().decode("utf-8"))
        assert st["ok"] is True
        assert len(st["firmwares"]) >= 1

        req = urllib.request.Request(
            f"http://127.0.0.1:{port}/voice/su03t/flash",
            data=json.dumps({"stage_tool": False, "launch": False}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=5) as r:
            fl = json.loads(r.read().decode("utf-8"))
        assert fl["ok"] is True
        assert fl["auto_flashed"] is False
    finally:
        httpd.shutdown()
        httpd.server_close()


def test_petaction_timeline_fidelity_all_15_modes():
    import sim.contract as contract
    from sim.world import World

    mode_map = contract.mode_to_action()
    assert len(mode_map) == 15  # 0..13 official + 14 custom Action_Guitar

    # Continuous while-loops vs one-shot postures
    loop_modes = {4, 5, 6, 7, 8, 9, 13, 14}
    for mode, name in mode_map.items():
        sc = contract.action_script(name)
        assert sc["loops_forever"] is (mode in loop_modes), f"{name} loops_forever mismatch"
        if mode in loop_modes:
            assert len(sc["loop_frames"]) >= 2, f"{name} missing loop_frames"
        else:
            assert len(sc["setup_frames"]) >= 2, f"{name} missing setup_frames"

    # Diagonal trot pairs in Action_advance (FR=2 + RL=3, then FL=1 + RR=4)
    adv = contract.action_script("Action_advance")
    assert adv["loop_frames"][0]["set"] == {"2": 45, "3": 45}
    assert adv["loop_frames"][0]["delay_var"] == "SpeedDelay"
    assert adv["loop_frames"][1]["set"] == {"1": 135, "4": 135}

    # Action_Swing sweeps all 4 legs in parallel
    sw = contract.action_script("Action_Swing")
    assert sw["loop_frames"][0]["kind"] == "sweep"
    assert sw["loop_frames"][0]["channels"] == ["1", "2", "3", "4"]

    # Action_Hello sits back on rear legs (3,4) and waves front-right paw (2)
    hi = contract.action_script("Action_Hello")
    assert hi["setup_frames"][0]["set"] == {"3": 20, "4": 45}
    assert hi["loop_frames"][0]["channels"] == ["2"]

    # Action_Guitar (custom_actions.c) mirrors Hello: sit, hold paw 1, strum paw 2 forever
    gt = contract.action_script("Action_Guitar")
    assert contract.mode_to_action()[14] == "Action_Guitar"
    assert gt["loops_forever"] is True
    assert gt["setup_frames"][0]["set"] == {"3": 20, "4": 20}
    assert gt["setup_frames"][1]["set"] == {"1": 60}
    assert gt["loop_frames"][0]["channels"] == ["2"]

    # JumpU (0x41) / JumpD (0x42) execute single branch and auto-transition back to upright
    w = World()
    w.power_on()
    res_u = w.bluetooth(b"\x41")  # JumpU
    assert res_u["script"]["next_mode"] == 2
    assert len(res_u["script"]["post_frames"]) == 2
    assert [w.legs[i].angle for i in (1, 2, 3, 4)] == [90, 90, 90, 90]

    res_d = w.bluetooth(b"\x42")  # JumpD
    assert res_d["script"]["next_mode"] == 12
    assert len(res_d["script"]["post_frames"]) == 2
    assert [w.legs[i].angle for i in (1, 2, 3, 4)] == [90, 90, 90, 90]

    # Speed adjustments 0x38 / 0x39 match BlueTooth.c
    assert w.speed_delay == 200
    w.bluetooth(b"\x38")
    assert w.speed_delay == 180
    assert w.swing_delay == 6
    w.bluetooth(b"\x39")
    assert w.swing_delay == 5


def test_web_3d_leg_topology_and_firmware_safety_guards():
    import re

    html = (ROOT / "sim" / "web" / "index.html").read_text(encoding="utf-8")
    # Head is +Z, top is -Y, dog's own left is +X, right is -X:
    # 1=FL(+1,+78), 2=FR(-1,+78), 3=RL(+1,-78), 4=RR(-1,-78)
    # WebGL twin: head at -X, so front legs (1,2) sit at x=-pivotX and rear legs (3,4) at x=+pivotX;
    # channel 1/3 are on the +Z side, 2/4 on the -Z side (same topology as the old CSS rig).
    assert re.search(r"const chans = \[\[1, -px, lz\], \[2, -px, -lz\], \[3, px, lz\], \[4, px, -lz\]\];", html)
    assert "function twinRender()" in html
    assert "updateBodyKinematics()" in html
    assert "runFrame(" in html

    # Firmware cooperative Delay_ms + hardware CCR readback
    fw_c = (ROOT / "firmware" / "src" / "ai_protocol.c").read_text(encoding="utf-8")
    assert "void Delay_ms(uint32_t xms)" in fw_c
    assert "ai_sync_angles_from_pwm()" in fw_c
    assert "TIM2->CCR2" in fw_c and "TIM3->CCR1" in fw_c


def test_create_custom_face_and_custom_voice_command_end_to_end():
    import urllib.request

    lex_path = ROOT / "voice" / "lexicon.json"
    orig_lex_bytes = lex_path.read_bytes()
    vmap_path = ROOT / "firmware" / "src" / "voice_map.h"
    orig_vmap_bytes = vmap_path.read_bytes()

    sim_server.Handler.panel = sim_server.Panel()
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), sim_server.Handler)
    port = httpd.server_address[1]
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()

    def post(path: str, payload: dict) -> dict:
        req = urllib.request.Request(
            f"http://127.0.0.1:{port}{path}",
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=5) as r:
            return json.loads(r.read().decode("utf-8"))

    def get(path: str) -> dict:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}{path}", timeout=5) as r:
            return json.loads(r.read().decode("utf-8"))

    created_name = None
    try:
        # 1. Create a brand-new custom OLED face (heart/smile pixels)
        pixels = [[1 if (20 <= y <= 44 and 40 <= x <= 88) else 0 for x in range(128)] for y in range(64)]
        c_res = post("/oled/create", {"name": "test_wink_ci", "pixels": pixels})
        assert c_res["ok"] is True
        assert c_res["name"] == "Face_test_wink_ci"
        assert c_res["mode"] >= 7
        created_name = c_res["name"]
        custom_mode = c_res["mode"]

        # Verify custom_faces.h updated for STM32 compilation
        cf_hdr = (ROOT / "firmware" / "src" / "custom_faces.h").read_text(encoding="utf-8")
        assert "Face_test_wink_ci" in cf_hdr
        assert f"case {custom_mode}U:" in cf_hdr

        # Preview the custom face via /act kind=face and fetch /face/Face_test_wink_ci
        f_res = post("/act", {"kind": "face", "face": created_name})
        assert f_res["face"] == created_name
        img_res = get(f"/face/{created_name}")
        assert img_res["png"].startswith("data:image/png;base64,")

        # 2. Add a brand-new custom voice command bound to Action_sit (1) + custom face
        st = get("/state")
        lex = json.loads(json.dumps(st["lexicon"]))
        lex["items"].append(
            {
                "id": 99,
                "kind": "command",
                "phrases": ["\u6bd4\u5fc3\u6d4b\u8bd5"],
                "reply": "\u55b5\u55b5",
                "serial": "D",
                "sign": 1,
                "face_mode": custom_mode,
            }
        )
        vf = post("/virtual_flash", {"lexicon": lex})
        assert "lexicon.json" in vf["changed"]
        assert "voice_map.h" in vf["changed"]
        assert "0x44U" in vmap_path.read_text(encoding="utf-8")

        # 3. Wake dog and trigger the new voice command -> sits AND shows custom face!
        post("/act", {"kind": "hear", "text": "Rana Chan"})
        hr = post("/act", {"kind": "hear", "text": "\u6bd4\u5fc3\u6d4b\u8bd5"})
        assert hr["moved"] is True
        assert hr["action"] == "Action_sit"
        assert hr["reply"] == "\u55b5\u55b5"
        st2 = get("/state")
        assert st2["face"] == created_name
        assert st2["angles"]["fl"] == 90 and st2["angles"]["rl"] == 20

        # 4. Delete the temporary custom face cleanly
        d_res = post("/oled/delete", {"name": created_name})
        assert d_res["ok"] is True
        created_name = None
    finally:
        if created_name:
            try:
                post("/oled/delete", {"name": created_name})
            except Exception:
                pass
        lex_path.write_bytes(orig_lex_bytes)
        vmap_path.write_bytes(orig_vmap_bytes)
        httpd.shutdown()
        httpd.server_close()


def test_guitar_voice_and_bluetooth_dispatch_and_pose_is_safe():
    from sim.world import World

    w = World()
    w.power_on()
    res = w.bluetooth(b"E")
    assert res["action"] == "Action_Guitar"
    assert res["script"]["loops_forever"] is True
    assert res["action_music"] == "sounds/guitar_solo.mp3"
    assert res["uart_frame"] == "AA 55 C5 55 AA"
    assert w.face == "Face_rana_guitar"  # dedicated Raana guitar face
    # Command without bound audio emits no SU-03T UART trigger frame
    sit = w.bluetooth(b"\x30")
    assert sit["action"] == "Action_sit"
    assert sit["uart_frame"] is None and sit["reply_audio"] is None and sit["action_music"] is None
    # Every pose the strum passes through must be reachable on the real mechanism
    spec, cal = load_spec(), load_calibration()
    for strum in (20, 45, 70):
        res = validate_pose(
            {"fl": 60, "fr": strum, "rl": 20, "rr": 20, "tail": 90},
            spec=spec,
            calibration=cal,
        )
        assert res.ok is True, (strum, res.errors)


def test_rana_name_and_touch_behaviour():
    from sim.world import World

    w = World()
    w.power_on()
    # Name call needs wake first (SU-03T command words only work after the wake word)
    asleep = w.hear("Rana", 1.0)
    assert asleep["reason"] == "asleep" and asleep["reply_audio"] is None
    wake = w.hear("Rana Chan", 2.0)
    assert wake["reply"] == "\u6765\u6f14\u51fa\u5427"
    assert wake["reply_audio"] == "sounds/live_yaru.mp3"
    assert wake["moved"] is True and wake["action"] == "Action_upright"  # wake stands the cat up
    for phrase in ("Rana", "rana", "\u62c9\u5a1c"):
        assert w.hear("\u8db4\u4e0b", 2.5)["action"] == "Action_getdowm"  # lie down first
        r = w.hear(phrase, 3.0)
        assert r["reply_audio"] == "sounds/hungry.mp3", phrase
        assert r["moved"] is True and r["action"] == "Action_upright", phrase  # name call stands up
    assert w.face == "Face_rana_hungry"
    assert w.hear("Rana Chan", 3.5)["action"] == "Action_upright"
    assert w.face == "Face_eyes"
    miao = w.hear("\u55b5\u55b5", 3.6)
    assert miao["action"] == "FaceOnly" and w.face == "Face_rana_miao"
    nm = w.hear("\u4f60\u7684\u540d\u5b57\u662f\u4ec0\u4e48", 3.7)
    assert nm["action"] == "FaceOnly" and w.face == "Face_rana_name"

    # Touch (PA7): face + serial frame + matcha clip, then cooldown, and nothing when MCU is off
    t1 = w.touch(10.0)
    assert t1["touched"] is True
    assert t1["reply_audio"] == "sounds/matcha_candy.mp3"
    assert t1["uart_frame"] == "AA 55 81 55 AA"
    assert w.face == w.faces[4]
    t2 = w.touch(10.5)
    assert t2["touched"] is False and t2["reason"] == "cooldown"
    t3 = w.touch(12.0)
    assert t3["touched"] is True
    w.logic_5v = False
    w.power_on()
    assert w.touch(30.0)["reason"] == "mcu_off"


def test_touch_act_endpoint_respects_control_mode():
    from sim.server import Panel

    panel = Panel()
    panel.act({"kind": "power", "rail": "logic", "on": True})
    panel.act({"kind": "power", "rail": "servo", "on": True})
    res = panel.act({"kind": "touch"})
    assert res["touched"] is True and res["reply_audio"] == "sounds/matcha_candy.mp3"
    panel.act({"kind": "estop"})
    res = panel.act({"kind": "touch"})
    assert res["touched"] is False and res["reason"] == "control_estop"


def test_lexicon_touch_block_validates_and_exports_binding_and_header():
    import copy

    from voice.gen_firmware_table import render_voice_map_header
    from voice.su03t_project import build_audio_binding, validate_lexicon

    lex = json.loads((ROOT / "voice" / "lexicon.json").read_text(encoding="utf-8"))
    assert validate_lexicon(lex)["ok"] is True
    binds = build_audio_binding(lex)["bindings"]
    touch = [b for b in binds if b["purpose"] == "touch"]
    assert len(touch) == 1 and touch[0]["binding_word"] == "\u5403\u62b9\u8336\u7cd6"
    assert touch[0]["local_file"] == "sounds/matcha_candy.mp3"
    header = render_voice_map_header(lex)
    assert "#define TOUCH_ENABLED 1" in header and "0xAAU, 0x55U, 0x81U, 0x55U, 0xAAU" in header
    assert "0x45U, 0x000EU" in header  # guitar byte 'E' -> Action_Mode 14

    bad = copy.deepcopy(lex)
    bad["touch"]["reply_audio"] = "sounds/nope_missing.mp3"
    assert validate_lexicon(bad)["ok"] is False
    bad = copy.deepcopy(lex)
    bad["touch"]["cooldown_ms"] = 5
    assert validate_lexicon(bad)["ok"] is False
    no_touch = copy.deepcopy(lex)
    del no_touch["touch"]
    assert "#define TOUCH_ENABLED 0" in render_voice_map_header(no_touch)


def test_virtual_flash_edit_of_custom_action_keeps_following_functions(tmp_path, monkeypatch):
    sys.path.insert(0, str(ROOT / "sim"))
    import contract
    import virtual_flash as vf

    src = (ROOT / "firmware" / "src" / "custom_actions.c").read_text(encoding="utf-8")
    fake = tmp_path / "custom_actions.c"
    fake.write_text(src + "\nvoid Action_Extra(void)\n{\n\tServo_Angle1(10);\n}\n", encoding="utf-8")
    monkeypatch.setattr(contract, "CUSTOM_ACTIONS_C", fake)
    vf.apply(vf.Patch(poses={"Action_Guitar": {"angles": {"1": 55}}}))
    out = fake.read_text(encoding="utf-8")
    assert "Servo_Angle1(55)" in out
    assert "void Action_Extra(void)" in out and "Servo_Angle1(10)" in out


def test_voice_feedback_audio_does_not_delay_serial_action(monkeypatch):
    """Sound and motion start together: the serial byte must not wait for the clip to finish."""
    import time as _time

    sys.path.insert(0, str(ROOT / "voice"))
    import dog_voice
    from engine import Engine

    played: list[str] = []

    def slow_play(ref: str) -> bool:
        _time.sleep(0.4)  # stand-in for a 0.4 s clip
        played.append(ref)
        return True

    sent: list[tuple[str, float]] = []

    class FakePort:
        def write(self, data):
            sent.append(("serial", _time.monotonic()))

        def flush(self):
            pass

    monkeypatch.setattr(dog_voice, "_play_audio_ref", slow_play)
    engine = Engine.from_lexicon()
    engine.feed("Rana Chan", _time.time())  # wake (_handle uses time.time())
    t0 = _time.monotonic()
    dog_voice._handle(engine, "\u4f60\u559c\u6b22\u4ec0\u4e48", FakePort(), None, lambda text: None)
    serial_at = sent[0][1] - t0
    assert serial_at < 0.2, f"serial byte waited {serial_at:.2f}s for the audio"
    # the music still plays, after the call returns, on the feedback thread
    for th in __import__("threading").enumerate():
        if th.name == "voice-feedback":
            th.join(timeout=2)
    assert "sounds/matcha_like.mp3" in played
