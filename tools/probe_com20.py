#!/usr/bin/env python3
"""Probe USB-TTL (CH340) / ESP32 on the first CH340 COM port (usually COM20)."""
from __future__ import annotations

import subprocess
import sys
import time


def ensure_serial():
    try:
        import serial
        from serial.tools import list_ports
        return serial, list_ports
    except ImportError:
        subprocess.check_call([sys.executable, "-m", "pip", "install", "pyserial", "-q"])
        import serial
        from serial.tools import list_ports
        return serial, list_ports


def find_ch340(list_ports):
    ports = list(list_ports.comports())
    print("comports:")
    for p in ports:
        pid = hex(p.pid) if p.pid else None
        print(f"  {p.device} vid={p.vid} pid={pid} {p.description}")
    ch = [p for p in ports if (p.vid == 0x1A86) or ("CH340" in (p.description or ""))]
    if not ch:
        print("NO_CH340")
        return None
    return ch[0].device


def listen(serial, port: str, baud: int, seconds: float) -> bytes:
    ser = serial.Serial(port, baud, timeout=0.3)
    try:
        # ESP-like auto-reset pulse via DTR/RTS
        ser.setDTR(False)
        ser.setRTS(True)
        time.sleep(0.1)
        ser.setDTR(True)
        ser.setRTS(False)
        time.sleep(0.1)
        ser.setDTR(False)
        t0 = time.time()
        buf = b""
        while time.time() - t0 < seconds:
            chunk = ser.read(ser.in_waiting or 1)
            if chunk:
                buf += chunk
        return buf
    finally:
        ser.close()


def main() -> int:
    serial, list_ports = ensure_serial()
    port = find_ch340(list_ports)
    if not port:
        return 1
    print("using", port)

    buf = listen(serial, port, 115200, 2.0)
    print(f"reset-listen 115200: {len(buf)} bytes {buf[:160]!r}")

    ser = serial.Serial(port, 9600, timeout=0.3)
    try:
        t0 = time.time()
        buf2 = b""
        while time.time() - t0 < 1.5:
            chunk = ser.read(ser.in_waiting or 1)
            if chunk:
                buf2 += chunk
        ser.write(b"\x31")
        time.sleep(0.4)
        extra = ser.read(ser.in_waiting or 64)
    finally:
        ser.close()
    print(f"sniff 9600: {len(buf2)} bytes {buf2[:80]!r}; after 0x31: {extra[:80]!r}")

    print("esptool chip-id...")
    try:
        import esptool  # noqa: F401
    except ImportError:
        subprocess.check_call([sys.executable, "-m", "pip", "install", "esptool", "-q"])
    r = subprocess.run(
        [sys.executable, "-m", "esptool", "--port", port, "chip-id"],
        capture_output=True,
        text=True,
        timeout=45,
    )
    print("exit", r.returncode)
    out = (r.stdout or "") + (r.stderr or "")
    print(out[-1200:] if len(out) > 1200 else out)
    return 0 if r.returncode == 0 else 2


if __name__ == "__main__":
    raise SystemExit(main())
