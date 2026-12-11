"""Official SU-03T serial flash tool (UniOneUpdateTool / Hummingbird-M) manager.

Features:
- Unpacks 1779162144796820/??????/???????????.zip into voice/tools/ on demand
- Discovers local *_update.bin firmware images (stock + custom voice/firmware/)
- Strictly rejects non-*_update.bin programmer images to prevent non-booting bricks
- Lists Windows COM ports (via pyserial or winreg fallback, zero external deps required)
- Auto-configures unionedebug.ini and stages the chosen *_update.bin as uni_app_release_update.bin
- Safe plan mode (for AI/MCP) vs explicit launch mode (for user-triggered flashing)
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
VOICE_DIR = ROOT / "voice"
TOOLS_DIR = VOICE_DIR / "tools" / "Hummingbird-M-Update-Tool"
CUSTOM_FW_DIR = VOICE_DIR / "firmware"


def _find_flash_tool_zip() -> Path:
    for base_name in ("参考资料", "1779162144796820"):
        base = ROOT / base_name
        if not base.is_dir():
            continue
        for p in base.rglob("*.zip"):
            try:
                with zipfile.ZipFile(p) as z:
                    if any("UniOneUpdateTool.exe" in n for n in z.namelist()):
                        return p
            except Exception:
                continue
    raise FileNotFoundError("Official UniOneUpdateTool zip archive not found under 参考资料/ or 1779162144796820/")


def ensure_flash_tool_extracted() -> Path:
    """Extract UniOneUpdateTool.exe into voice/tools/Hummingbird-M-Update-Tool/ if not already present."""
    exe = TOOLS_DIR / "UniOneUpdateTool.exe"
    if exe.is_file():
        return exe
    zpath = _find_flash_tool_zip()
    TOOLS_DIR.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(zpath) as z:
        z.extractall(TOOLS_DIR.parent)
    if not exe.is_file():
        raise RuntimeError(f"Extraction succeeded but {exe} not found")
    return exe


def list_serial_ports() -> list[dict[str, str]]:
    """List available serial COM ports (uses pyserial if installed, else Windows registry)."""
    try:
        import serial.tools.list_ports  # type: ignore

        return [
            {"port": p.device, "description": p.description or p.device}
            for p in serial.tools.list_ports.comports()
        ]
    except Exception:
        pass

    ports: list[dict[str, str]] = []
    if sys.platform == "win32":
        try:
            import winreg

            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"HARDWARE\DEVICEMAP\SERIALCOMM") as key:
                idx = 0
                while True:
                    try:
                        name, val, _ = winreg.EnumValue(key, idx)
                        ports.append({"port": str(val), "description": str(name)})
                        idx += 1
                    except OSError:
                        break
        except Exception:
            pass
    return sorted(ports, key=lambda x: x["port"])


def validate_su03t_update_bin(bin_path: str | Path) -> dict[str, Any]:
    """Validate that a binary is a real UART *_update.bin image (not a programmer-only release.bin)."""
    p = Path(bin_path).resolve()
    errors: list[str] = []
    warnings: list[str] = []

    if not p.is_file():
        return {"ok": False, "path": str(p), "errors": [f"file not found: {p}"], "warnings": []}

    name_lower = p.name.lower()
    if not name_lower.endswith(".bin"):
        errors.append("firmware file must have .bin extension")
    if "_update" not in name_lower:
        errors.append(
            "ANTI-BRICK GUARD: UniOneUpdateTool UART flashing requires a '*_update.bin' image "
            "(e.g. jx_su_03t_release_update.bin). Flashing non-'_update' release.bin over UART causes boot failure."
        )

    size = p.stat().st_size
    if size < 100_000:
        errors.append(f"firmware size {size} bytes is suspiciously small (<100 KB)")
    elif size > 4_194_304:
        errors.append(f"firmware size {size} bytes exceeds 4 MB SU-03T flash limit")

    sha256 = hashlib.sha256(p.read_bytes()).hexdigest()
    return {
        "ok": len(errors) == 0,
        "path": str(p),
        "name": p.name,
        "size_bytes": size,
        "sha256": sha256,
        "errors": errors,
        "warnings": warnings,
    }


def list_su03t_firmwares() -> list[dict[str, Any]]:
    """Discover all valid *_update.bin firmware files in voice/firmware/ and official pack."""
    CUSTOM_FW_DIR.mkdir(parents=True, exist_ok=True)
    candidates: list[tuple[str, Path]] = []

    for p in sorted(CUSTOM_FW_DIR.glob("*.bin")):
        candidates.append(("custom", p))

    for base_name in ("参考资料", "1779162144796820"):
        official_base = ROOT / base_name
        if not official_base.is_dir():
            continue
        for p in official_base.rglob("*su_03t*update*.bin"):
            candidates.append(("official_stock", p))

    results = []
    seen: set[Path] = set()
    for source, p in candidates:
        rp = p.resolve()
        if rp in seen:
            continue
        seen.add(rp)
        chk = validate_su03t_update_bin(rp)
        results.append({"source": source, **chk})
    return results


def _parse_com_number(port: str) -> int:
    m = re.search(r"(\d+)", str(port))
    if not m:
        raise ValueError(f"invalid COM port string: {port!r}")
    return int(m.group(1))


def configure_update_tool(
    bin_path: str | Path,
    com_port: str | None = None,
    *,
    stage_firmware: bool = True,
) -> dict[str, Any]:
    """Extract UniOneUpdateTool, configure unionedebug.ini, and optionally stage *_update.bin."""
    chk = validate_su03t_update_bin(bin_path)
    if not chk["ok"]:
        raise ValueError("; ".join(chk["errors"]))

    exe = ensure_flash_tool_extracted()
    ini_path = TOOLS_DIR / "unionedebug.ini"
    ini_text = ini_path.read_text(encoding="gbk", errors="replace")

    port_num = None
    if com_port:
        port_num = _parse_com_number(com_port)
        ini_text = re.sub(r"(?m)^PORT=\d+", f"PORT={port_num}", ini_text)
        ini_text = re.sub(r"(?m)^SPL_DOWNLOAD=\d+", "SPL_DOWNLOAD=1", ini_text)
        ini_path.write_text(ini_text, encoding="gbk", errors="replace")

    staged_path = TOOLS_DIR / "uni_app_release_update.bin"
    if stage_firmware:
        bak = TOOLS_DIR / "uni_app_release_update.bin.orig"
        if staged_path.is_file() and not bak.is_file():
            shutil.copy2(staged_path, bak)
        if Path(bin_path).resolve() != staged_path.resolve():
            shutil.copy2(bin_path, staged_path)

    return {
        "ok": True,
        "tool_exe": str(exe),
        "ini_path": str(ini_path),
        "configured_port": f"COM{port_num}" if port_num is not None else None,
        "staged_firmware": str(staged_path) if stage_firmware else str(Path(bin_path).resolve()),
        "firmware": chk,
    }


def prepare_flash_plan(
    bin_path: str | Path | None = None,
    com_port: str | None = None,
    *,
    stage_tool: bool = False,
) -> dict[str, Any]:
    """Prepare a verified SU-03T UART flashing plan (never flashes hardware automatically)."""
    firmwares = list_su03t_firmwares()
    ports = list_serial_ports()

    chosen: Path | None = Path(bin_path) if bin_path else None
    if chosen is None:
        valid = [f for f in firmwares if f["ok"]]
        if valid:
            chosen = Path(valid[0]["path"])

    if chosen is None:
        return {
            "ok": False,
            "auto_flashed": False,
            "error": "No valid *_update.bin firmware found. Download from smartpi.cn into voice/firmware/.",
            "available_ports": ports,
        }

    chk = validate_su03t_update_bin(chosen)
    if not chk["ok"]:
        return {
            "ok": False,
            "auto_flashed": False,
            "firmware": chk,
            "available_ports": ports,
        }

    staged_info = None
    if stage_tool:
        staged_info = configure_update_tool(chosen, com_port=com_port, stage_firmware=True)

    return {
        "ok": True,
        "auto_flashed": False,
        "firmware": chk,
        "selected_port": com_port or (ports[0]["port"] if ports else None),
        "available_ports": ports,
        "staged": staged_info,
        "wiring_h4_download_header": {
            "SU03T_B7": "USB-TTL RXD",
            "SU03T_B6": "USB-TTL TXD",
            "SU03T_GND": "USB-TTL GND",
            "SU03T_VCC": "USB-TTL 5V (keep disconnected until tool says 'waiting for device')",
        },
        "flash_steps": [
            "1. Unplug SU-03T voice module from the dog (or cut mainboard 5V power).",
            "2. Wire USB-TTL to H4 header: B7->RXD, B6->TXD, GND->GND; leave 5V VCC unplugged.",
            "3. Launch UniOneUpdateTool.exe (pre-configured with your COM port & staged *_update.bin).",
            "4. Click Burn/Start -> wait until status shows 'waiting for device'.",
            "5. Plug 5V VCC to cold-boot SU-03T -> download starts automatically at 921600 baud.",
            "6. When finished, power-cycle SU-03T and reconnect to STM32 USART1 (PA9/PA10 @ 9600).",
        ],
        "launch_command": (
            f'python voice/su03t_flash.py --bin "{chosen}"'
            + (f" --port {com_port}" if com_port else "")
            + " --launch"
        ),
    }


def launch_flash_tool(bin_path: str | Path, com_port: str | None = None) -> dict[str, Any]:
    """Stage firmware + INI and launch official UniOneUpdateTool.exe on Windows."""
    cfg = configure_update_tool(bin_path, com_port=com_port, stage_firmware=True)
    exe = Path(cfg["tool_exe"])
    if sys.platform != "win32":
        return {"ok": False, "error": "UniOneUpdateTool.exe is Windows-only", **cfg}
    proc = subprocess.Popen([str(exe)], cwd=str(exe.parent))
    return {"ok": True, "launched": True, "pid": proc.pid, **cfg}


def main() -> int:
    parser = argparse.ArgumentParser(description="SU-03T official serial flash manager (UniOneUpdateTool)")
    parser.add_argument("--list", action="store_true", help="List available *_update.bin firmwares and COM ports")
    parser.add_argument("--bin", default="", help="Path to *_update.bin firmware")
    parser.add_argument("--port", default="", help="COM port e.g. COM5")
    parser.add_argument("--stage", action="store_true", help="Extract tool and pre-stage INI + firmware")
    parser.add_argument("--launch", action="store_true", help="Stage and launch UniOneUpdateTool.exe")
    args = parser.parse_args()

    if args.list:
        print(
            json.dumps(
                {"firmwares": list_su03t_firmwares(), "ports": list_serial_ports()},
                ensure_ascii=False,
                indent=2,
            )
        )
        return 0

    if args.launch:
        bin_p = args.bin or (list_su03t_firmwares()[0]["path"] if list_su03t_firmwares() else "")
        res = launch_flash_tool(bin_p, com_port=args.port or None)
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0 if res.get("ok") else 1

    res = prepare_flash_plan(
        bin_path=args.bin or None,
        com_port=args.port or None,
        stage_tool=args.stage,
    )
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0 if res.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
