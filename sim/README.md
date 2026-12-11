# 硬件仿真与可视化面板

仿真读官方桌宠工程里的 C 文件，不另写一份动作表。旧的 `keil5`、天问词表和两字节蓝牙表留在仓库里，但不再作为这里的规约。

## 启动面板

```bash
python sim/server.py        # http://127.0.0.1:8765
```

| 页面 | URL |
|------|-----|
| 仿真指令面板 | <http://127.0.0.1:8765> |
| **虚拟接线台**（独立页，不下指令） | <http://127.0.0.1:8765/wiring> |

指令面板包含：

- 可拖动旋转的三维小猫。90° 时脚垂直朝下，0° 向前摆。右腿镜像只在固件脉宽里；
- 1.3 寸蓝色 SH1106。画面按 `OLED_ShowImage` 解码（一页 8 点，最低位在上）。列偏移 `X += 2` 留在驱动里，图画仍是 128×64；
- 舵机滑块（0–180，虚拟手动，不写固件）、尾巴 PA6、两路 5V；
- 语音「Rana Chan」和命令词。电脑侧只模拟 SU-03T 发出的一个 USART1 字节；
- 蓝牙同一组单字节（USART3）。例如前进是 `33`，站立是 `31`；
- 动作姿势写回 `PetAction.c` 的 `Servo_Angle*`，词表写回 `voice/lexicon.json`。

接线台（`web/wiring.html` + `wiring_check.py` + `hardware/wiring_plan.json`）用于：接口速查、点针连线、校验缺线/短路/UART 交叉接错、虚拟通电烟雾测试。与指令面板互链，不共用同一块控件区。

命令行回归：

```bash
python sim/run_scenarios.py
```

## 虚拟烧录写回哪些文件

| 面板改动 | 写回文件 |
|----------|----------|
| 某个动作的腿角、勾选后的全部立即数、for 第一段边界、尾巴 | 官方 `HardWare/PetAction.c` |
| 手绘表情 | 官方 `HardWare/OLED_Data.c` 里的 `Face_*` |
| 唤醒词、命令词、回复、串口字节、Action_Mode | `voice/lexicon.json` |

每个文件第一次改动前留 `.bak`。不生成 SU-03T 芯片固件，也不改 `keil5`。表情由 `BlueTooth.c` 的 `Face_Mode` 选择，保存姿势不改那张表。

语音要先发「Rana Chan」。没唤醒时命令不会动。唤醒词发 `0x31` 站直，「拉娜 / Rana」发 `0x46` 站直并切到肚子饿表情，「喵喵」「你的名字是什么」发 `0x47`/`0x48` 仅切表情不动腿。全部 15 张要乐奈猫猫 OLED 表情由 `sim/rana_faces.py` 生成。语音词已删掉左转、右转、增加移速、摇摆加速、向前跳、向后跳，这几个字节仍可由蓝牙 / AI 发出。

## 对齐术语

- **代码即规约**：`sim/contract.py` 解析官方 `BlueTooth.c`、`main.c`、`Face_Config.c`、`PetAction.c`。
- **现象级不变量**：`sim/invariants.py` 检查唤醒回复、USART1 字节、表情与 `Face_Config` 一致、断电舵机不报角度。结果在 `sim/last_trace.json`。
- 这是行为级仿真，不含刚体动力学。SU-03T 芯片上的声学识别不在这里；新词要按官方语音配置工具烧进芯片。
