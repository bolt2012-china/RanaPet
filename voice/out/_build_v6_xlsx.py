"""UART play rows on msgno = action_byte|0x80 (no conflict with cmd uart echoes).

STM32 su03t_send_audio_trigger() and TOUCH_FRAME now send byte|0x80.
"""
from pathlib import Path

import openpyxl

src = Path(__file__).with_name("smartpi_voice_words_uart.xlsx")
dst = Path(__file__).with_name("cd_uart_play_hi.xlsx")

HEADER = ("行为名称", "触发方式", "串口", "命令词", "发送协议", "接收协议", "回复语", "备注")

# (name, raw_byte_hex, reply, remark)
ITEMS = [
    ("U_A9", "A9", "【配乐_睡觉】", "BT 0x29|0x80"),
    ("U_B2", "B2", "【配乐_趴下】", "BT 0x32|0x80"),
    ("U_B3", "B3", "【配乐_你喜欢什么】", "BT 0x33|0x80"),
    ("U_B4", "B4", "【配乐_演出结束】", "BT 0x34|0x80"),
    ("U_B7", "B7", "【配乐_摇摆】", "BT 0x37|0x80"),
    ("U_C3", "C3", "你好啊", "BT 0x43|0x80"),
    ("U_C7", "C7", "喵喵", "BT 0x47|0x80"),
    ("U_C6", "C6", "肚子饿了", "BT 0x46|0x80"),
    ("U_C5", "C5", "【配乐_弹吉他】", "BT 0x45|0x80"),
    ("U_C8", "C8", "你的名字是什么", "BT 0x48|0x80"),
    ("U_81", "81", "吃抹茶糖", "触摸 0x01|0x80；个性化 MP3"),
]

wb = openpyxl.load_workbook(src)
ws = wb["命令词"]
header_row = None
for i, row in enumerate(ws.iter_rows(values_only=True), 1):
    if row[0] == "行为名称":
        header_row = i
        break
if header_row is None:
    raise SystemExit("header missing")
if ws.max_row > header_row:
    ws.delete_rows(header_row + 1, ws.max_row - header_row)
for col, val in enumerate(HEADER, 1):
    ws.cell(header_row, col, val)
for offset, (name, hx, reply, remark) in enumerate(ITEMS):
    rr = header_row + 1 + offset
    frame = f"AA 55 {hx} 55 AA"
    vals = (name, "串口输入", "UART1", "", "", frame, reply, remark)
    for col, val in enumerate(vals, 1):
        ws.cell(rr, col, val)
# Clear 语音词 content changes — keep template defaults empty so import
# does not touch wake/anti-misrecognition words.
ws2 = wb["语音词"]
for i, row in enumerate(ws2.iter_rows(min_row=13, values_only=False), 13):
    # leave structure; blank 内容 column so "留空不修改"
    if row[0].value and row[1] is not None:
        # keep 项目 labels; clear 内容 for non-header
        if row[0].value not in ("项目", None):
            row[1].value = None

wb.save(dst)
print("wrote", dst, "rows", len(ITEMS))
