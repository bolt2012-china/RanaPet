# CleverDog 自定义音效（SU-03T）

把短音频放在本目录，并在 `voice/lexicon.json`（或网页词表）里用相对路径引用：

- `reply_audio`: `sounds/live_yaru.mp3` — 替换该条语音应答（个性化音频词条）
- `action_music`: `sounds/guitar_solo.mp3` — 仅当**语音**触发该命令时播放的配乐
- 顶层 `touch.reply_audio`: `sounds/matcha_candy.mp3` — 被触摸时播放

## 格式与限制
- 仅支持 `.wav` / `.mp3`
- SU-03T 总 Flash 约 2MB；建议每条 0.5–3 秒、单文件 ≤ 200KB
- 音频播放期间芯片不能被语音打断，请用短音效/短配乐
- 文件名仅用字母、数字、下划线、连字符

## 当前文件与用途
| 文件 | 用途 | 绑定到 |
|------|------|--------|
| `live_yaru.mp3` | 唤醒应答「来演出吧」 | 唤醒词 |
| `hungry.mp3` | 「肚子饿了」 | 叫名字「拉娜 / Rana」 |
| `matcha_candy.mp3` | 「吃抹茶糖」 | 被触摸（`touch`） |
| `name_call.mp3` | 报名字 | 提问「你的名字是什么」 |
| `matcha_like.mp3` | 回答喜欢什么 | 命令「你喜欢什么」（前进，播一次） |
| `byebye.mp3` | 再见 | 命令「演出结束」（后退，播一次） |
| `miao.mp3` | 喵喵 | 命令「喵喵」 |
| `funny_woman.mp3` | 打招呼应答 | 命令「你好乐奈」 |
| `boring_woman.mp3` | 趴下配乐 | 命令「趴下」 |
| `haruhikage.mp3` | 摇摆配乐 | 命令「摇摆」 |
| `guitar_solo.mp3` | 弹吉他配乐 | 命令「弹吉他」 |
| `sleep_short.mp3` `sleep_long.mp3` `satisfied.mp3` | 来自 `voice/sources/` 的素材 | 暂未绑定 |

这些 mp3 由 `voice/sources/**/*.mp4` 用 ffmpeg 转成单声道 24 kHz 64 kbps（命令见 `voice/sources/README.md`）。

真机：导出工程 JSON 后，在 smartpi.cn「个性化音频」按 `voice/out/audio_binding.json` 清单上传并绑定词条，再生成 `*_update.bin` 烧录。
