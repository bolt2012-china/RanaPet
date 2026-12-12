# RanaPet · 要乐奈开源桌面宠物

一只会弹吉他、听见「有抹茶」就摇尾巴、摸头会满足得哼哼的 **要乐奈（Kaname Rāna）** 桌面小猫。

硬件基于 STM32F103C8T6、1.3 寸 SH1106 蓝色 OLED、5 路 SG90 舵机、SU-03T 离线语音、JDY-23 蓝牙和 TTP223 触摸模块，整套物料约 **80～120 元**。仓库包括：一套纯本地浏览器 3D 仿真面板、虚拟接线台、128×64 像素表情画板和词表导出工具——哪怕现在手里一块板子都没有，也可以先在电脑上跑起来，赛博试玩（

![RanaPet 3D 仿真面板](docs/images/sim_dashboard_3d.png)

> **支持完全自定义**  
> 默认出厂做成了 MyGO!!!!! 的抹茶猫「要乐奈」，但整套工程本来就是按可换皮桌宠设计的：唤醒词、语音口令、MP3 语音包、128×64 OLED 像素表情、舵机动作，全都能在本地网页里改完导出，再分别刷进 STM32 和 SU-03T。不管是其他乐队成员、动漫角色、游戏人物还是你自己的 OC，都可以照着 [自定义你的角色桌宠](docs/自定义你的角色桌宠.md) 改成专属桌宠。

---

## 看看猫

### 1.  8张 OLED 表情

固件里内置了 8 张 128×64 异色瞳猫脸：

![要乐奈定制 OLED 表情一览](docs/images/rana_oled_faces.png)

### 2. 多路控制

喊一声 **「拉娜昌（Rana Chan）」** 唤醒，她会立刻站直回一句「来演出吧」。之后你可以直接喊口令、用手机蓝牙发对应字符，或者直接摸她的头——**语音、蓝牙、摸头三种方式都会同步换表情、做动作、播原声**。

| 触发方式 | 口令 / 操作 | 蓝牙字符 | 动作与反应 | 表情 | 语音 / 配乐 |
|---|---|---|---|---|---|
| 唤醒词 | `拉娜昌`（仿真支持 `Rana Chan`） | `1` (`0x31`) | 立刻站直 | `Face_eyes` | 来演出吧 (`live_yaru.mp3`) |
| 摸头彩蛋 | 轻触头顶 TTP223 传感器 | 串口 `AA 55 81 55 AA` | 表情持续 2 秒（1.5s 冷却） | `Face_very_happy` | 吃抹茶糖 (`matcha_candy.mp3`) |
| 语音 / 蓝牙 | `弹吉他` | `E` (`0x45`) | 坐下循环拨弦 Solo | `Face_rana_guitar` | 吉他 Solo (`guitar_solo.mp3`) |
| 语音 / 蓝牙 | `摇摆` | `7` (`0x37`) | 左右跟着节奏摇摆 | `Face_rana_haruhikage` | 春日影 (`haruhikage.mp3`) |
| 语音 / 蓝牙 | `灯来了` / `有抹茶` | `@` (`0x40`) | 开心摇尾巴 | `Face_rana_tail` | — |
| 语音 / 蓝牙 | `你喜欢什么` | `3` (`0x33`) | 向前走 | `Face_happy` | 抹茶 (`matcha_like.mp3`) |
| 语音 / 蓝牙 | `趴下` | `2` (`0x32`) | 趴下躺平 | `Face_rana_boring` | 无聊的女人 (`boring_woman.mp3`) |
| 语音 / 蓝牙 | `你好乐奈` | `C` (`0x43`) | 抬爪打招呼 | `Face_hello` | 有趣的女人 (`funny_woman.mp3`) |
| 语音 / 蓝牙 | `拉娜` / `Rana` | `F` (`0x46`) | 站直要饭 | `Face_rana_hungry` | 肚子饿了 (`hungry.mp3`) |
| 语音 / 蓝牙 | `演出结束` | `4` (`0x34`) | 向后退 | `Face_rana_byebye` | 拜拜 (`byebye.mp3`) |
| 语音 / 蓝牙 | `喵喵` | `G` (`0x47`) | 原地卖萌（不动腿） | `Face_rana_miao` | 喵喵 (`miao.mp3`) |
| 语音 / 蓝牙 | `你的名字是什么` | `H` (`0x48`) | 原地报名字（不动腿） | `Face_rana_name` | 乐奈 (`name_call.mp3`) |
| 语音 / 蓝牙 | `睡觉` / `蹲下` / `站立` | `)` / `0` / `1` | 放松趴下 / 坐下 / 站直 | 对应基础表情 | 睡觉带短配乐 |
| 蓝牙 / AI | 左转 / 右转 / 前跳 / 后跳 / 变速 | `5` `6` `A` `B` `8` `9` | 完整保留全部底盘动作 | 基础表情 | — |

### 3. 配套工具

- **3D 仿真**（`http://127.0.0.1:8765`）：用真实 3D 打印外壳 STEP 建模，能点语音/蓝牙/摸头按钮，直接看舵机运动轨迹、步态碰撞间隙和 OLED 画面，还能拖动滑块把动作角度写回 C 代码。
- **虚拟接线台**（`http://127.0.0.1:8765/wiring`）：焊板前先在网页里接线，有防呆检查防止硬件翻车。
- **开箱即刷**：不想装编译器或注册语音平台的新手，仓库里已经放好了测通的 STM32 固件（`firmware/prebuilt/ranapet_stm32.hex` / `.bin`）和 SU-03T v6 语音固件（`voice/firmware/ranapet_su03t_v6_update.bin`），接上线就能直接刷。
- **Python SDK & MCP 接口**：支持电脑通过串口/蓝牙做关节直控、看门狗安全保护，以及接入支持 MCP 的 AI 客户端控制桌宠。

---

## 3 分钟先在电脑上试玩（不需要任何硬件）

只要电脑装了 Python 3.10+：

```bash
git clone https://github.com/bolt2012-china/RanaPet.git
cd RanaPet
pip install -r requirements.txt
python sim/server.py
```

浏览器打开：

- **3D 仿真面板**：<http://127.0.0.1:8765>（试着输入 `Rana Chan`，再点「弹吉他」「摇摆」或「摸一下小猫」）
- **虚拟接线台**：<http://127.0.0.1:8765/wiring>（点「填入必接参考」→「校验接线」→「虚拟通电自检」）

---

## 从零复刻文档索引

按下面的顺序看就行：

| 你想做什么 | 看这篇文档 |
|---|---|
| **从零买件、接线、刷机、装机到会动会说话** | **[docs/从零组装与配置教程.md](docs/从零组装与配置教程.md)**（全流程主线，配全套图） |
| **把乐奈换成你喜欢的其他角色（声音 + 表情 + 口令）** | **[docs/自定义你的角色桌宠.md](docs/自定义你的角色桌宠.md)** |
| **云知声 smartpi.cn 网页图文配置、蓝牙播音与小扳手烧录** | **[docs/SU03T语音配置与烧录指南.md](docs/SU03T语音配置与烧录指南.md)**（含 5 步红框标注图） |
| **采购清单、3D 外壳/PCB 制作、喇叭音质升级建议** | [docs/物料清单.md](docs/物料清单.md) |
| **引脚表、串口波特率、单字节/触摸/AI 协议速查** | [docs/协议与引脚速查.md](docs/协议与引脚速查.md) |
| **3D 仿真、虚拟接线台与真机串口联调进阶** | [docs/仿真与真机操作指南.md](docs/仿真与真机操作指南.md) |
| **二次开发、PlatformIO 编译、Python SDK 与 MCP 接入** | [docs/开发环境与二次开发.md](docs/开发环境与二次开发.md) |

---

## 硬件接线一览

![RanaPet 硬件接线总览](docs/images/system_wiring_overview.png)

---

## 仓库目录说明

```text
RanaPet/
├─ firmware/
│  ├─ prebuilt/          # 开箱即刷的 STM32 预编译固件 (.hex / .bin)
│  ├─ src/               # AI-Bridge 主控源码、自定义动作、自动生成的词表与表情头文件
│  ├─ custom_faces.json  # 8 套乐奈 OLED 128×64 点阵数据
│  └─ platformio.ini     # PlatformIO 工程（支持 ST-Link、CH340 串口、原版固件三种编译/烧录）
├─ voice/
│  ├─ firmware/          # 开箱即刷的 SU-03T v6 语音固件 (ranapet_su03t_v6_update.bin)
│  ├─ sounds/            # 12 条乐奈定制语音与配乐 MP3
│  ├─ out/               # 蓝牙/触摸串口播音 Excel (cd_uart_play_hi.xlsx) 与导出文件
│  ├─ lexicon.json       # 语音词表、蓝牙字节、动作、表情、触摸彩蛋统一配置
│  └─ su03t_project.py   # 同步 STM32 头文件并导出智能公元工程 JSON
├─ sim/                  # 3D 仿真后端 + 网页指令面板 + OLED 画板 + 虚拟接线台
├─ hardware/             # 物理约束、舵机标定、STEP 外壳网格与接线检查规则
├─ sdk/ & ai_mcp/        # Python 控制库与 MCP Server
├─ 参考资料/              # 底盘原版源码、嘉立创 PCB 工程、3D 打印 STEP 外壳、PDF 原理图与工具
├─ docs/                 # 全套中文教程与配图（含 smartpi.cn 网页操作指引图）
└─ tests/                # 29 项自动化测试（pytest -v）
```

---

## 欢迎来做你喜欢的角色桌宠

如果你用这套工具做了一只 **丰川祥子 / 长崎素世 / 千早爱音 / 高松灯 / 初音未来 / 波奇酱 / 或你自己的原创角色** 的桌宠，欢迎 Fork 仓库，或者在 Issues / Discussions 里晒出成品视频和你的 `custom_faces.json` + `lexicon.json` 角色配置。

## 致谢与声明

- 硬件底盘、PCB、3D 外壳及基础步态源码源自 B 站开源桌面宠物方案（完整保留在 `参考资料/` 目录中，编译不破坏原文件）。
- 「要乐奈（Kaname Rāna）」角色形象及相关动画音频版权归 BanG Dream! / Bushiroad 原版权方所有，本项目仅用于个人 DIY 制作与非商业技术学习交流。
