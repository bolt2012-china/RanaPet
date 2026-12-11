#!/usr/bin/env python3
"""Verify CleverDog STM32 hardware serial communication per spec & wiring_plan.

Reference (docs/协议与引脚速查.md, hardware/wiring_plan.json, firmware/src/ai_protocol.c):
  - USART3 (PB10 TX / PB11 RX @ 115200 8N1): JDY-23 / AI-Bridge
      * AI-Bridge firmware (default env genericSTM32F103C8): responds to PING & GET_STATE
      * Official stock firmware / single-byte commands (0x29..0x48): RX-only, no reply
  - USART1 (PA9 TX / PA10 RX @ 9600 8N1): SU-03T voice link
      * Single-byte commands (0x29..0x48): RX-only, STM32 does NOT reply
      * TX only emits AA 55 01 55 AA on PA7 touch rising edge (AI-Bridge firmware)
"""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import serial
from serial.tools import list_ports

from sdk.protocol import Cmd, decode_frame, encode_request, unpack_state


def find_usb_serial(preferred: str | None = None) -> str | None:
    ports = list(list_ports.comports())
    print("串口列表:")
    for p in ports:
        vid = f"0x{p.vid:04X}" if p.vid else "-"
        pid = f"0x{p.pid:04X}" if p.pid else "-"
        print(f"  {p.device:6s} VID={vid} PID={pid}  {p.description}")
    if preferred:
        return preferred
    # Prefer USB-UART bridges (CH340 / CP210x / FTDI / PL2303)
    usb_vids = {0x1A86, 0x10C4, 0x0403, 0x067B}
    for p in ports:
        if p.vid in usb_vids or any(k in (p.description or "").upper() for k in ("CH340", "CP210", "FTDI", "USB-SERIAL")):
            return p.device
    return None


def probe_ai_bridge(port: str, baud: int = 115200, label: str = "USART3") -> bool:
    """Non-destructive bidirectional handshake (AI-Bridge firmware)."""
    print(f"\n测试 {label} AI-Bridge 双向帧 ({port} @ {baud} 8N1, 只读不动作)...")
    req_ping = encode_request(1, Cmd.PING)
    ser = serial.Serial(port, baud, timeout=0.6)
    try:
        time.sleep(0.15)
        ser.reset_input_buffer()
        ser.write(req_ping)
        ser.flush()
        time.sleep(0.35)
        rx = ser.read(ser.in_waiting or 64)
        print(f"  PING  TX: {req_ping.hex(' ')}")
        print(f"  PING  RX: {rx.hex(' ') if rx else '(无回包)'}")
        if not rx:
            return False
        frame = decode_frame(rx, expect_response=True)
        ver = frame.payload[0] if len(frame.payload) >= 1 else None
        caps = frame.payload[1] if len(frame.payload) >= 2 else None
        print(f"  -> 握手成功! status=0x{frame.code:02X}, proto_ver={ver}, caps=0x{caps:02X}" if caps is not None else f"  -> 握手成功! {frame}")

        req_st = encode_request(2, Cmd.GET_STATE)
        ser.reset_input_buffer()
        ser.write(req_st)
        ser.flush()
        time.sleep(0.35)
        rx2 = ser.read(ser.in_waiting or 128)
        print(f"  STATE TX: {req_st.hex(' ')}")
        print(f"  STATE RX: {rx2.hex(' ') if rx2 else '(无回包)'}")
        if rx2:
            f2 = decode_frame(rx2, expect_response=True)
            st = unpack_state(f2.payload)
            print(f"  -> 实时遥测: mode={st['control_mode']} action={st['action_mode']} face={st['face_mode']} angles={st['angles']} uptime_ms={st['uptime_ms']}")
        return True
    except Exception as e:
        print(f"  -> 解码/通信异常: {e}")
        return False
    finally:
        ser.close()


def sniff_passive(port: str, baud: int, seconds: float = 1.5) -> bytes:
    print(f"\n[2] 静默监听 {port} @ {baud} ({seconds:.1f}s)...")
    ser = serial.Serial(port, baud, timeout=0.2)
    try:
        t0 = time.time()
        buf = b""
        while time.time() - t0 < seconds:
            chunk = ser.read(ser.in_waiting or 1)
            if chunk:
                buf += chunk
        print(f"  收到 {len(buf)} 字节: {buf.hex(' ') if buf else '(空)'}")
        return buf
    finally:
        ser.close()


def send_single_byte(port: str, baud: int, byte_val: int) -> None:
    print(f"\n[发送单字节] {port} @ {baud} -> 0x{byte_val:02X} (单向指令，固件按规约不回包，请肉眼观察舵机/OLED)")
    ser = serial.Serial(port, baud, timeout=0.4)
    try:
        ser.reset_input_buffer()
        ser.write(bytes([byte_val & 0xFF]))
        ser.flush()
        time.sleep(0.4)
        rx = ser.read(ser.in_waiting or 32)
        if rx:
            print(f"  意外收到回包: {rx.hex(' ')}")
        else:
            print("  已发送（无回包属正常规约）")
    finally:
        ser.close()


def main() -> int:
    ap = argparse.ArgumentParser(description="CleverDog STM32 硬件串口通信验证")
    ap.add_argument("--port", default=None, help="指定串口，如 COM20（默认自动选 CH340/USB-TTL）")
    ap.add_argument("--send", default=None, help="可选：发送单个十六进制动作字节，如 0x31(站立) 0x30(蹲下)")
    ap.add_argument("--baud", type=int, default=9600, help="配合 --send 使用的波特率（USART1=9600, USART3=115200）")
    args = ap.parse_args()

    port = find_usb_serial(args.port)
    if not port:
        print("未找到 USB-TTL 串口设备。")
        return 1

    for label, baud in (("USART1 (PA9/PA10)", 9600), ("USART3 (PB10/PB11)", 115200)):
        if probe_ai_bridge(port, baud, label):
            print(f"\n结论: {label} @ {baud} 双向通信正常，AI-Bridge 固件在线!")
            print(f"启动硬件 MCP 命令: python -m ai_mcp.server --backend serial --port {port} --baud {baud}")
            if args.send:
                send_single_byte(port, args.baud, int(args.send, 0))
            return 0

    if args.send:
        send_single_byte(port, args.baud, int(args.send, 0))

    print("\n结论: USART1@9600 与 USART3@115200 均未收到 AI-Bridge 握手回包。")
    print("请确认已重新烧录最新 AI-Bridge 固件、BOOT0=0 并已按 RESET，且 TX/RX 交叉、GND 共地。")
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
