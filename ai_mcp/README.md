# CleverDog MCP Server (`ai_mcp`)

基于 `mcp 2.x` (`MCPServer`) 构建的硬件接口服务，将数字孪生仿真器与 STM32F103C8T6 真实桌宠以**同一套工具接口**暴露给 AI Agent（Cursor / Claude Desktop / 自定义 Agent）。

## 快速启动

### 1. 联动浏览器 3D 数字孪生（推荐开发调试）
先启动仿真器，再让 MCP 连接 `http://127.0.0.1:8765`——AI 的每一次角度控制、OLED 文字、急停都会在浏览器里实时呈现：

```powershell
python sim/server.py --port 8765
python -m ai_mcp.server --backend http --url http://127.0.0.1:8765
```

### 2. 无头本地仿真 / 固件协议环回测试
```powershell
python -m ai_mcp.server --backend sim
python -m ai_mcp.server --backend loopback
```

### 3. 直连真实 STM32 硬件（USART3 @ 115200，USB-TTL 或 JDY-23 透传）
需先安装 `pip install pyserial`，并将 AI-Bridge 固件（`pio run -e genericSTM32F103C8`）烧录至 STM32：

```powershell
python -m ai_mcp.server --backend serial --port COM5 --baud 115200
```

### 4. 在 Cursor 中配置 MCP
复制 `.cursor/mcp.json.example` 为 `.cursor/mcp.json`（按实际串口号调整 `COM5`）即可在 Cursor 对话中直接调用以下 25 个工具与 4 个资源。

## MCP Resources（只读硬件上下文）
- `cleverdog://spec`：完整硬件规格（引脚、PWM、OLED、UART、二进制帧协议、安全参数）
- `cleverdog://calibration`：5 路舵机零偏 `trim_deg` 与软限位 `soft_limits`
- `cleverdog://state`：当前实时状态（控制模式、动作、表情、5 路舵机角、碰撞间隙）
- `cleverdog://cad`：从 SolidWorks STEP 提取的外壳几何边界与精确尺寸（mm）

## MCP Tools（25 个）
- **只读感知**：`ping`、`get_hardware_spec`、`get_state`、`list_actions_and_faces`、`get_calibration`、`check_pose_safety`
- **实时控制（带运动学防碰撞与急停保护）**：`execute_action`、`speak_voice_command`、`set_servos`、`play_sequence`、`set_face`、`draw_oled_text`、`set_calibration`、`set_watchdog`、`emergency_stop`、`resume`
- **开发验证闭环**：`patch_firmware_pose`（默认 `dry_run=True`，先过防碰撞再改 `PetAction.c`）、`run_sim_verification`、`build_firmware`、`flash_firmware_plan`（只做固件产物检查与烧录清单，**不会自动烧录真机**）
- **SU-03T 语音配置与烧录闭环**：`get_voice_lexicon`、`update_voice_lexicon`（默认 `dry_run=True`，支持同步 `firmware/src/voice_map.h`）、`export_su03t_project`（导出 `smartpi.cn` 工程 JSON，支持开启芯片离线自学习）、`list_su03t_firmwares_and_ports`、`su03t_flash_plan`（防变砖校验与小扳手烧录清单，**不会自动烧录真机**）
