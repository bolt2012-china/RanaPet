"""CleverDog MCP Server (mcp 2.x MCPServer).

Exposes hardware digital-twin introspection, kinematic safety validation,
real-time servo/action/OLED actuation, ESTOP/watchdog controls, and
sim-gated firmware build/verification tools over MCP stdio (or HTTP).

Environment variables:
  CLEVERDOG_BACKEND : sim | http | loopback | serial  (default: sim)
  CLEVERDOG_URL     : HTTP simulator URL              (default: http://127.0.0.1:8765)
  CLEVERDOG_PORT    : Serial port, e.g. COM5          (required for serial backend)
  CLEVERDOG_BAUD    : Serial baud rate                (default: 115200)
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
from typing import Any

from mcp.server.mcpserver import MCPServer

from hardware import load_calibration, load_spec
from hardware.kinematics import validate_pose
from sdk.dog import CleverDog
from sdk.safety import SafetyError

ROOT = Path(__file__).resolve().parent.parent
CAD_SHELL_PATH = ROOT / "hardware" / "cad_shell.json"


def _connect_from_env(backend: str | None = None, **kwargs: Any) -> CleverDog:
    be = (backend or os.environ.get("CLEVERDOG_BACKEND", "sim")).strip().lower()
    if be == "http":
        url = kwargs.get("base_url") or os.environ.get("CLEVERDOG_URL", "http://127.0.0.1:8765")
        return CleverDog.connect("http", base_url=url)
    if be == "serial":
        port = kwargs.get("port") or os.environ.get("CLEVERDOG_PORT", "")
        baud = int(kwargs.get("baud") or os.environ.get("CLEVERDOG_BAUD", "115200"))
        if not port:
            raise ValueError("CLEVERDOG_PORT must be set when CLEVERDOG_BACKEND=serial")
        return CleverDog.connect("serial", port=port, baud=baud)
    return CleverDog.connect(be, **kwargs)


def create_server(backend: str | None = None, **connect_kwargs: Any) -> MCPServer:
    dog = _connect_from_env(backend=backend, **connect_kwargs)

    mcp = MCPServer(
        name="cleverdog",
        title="CleverDog STM32 Desktop Pet Hardware Interface",
        description=(
            "Digital-twin and physical STM32F103C8T6 quadruped robot dog interface "
            "with kinematic collision protection, real-time 5-servo & SH1106 OLED control, "
            "watchdog/ESTOP safety, and firmware verification loop."
        ),
        instructions=(
            "Always inspect hardware spec or call check_pose_safety before extreme servo moves. "
            "If emergency_stop is triggered, call resume before issuing new motion commands. "
            "Never claim hardware was flashed; flash_firmware_plan only prepares a verified plan."
        ),
    )

    # ---------- MCP Resources ----------

    @mcp.resource("cleverdog://spec", mime_type="application/json")
    def resource_spec() -> str:
        """Complete single-source-of-truth hardware specification (pins, PWM, protocol, limits)."""
        return json.dumps(load_spec(), ensure_ascii=False, indent=2)

    @mcp.resource("cleverdog://calibration", mime_type="application/json")
    def resource_calibration() -> str:
        """Per-servo trim offsets and software angle limits."""
        return json.dumps(load_calibration(), ensure_ascii=False, indent=2)

    @mcp.resource("cleverdog://state", mime_type="application/json")
    def resource_state() -> str:
        """Current live state (control mode, action, face, 5 servo angles, safety clearance)."""
        return json.dumps(dog.get_state(), ensure_ascii=False, indent=2)

    @mcp.resource("cleverdog://cad", mime_type="application/json")
    def resource_cad() -> str:
        """Extracted STEP mechanical shell metadata and bounding dimensions in mm."""
        if CAD_SHELL_PATH.is_file():
            raw = json.loads(CAD_SHELL_PATH.read_text(encoding="utf-8"))
            summary = {
                "source": raw.get("source"),
                "bbox_min_mm": raw.get("bbox_min_mm"),
                "bbox_max_mm": raw.get("bbox_max_mm"),
                "size_mm": raw.get("size_mm"),
                "vertex_count": raw.get("vertex_count"),
                "total_straight_edges": raw.get("total_straight_edges"),
            }
        else:
            summary = {"available": False}
        return json.dumps(summary, ensure_ascii=False, indent=2)

    # ---------- Read-only Perception Tools ----------

    @mcp.tool()
    def ping() -> dict[str, Any]:
        """Ping the active CleverDog backend and return protocol version and capabilities."""
        return dog.ping()

    @mcp.tool()
    def get_hardware_spec() -> dict[str, Any]:
        """Return the digitized hardware specification (MCU, servos, OLED, UARTs, protocol, safety)."""
        return dog.get_spec()

    @mcp.tool()
    def get_state() -> dict[str, Any]:
        """Return live telemetry: control_mode, action_mode, face_mode, 5 servo angles, safety check."""
        return dog.get_state()

    @mcp.tool()
    def list_actions_and_faces() -> dict[str, Any]:
        """List all 15 built-in single-byte actions (0x29..0x43) and 7 OLED faces (0..6)."""
        return {
            "actions": dog.list_actions(),
            "faces": dog.list_faces(),
        }

    @mcp.tool()
    def get_calibration() -> dict[str, Any]:
        """Return current per-servo trim offsets and min/max soft limits."""
        return dog.get_calibration()

    @mcp.tool()
    def check_pose_safety(
        fl: int | None = None,
        fr: int | None = None,
        rl: int | None = None,
        rr: int | None = None,
        tail: int | None = None,
        duration_ms: int = 200,
    ) -> dict[str, Any]:
        """Validate a 5-servo pose against soft limits, leg-tip collision clearance, and power ramp rules."""
        angles = {k: v for k, v in [("fl", fl), ("fr", fr), ("rl", rl), ("rr", rr), ("tail", tail)] if v is not None}
        return dog.check_pose(angles, duration_ms=duration_ms).to_dict()

    # ---------- Real-time Control Tools ----------

    @mcp.tool()
    def execute_action(cmd: str) -> dict[str, Any]:
        """Run a built-in action by hex code ('0x29'..'0x43') or name ('stand', 'sit', 'forward', 'wag_tail', 'hello', etc.)."""
        return dog.execute_action(cmd)

    @mcp.tool()
    def speak_voice_command(phrase: str) -> dict[str, Any]:
        """Simulate an SU-03T voice utterance via voice/lexicon.json and execute the matching action."""
        return dog.hear(phrase)

    @mcp.tool()
    def set_servos(
        fl: int | None = None,
        fr: int | None = None,
        rl: int | None = None,
        rr: int | None = None,
        tail: int | None = None,
        duration_ms: int = 200,
    ) -> dict[str, Any]:
        """Directly command one or more servos (0..180 deg) with kinematic collision guard & smooth ramp."""
        angles = {k: v for k, v in [("fl", fl), ("fr", fr), ("rl", rl), ("rr", rr), ("tail", tail)] if v is not None}
        if not angles:
            return {"ok": False, "error": "Provide at least one servo angle (fl, fr, rl, rr, tail)."}
        try:
            return dog.set_servos(angles, duration_ms=duration_ms)
        except (SafetyError, RuntimeError, ValueError) as exc:
            return {"ok": False, "error": str(exc)}

    @mcp.tool()
    def play_sequence(steps: list[dict[str, Any]]) -> dict[str, Any]:
        """Play a multi-step choreography. Every step is pre-validated (Sim-Gate) before any motion starts.

        Each step accepts: angles ({fl,fr,rl,rr,tail}), duration_ms (int), optional face (int|str), optional oled_text (str).
        """
        try:
            return dog.play_sequence(steps)
        except (SafetyError, RuntimeError, ValueError) as exc:
            return {"ok": False, "error": str(exc)}

    @mcp.tool()
    def set_face(face: int | str) -> dict[str, Any]:
        """Switch the 1.3-inch SH1106 OLED expression (0..6 or name: sleep, stare, happy, mania, very_happy, eyes, hello)."""
        try:
            return dog.set_face(face)
        except (RuntimeError, ValueError) as exc:
            return {"ok": False, "error": str(exc)}

    @mcp.tool()
    def draw_oled_text(
        text: str,
        x: int = 0,
        y: int = 24,
        font: int = 8,
        clear: bool = True,
    ) -> dict[str, Any]:
        """Render ASCII text onto the 128x64 OLED display (font=8 for 8x16, font=6 for 6x8)."""
        try:
            return dog.draw_oled_text(text=text, x=x, y=y, font=font, clear=clear)
        except (RuntimeError, ValueError) as exc:
            return {"ok": False, "error": str(exc)}

    @mcp.tool()
    def set_calibration(
        trims: dict[str, int] | None = None,
        soft_limits: dict[str, list[int]] | None = None,
        persist: bool = False,
    ) -> dict[str, Any]:
        """Update servo zero-trim offsets (-30..30 deg) and soft angle limits; set persist=True to write hardware/calibration.json."""
        try:
            return dog.set_calibration(trims=trims, soft_limits=soft_limits, persist=persist)
        except (RuntimeError, ValueError) as exc:
            return {"ok": False, "error": str(exc)}

    @mcp.tool()
    def set_watchdog(timeout_ms: int) -> dict[str, Any]:
        """Configure AI direct-control heartbeat watchdog timeout in ms (0 disables; recommended 3000..10000)."""
        try:
            return dog.set_watchdog(timeout_ms)
        except (RuntimeError, ValueError) as exc:
            return {"ok": False, "error": str(exc)}

    @mcp.tool()
    def emergency_stop(release_pwm: bool = True) -> dict[str, Any]:
        """Immediately enter ESTOP, lock out all motion commands, display ESTOP on OLED, and optionally release PWM torque."""
        return dog.emergency_stop(release_pwm=release_pwm)

    @mcp.tool()
    def resume() -> dict[str, Any]:
        """Clear ESTOP lock and return the robot dog to safe neutral stand."""
        return dog.resume()

    # ---------- Development & Verification Loop Tools ----------

    @mcp.tool()
    def patch_firmware_pose(
        action: str,
        fl: int,
        fr: int,
        rl: int,
        rr: int,
        tail: int | None = None,
        dry_run: bool = True,
    ) -> dict[str, Any]:
        """Safely preview or apply a pose update to official PetAction.c (gated by kinematic safety check).

        Defaults to dry_run=True. Set dry_run=False only when ready to modify PetAction.c (auto-backup created).
        """
        pose = {"fl": fl, "fr": fr, "rl": rl, "rr": rr}
        if tail is not None:
            pose["tail"] = tail
        chk = validate_pose(pose, spec=load_spec(), calibration=load_calibration()).to_dict()
        if not chk["ok"]:
            return {"ok": False, "blocked_by_safety": True, "safety": chk}
        if dry_run:
            return {
                "ok": True,
                "dry_run": True,
                "action": action,
                "pose": pose,
                "safety": chk,
                "note": "Safety check passed. Call again with dry_run=False to patch PetAction.c.",
            }
        from sim import virtual_flash

        res = virtual_flash.patch_pose(action, pose)
        return {"ok": True, "dry_run": False, "patch": res, "safety": chk}

    @mcp.tool()
    def run_sim_verification() -> dict[str, Any]:
        """Run the full headless simulator regression suite (sim/run_scenarios.py)."""
        return dog.run_sim_verification()

    @mcp.tool()
    def build_firmware(env: str = "genericSTM32F103C8") -> dict[str, Any]:
        """Compile STM32 firmware with PlatformIO ('genericSTM32F103C8' AI-Bridge or 'official_stock')."""
        return dog.build_firmware(env=env)

    @mcp.tool()
    def flash_firmware_plan(env: str = "genericSTM32F103C8") -> dict[str, Any]:
        """Prepare a verified flashing plan without touching physical hardware automatically."""
        fw_dir = ROOT / "firmware"
        bin_path = fw_dir / ".pio" / "build" / env / "firmware.bin"
        elf_path = fw_dir / ".pio" / "build" / env / "firmware.elf"
        return {
            "ok": bin_path.is_file(),
            "auto_flashed": False,
            "env": env,
            "artifact_exists": bin_path.is_file(),
            "firmware_bin": str(bin_path),
            "firmware_bin_bytes": bin_path.stat().st_size if bin_path.is_file() else 0,
            "firmware_elf": str(elf_path),
            "recommended_command": f"cd {fw_dir} ; pio run -e {env} -t upload",
            "pre_flash_checklist": [
                "Disconnect or power off 5V servo rail if robot is resting on desk.",
                "Connect ST-Link V2 to SWDIO / SWCLK / GND / 3.3V.",
                "Verify run_sim_verification() and build_firmware() succeeded first.",
                "After flash, test ping() and get_state() over USART3 @ 115200 before enabling servos.",
            ],
        }

    # ---------- SU-03T Voice Configuration & Flash Loop Tools ----------

    @mcp.tool()
    def get_voice_lexicon() -> dict[str, Any]:
        """Read voice/lexicon.json (wake words, command phrases, replies, UART1 serial bytes) and validate it."""
        from voice.su03t_project import LEXICON_PATH, validate_lexicon

        lex = json.loads(LEXICON_PATH.read_text(encoding="utf-8"))
        return {"ok": True, "path": str(LEXICON_PATH), "lexicon": lex, "validation": validate_lexicon(lex)}

    @mcp.tool()
    def update_voice_lexicon(
        wake_words: list[str] | None = None,
        wake_reply: str | None = None,
        wake_timeout_sec: int | None = None,
        items: list[dict[str, Any]] | None = None,
        sync_stm32_header: bool = True,
        dry_run: bool = True,
    ) -> dict[str, Any]:
        """Update SU-03T wake words, commands, replies, or serial bytes in voice/lexicon.json.

        Defaults to dry_run=True to validate first. Set dry_run=False to write voice/lexicon.json
        (with automatic .bak backup) and optionally regenerate firmware/src/voice_map.h.
        """
        import shutil
        from voice.gen_firmware_table import generate_voice_map
        from voice.su03t_project import LEXICON_PATH, validate_lexicon

        lex = json.loads(LEXICON_PATH.read_text(encoding="utf-8"))
        if items is not None:
            lex["items"] = items
        if wake_words is not None:
            cleaned = [str(w).strip() for w in wake_words if str(w).strip()]
            wake_found = False
            for it in lex["items"]:
                if it.get("kind") == "wake":
                    it["phrases"] = cleaned
                    if wake_reply is not None:
                        it["reply"] = str(wake_reply)
                    wake_found = True
                    break
            if not wake_found:
                lex["items"].insert(
                    0,
                    {
                        "id": 0,
                        "kind": "wake",
                        "phrases": cleaned,
                        "reply": wake_reply if wake_reply is not None else "",
                        "serial": None,
                        "sign": None,
                    },
                )
        elif wake_reply is not None:
            for it in lex["items"]:
                if it.get("kind") == "wake":
                    it["reply"] = str(wake_reply)
                    break

        if wake_timeout_sec is not None:
            lex["wake_timeout_sec"] = int(wake_timeout_sec)

        val = validate_lexicon(lex)
        if not val["ok"]:
            return {"ok": False, "validation": val}
        if dry_run:
            return {
                "ok": True,
                "dry_run": True,
                "validation": val,
                "lexicon_preview": lex,
                "note": "Validation passed. Call with dry_run=False to save voice/lexicon.json.",
            }

        bak = LEXICON_PATH.with_suffix(".json.bak")
        if LEXICON_PATH.is_file() and not bak.is_file():
            shutil.copy2(LEXICON_PATH, bak)
        LEXICON_PATH.write_text(json.dumps(lex, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        stm32_sync = generate_voice_map() if sync_stm32_header else None
        return {
            "ok": True,
            "dry_run": False,
            "path": str(LEXICON_PATH),
            "validation": val,
            "stm32_voice_map": stm32_sync,
        }

    @mcp.tool()
    def export_su03t_project(
        enable_self_study: bool = False,
        volume: int | None = None,
        speed: int | None = None,
        sensitivity: str = "middle",
    ) -> dict[str, Any]:
        """Export voice/lexicon.json to an importable smartpi.cn SU-03T project JSON.

        Set enable_self_study=True to turn on SU-03T's built-in offline voice self-learning so you
        can retrain wake/command words directly by speaking after flashing once.
        """
        from voice.su03t_project import export_su03t_project as _export

        return _export(
            enable_self_study=enable_self_study,
            volume=volume,
            speed=speed,
            sensitivity=sensitivity,
        )

    @mcp.tool()
    def list_su03t_firmwares_and_ports() -> dict[str, Any]:
        """List local SU-03T *_update.bin firmware files (custom + official stock) and Windows COM ports."""
        from voice.su03t_flash import list_serial_ports, list_su03t_firmwares

        return {
            "ok": True,
            "firmwares": list_su03t_firmwares(),
            "ports": list_serial_ports(),
        }

    @mcp.tool()
    def su03t_flash_plan(
        bin_path: str | None = None,
        com_port: str | None = None,
        stage_tool: bool = False,
    ) -> dict[str, Any]:
        """Validate a SU-03T *_update.bin image (anti-brick guard) and prepare the official UniOneUpdateTool flash plan.

        Never flashes hardware automatically. Set stage_tool=True to unpack UniOneUpdateTool and pre-write unionedebug.ini.
        """
        from voice.su03t_flash import prepare_flash_plan

        return prepare_flash_plan(bin_path=bin_path, com_port=com_port, stage_tool=stage_tool)

    return mcp


def main() -> None:
    parser = argparse.ArgumentParser(description="CleverDog MCP Server")
    parser.add_argument("--backend", default=None, help="sim | http | loopback | serial")
    parser.add_argument("--url", default=None, help="HTTP simulator URL (for --backend http)")
    parser.add_argument("--port", default=None, help="Serial port e.g. COM5 (for --backend serial)")
    parser.add_argument("--baud", type=int, default=115200, help="Serial baud rate")
    parser.add_argument("--transport", default="stdio", choices=["stdio", "sse", "streamable-http"])
    args = parser.parse_args()

    kwargs: dict[str, Any] = {}
    if args.url:
        kwargs["base_url"] = args.url
    if args.port:
        kwargs["port"] = args.port
        kwargs["baud"] = args.baud

    server = create_server(backend=args.backend, **kwargs)
    server.run(transport=args.transport)


if __name__ == "__main__":
    main()
