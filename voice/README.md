# CleverDog 语音系统（SU-03T 配置、烧录与 PC 替代运行时）

本目录以 `voice/lexicon.json` 为唯一词表真源，全面取代旧版天问 ASRPRO，同时覆盖：

1. **SU-03T 芯片工程导出**：`python voice/su03t_project.py --self-study` → 导出智能公元 `smartpi.cn` 可导入 JSON（支持开启离线语音自学习）+ `voice/out/audio_binding.json`。
2. **自定义音效**：`voice/sounds/` + 词表字段 `reply_audio` / `action_music`；仿真面板即时试听；真机在 smartpi.cn「个性化音频」按绑定清单上传（总容量远小于 2MB）。
3. **SU-03T 官方小扳手串口烧录管理**：`python voice/su03t_flash.py --list` / `--launch`（内置防变砖校验，自动配置 `unionedebug.ini` 与固件预置）。
4. **STM32 固件词表自动同步**：`python voice/gen_firmware_table.py` → 生成 `firmware/src/voice_map.h`，让 `ai_protocol.c` 自动识别新增串口字节。
5. **PC 实时语音/文本运行时**：`python voice/dog_voice.py --text --backend http`（优先播本地 wav/mp3，否则 SAPI TTS）或 `--port COMx`。

命名与时长约定见 [`sounds/README.md`](sounds/README.md)。详细接线与烧录见：[docs/SU03T语音配置与烧录指南.md](../docs/SU03T语音配置与烧录指南.md)。
