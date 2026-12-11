"""SU-03T (smartpi.cn / Unisound Hummingbird-M) project exporter & lexicon validator.

Converts voice/lexicon.json into an importable smartpi.cn SU-03T project JSON
based on the official template in 1779162144796820/..., optionally enabling
SU-03T built-in offline voice self-learning (study_config.open = "1").

Note: Generating the actual encrypted KWS/TTS binary (*_update.bin) requires
importing this JSON into https://www.smartpi.cn and clicking Build Firmware.
"""
from __future__ import annotations

import argparse
import copy
import datetime as dt
import json
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
# Allow `python voice/su03t_project.py` (script mode) to import the `voice` package.
import sys as _sys
if str(ROOT) not in _sys.path:
    _sys.path.insert(0, str(ROOT))
LEXICON_PATH = ROOT / "voice" / "lexicon.json"
OUT_DIR = ROOT / "voice" / "out"


def _find_official_template() -> Path:
    for base_name in ("参考资料", "1779162144796820"):
        base = ROOT / base_name
        if not base.is_dir():
            continue
        for p in base.rglob("*20241206001.json"):
            return p
        for p in base.rglob("*.json"):
            if "jx_firm" in str(p):
                return p
    raise FileNotFoundError("Official SU-03T template JSON (*20241206001.json) not found")


# Official action codes matching ??_20241206001.json (for clean diffs on smartpi.cn)
_SERIAL_TO_ACTION_ID = {
    "33": "AA",
    "34": "BB",
    "35": "CC",
    "36": "DD",
    "37": "EE",
    "32": "FF",
    "30": "GG",
    "40": "HH",
    "29": "II",
    "39": "JJ",
    "38": "KK",
    "31": "SS",
    "41": "XX",
    "42": "CCC",
    "43": "DDD",
}


def _to_pinyin(word: str, fallback_map: dict[str, str]) -> str:
    if word in fallback_map and fallback_map[word]:
        return fallback_map[word]
    try:
        from pypinyin import Style, pinyin  # type: ignore

        parts = [p[0] for p in pinyin(word, style=Style.TONE3, neutral_tone_with_five=True)]
        return " ".join(parts)
    except Exception:
        # Leave empty when pypinyin is not installed; smartpi.cn auto-fills pinyin on import.
        return ""


def _serial_to_hex(serial: str | None) -> str | None:
    if serial is None or serial == "":
        return None
    s = str(serial)
    if s.lower().startswith("0x"):
        val = int(s, 16)
        if not 0 <= val <= 255:
            raise ValueError(f"serial byte out of range 0..255: {serial!r}")
        return f"{val:02X}"
    if len(s) == 1:
        val = ord(s)
        if not 0 <= val <= 255:
            raise ValueError(f"serial char must be single byte ASCII: {serial!r}")
        return f"{val:02X}"
    if len(s) == 2 and all(c in "0123456789abcdefABCDEF" for c in s):
        return s.upper()
    raise ValueError(f"invalid single-byte serial value: {serial!r}")


def validate_lexicon(
    lexicon: dict[str, Any],
    *,
    require_audio_files: bool = True,
) -> dict[str, Any]:
    """Validate wake words, commands, replies, serial bytes, and optional audio refs."""
    from voice.audio_assets import audio_budget, validate_audio_fields

    errors: list[str] = []
    warnings: list[str] = []
    items = lexicon.get("items")
    if not isinstance(items, list) or not items:
        return {"ok": False, "errors": ["lexicon.items must be a non-empty list"], "warnings": []}

    wake_items = [it for it in items if it.get("kind") == "wake"]
    cmd_items = [it for it in items if it.get("kind") == "command"]

    if not wake_items:
        errors.append("at least one kind='wake' item is required")

    seen_phrases: set[str] = set()
    seen_bytes: dict[str, str] = {}

    for it in items:
        kind = it.get("kind")
        if kind not in ("wake", "command"):
            errors.append(f"item id={it.get('id')} has invalid kind={kind!r}")
            continue
        phrases = it.get("phrases") or []
        if not isinstance(phrases, list) or not any(str(p).strip() for p in phrases):
            errors.append(f"item id={it.get('id')} must have at least one non-empty phrase")
            continue
        for p in phrases:
            ps = str(p).strip()
            if not ps:
                continue
            if ps in seen_phrases:
                errors.append(f"duplicate phrase: {ps!r}")
            seen_phrases.add(ps)
            if kind == "wake" and not (2 <= len(ps) <= 6):
                warnings.append(f"wake phrase {ps!r} length={len(ps)}; SU-03T recommends 3-5 Chinese characters")

        ser = it.get("serial")
        if ser is not None and ser != "":
            try:
                hx = _serial_to_hex(ser)
                if hx in seen_bytes:
                    warnings.append(f"serial byte 0x{hx} shared by {seen_bytes[hx]!r} and {phrases[0]!r}")
                else:
                    seen_bytes[hx] = str(phrases[0])
            except ValueError as exc:
                errors.append(f"item id={it.get('id')}: {exc}")

        errors.extend(validate_audio_fields(it, require_files=require_audio_files))

    touch = lexicon.get("touch")
    if touch is not None:
        if not isinstance(touch, dict):
            errors.append("lexicon.touch must be an object")
        else:
            errors.extend(validate_audio_fields(touch, require_files=require_audio_files))
            fm = touch.get("face_mode")
            if fm is not None and not isinstance(fm, int):
                errors.append("touch.face_mode must be an integer or null")
            cd = touch.get("cooldown_ms", 1500)
            if not isinstance(cd, int) or not (200 <= cd <= 60000):
                errors.append("touch.cooldown_ms must be an integer in 200..60000")

    timeout = int(lexicon.get("wake_timeout_sec", 300))
    if not (5 <= timeout <= 3600):
        warnings.append(f"wake_timeout_sec={timeout} outside recommended 5..3600s")

    budget = audio_budget(lexicon)
    if budget["over_budget"]:
        errors.append(
            f"referenced audio total {budget['total_bytes']} bytes exceeds SU-03T 2MB flash budget"
        )
    elif budget["near_limit"]:
        warnings.append(
            f"referenced audio total {budget['total_bytes']} bytes is >70% of SU-03T 2MB flash budget"
        )
    from voice.audio_assets import is_silent, resolve_audio_path

    for entry in budget["files"]:
        if is_silent(resolve_audio_path(entry["ref"])):
            warnings.append(
                f"audio {entry['ref']} is silent (peak below -60 dB); the source file may have an empty audio track"
            )

    return {
        "ok": len(errors) == 0,
        "errors": errors,
        "warnings": warnings,
        "wake_count": sum(len(it.get("phrases") or []) for it in wake_items),
        "command_count": len(cmd_items),
        "audio_budget": budget,
    }


def _make_uart_ctrl_item(hex_byte: str) -> dict[str, Any]:
    return {
        "actionType": "pin_out",
        "function": "UART1_TX",
        "command": "send",
        "params": {
            "duty": 0,
            "data": hex_byte,
            "voltage": "",
            "period": 10,
            "times": 1,
            "var_name": "",
            "var_opr": "",
            "var_mode": "data",
            "var_data": "",
            "var_param": "",
            "var_var": "",
            "sys_type": "",
            "sys_opr": "",
            "sys_args": {},
        },
        "is_delayed": "0",
        "delayed_time": 0,
        "is_flip": "0",
        "flip_time": 0,
        "voice_content": [{"type": "text", "value": ""}],
        "is_condition": "0",
        "condition": [[]],
        "cond_value": {},
        "cond_right": [{}],
    }


def _export_reply_text(item: dict[str, Any]) -> str:
    """Reply string written into smartpi JSON (also the personalized-audio binding key)."""
    from voice.audio_assets import music_binding_token

    reply = str(item.get("reply") or "").strip()
    reply_audio = item.get("reply_audio")
    action_music = item.get("action_music")
    phrases = [str(p).strip() for p in (item.get("phrases") or []) if str(p).strip()]
    primary = phrases[0] if phrases else "动作"

    if reply:
        return reply
    if reply_audio:
        # Need a stable 词条 for smartpi「个性化音频」even when TTS text is empty.
        return primary
    if action_music:
        return music_binding_token(primary)
    return ""


def build_audio_binding(lexicon: dict[str, Any]) -> dict[str, Any]:
    """Manifest for smartpi.cn personalized-audio upload (local paths → binding 词条)."""
    from voice.audio_assets import audio_budget, music_binding_token, normalize_audio_ref

    bindings: list[dict[str, Any]] = []
    for it in lexicon.get("items") or []:
        iid = it.get("id")
        phrases = [str(p).strip() for p in (it.get("phrases") or []) if str(p).strip()]
        primary = phrases[0] if phrases else ""
        act_id = None  # filled by exporter when available; optional here
        hx = None
        try:
            hx = _serial_to_hex(it.get("serial"))
        except ValueError:
            hx = None

        reply_text = _export_reply_text(it)
        ra = it.get("reply_audio")
        am = it.get("action_music")
        if ra:
            try:
                ref = normalize_audio_ref(ra)
            except ValueError:
                ref = str(ra)
            entry = {
                "item_id": iid,
                "kind": it.get("kind"),
                "phrases": phrases,
                "serial_hex": hx,
                "action_hint": act_id,
                "binding_word": reply_text,
                "local_file": ref,
                "purpose": "reply",
                "note": "在 smartpi.cn「个性化音频」中用此词条绑定上传的音频，替代 TTS",
            }
            if it.get("kind") == "command" and hx:
                hi = f"{(int(hx, 16) | 0x80):02X}"
                entry["bt_uart_frame_hex"] = f"AA 55 {hi} 55 AA"
                entry["note"] += f"；若要蓝牙发 0x{hx} 也出声，在 smartpi.cn 串口接收里新增 AA 55 {hi} 55 AA → 播报此词条"
            bindings.append(entry)
        if am:
            try:
                ref = normalize_audio_ref(am)
            except ValueError:
                ref = str(am)
            # If reply already binds reply_audio, music needs a distinct 词条 or a merged clip.
            if ra and reply_text and not str(it.get("reply") or "").strip():
                music_word = music_binding_token(primary)
            elif ra and str(it.get("reply") or "").strip():
                music_word = music_binding_token(primary)
            else:
                music_word = reply_text or music_binding_token(primary)
            note = "语音触发该命令时播放的配乐"
            if ra:
                note += "；若平台每词条仅一条音频，请自行混音为一条短 wav，或另建词条绑定"
            entry = {
                "item_id": iid,
                "kind": it.get("kind"),
                "phrases": phrases,
                "serial_hex": hx,
                "action_hint": act_id,
                "binding_word": music_word,
                "local_file": ref,
                "purpose": "music",
                "note": note,
            }
            if it.get("kind") == "command" and hx:
                hi = f"{(int(hx, 16) | 0x80):02X}"
                entry["bt_uart_frame_hex"] = f"AA 55 {hi} 55 AA"
                entry["note"] += f"；若要蓝牙发 0x{hx} 也出声，在 smartpi.cn 串口接收里新增 AA 55 {hi} 55 AA → 播报此词条"
            bindings.append(entry)

    touch = lexicon.get("touch")
    if isinstance(touch, dict) and touch.get("reply_audio"):
        try:
            tref = normalize_audio_ref(touch["reply_audio"])
        except ValueError:
            tref = str(touch["reply_audio"])
        bindings.append(
            {
                "item_id": None,
                "kind": "touch",
                "phrases": [],
                "serial_hex": None,
                "action_hint": None,
                "binding_word": str(touch.get("reply") or "").strip() or "被摸了",
                "local_file": tref,
                "purpose": "touch",
                "uart_frame_hex": touch.get("uart_frame", "AA 55 81 55 AA"),
                "note": (
                    "触摸由 STM32 PA7 检测后经串口发给 SU-03T；需在 smartpi.cn 新增「串口接收 "
                    "AA 55 81 55 AA → 播报此词条」的触发项（见 docs/SU03T语音配置与烧录指南.md）"
                ),
            }
        )

    budget = audio_budget(lexicon)
    return {
        "schema": "cleverdog.audio_binding.v1",
        "platform": "smartpi.cn personalized audio",
        "flash_budget_bytes": budget["flash_budget_bytes"],
        "total_bytes": budget["total_bytes"],
        "near_limit": budget["near_limit"],
        "over_budget": budget["over_budget"],
        "bindings": bindings,
        "steps": [
            "导出 SU-03T JSON 后登录 https://www.smartpi.cn 导入工程",
            "打开「个性化音频」，按 bindings[].binding_word 上传对应 local_file（mp3/wav）",
            "若要触摸和蓝牙发字节也出声：在 smartpi.cn「串口配置/行为控制」新增串口接收触发（触摸 AA 55 81 55 AA；蓝牙命令按 bindings[].bt_uart_frame_hex 对应 AA 55 <字节|0x80> 55 AA → 播报对应词条）",
            "总容量须远小于 2MB；播放中不可被语音打断，请用短音频",
            "生成 *_update.bin 后放入 voice/firmware/ 并用小扳手烧录",
        ],
    }


def export_su03t_project(
    lexicon: dict[str, Any] | None = None,
    *,
    out_path: Path | None = None,
    enable_self_study: bool = False,
    volume: int | None = None,
    speed: int | None = None,
    sensitivity: str = "middle",
    version_note: str = "CleverDog-AI",
) -> dict[str, Any]:
    """Generate an importable smartpi.cn SU-03T project JSON from voice/lexicon.json."""
    lex = lexicon if lexicon is not None else json.loads(LEXICON_PATH.read_text(encoding="utf-8"))
    validation = validate_lexicon(lex)
    if not validation["ok"]:
        raise ValueError("Lexicon validation failed: " + "; ".join(validation["errors"]))

    tpl_path = _find_official_template()
    tpl = json.loads(tpl_path.read_text(encoding="utf-8"))
    base_ver = copy.deepcopy(tpl["_ver_list"][-1])

    # Preserve existing pinyin mappings from template so unchanged wake words keep exact tones.
    existing_pinyin: dict[str, str] = {}
    for ver in tpl["_ver_list"]:
        try:
            wk = json.loads(ver["wakeup"])
            for w in wk.get("wakeupWord", []):
                if w.get("word") and w.get("piny"):
                    existing_pinyin[w["word"]] = w["piny"]
        except Exception:
            pass

    wake_items = [it for it in lex["items"] if it.get("kind") == "wake"]
    cmd_items = [it for it in lex["items"] if it.get("kind") == "command"]

    # Build wakeup section
    wakeup_words = []
    wake_replies: list[str] = []
    for it in wake_items:
        explicit_piny = it.get("pinyin")
        for idx, phrase in enumerate(it.get("phrases") or []):
            ps = str(phrase).strip()
            if not ps:
                continue
            piny = (
                explicit_piny
                if isinstance(explicit_piny, str) and idx == 0
                else _to_pinyin(ps, existing_pinyin)
            )
            wakeup_words.append(
                {
                    "word": ps,
                    "tips": "",
                    "piny": piny,
                    "score": "",
                    "evaluate": "",
                }
            )
        rep = _export_reply_text(it)
        if rep and rep not in wake_replies:
            wake_replies.append(rep)
    if not wake_replies:
        wake_replies = ["\u6211\u5728"]

    wakeup_obj = {
        "wakeupSensitive": sensitivity if sensitivity in ("low", "middle", "high") else "middle",
        "wakeupWord": wakeup_words,
        "wakeReply": wake_replies,
    }

    # Build cmd and action_config sections
    cmd_words = []
    # The wake word also makes the cat stand up: send the wake item's serial byte
    # (UNVERIFIED on smartpi.cn: whether wakeup_uni accepts ctrl_items like a command action).
    wake_hx = next(
        (_serial_to_hex(w.get("serial")) for w in wake_items if _serial_to_hex(w.get("serial"))),
        None,
    )
    action_config = [
        {
            "action": "wakeup_uni",
            "word": "|".join(w["word"] for w in wakeup_words),
            "trigger_items": [],
            "ctrl_items": [_make_uart_ctrl_item(wake_hx)] if wake_hx else [],
        }
    ]
    used_action_ids: set[str] = {"wakeup_uni"}
    seq_idx = 1
    action_id_by_item: dict[int, str] = {}

    for idx, it in enumerate(cmd_items, start=1):
        phrases = [str(p).strip() for p in (it.get("phrases") or []) if str(p).strip()]
        word_expr = "|".join(phrases)
        reply = _export_reply_text(it)
        hx = _serial_to_hex(it.get("serial"))

        if hx and hx in _SERIAL_TO_ACTION_ID and _SERIAL_TO_ACTION_ID[hx] not in used_action_ids:
            act_id = _SERIAL_TO_ACTION_ID[hx]
        else:
            while True:
                cand = f"CMD{seq_idx:02d}"
                seq_idx += 1
                if cand not in used_action_ids:
                    act_id = cand
                    break
        used_action_ids.add(act_id)
        try:
            action_id_by_item[int(it["id"])] = act_id
        except (KeyError, TypeError, ValueError):
            pass

        cmd_entry: dict[str, Any] = {
            "trigger": ["cmd"],
            "isCMD": True,
            "action": act_id,
            "tips": "",
            "word": word_expr,
            "wordTips": "",
            "reply": reply,
            "replyTips": "",
            "trigTips": "",
        }
        if idx == 1:
            cmd_entry["num"] = "1"
        cmd_words.append(cmd_entry)

        ctrl_items = [_make_uart_ctrl_item(hx)] if hx else []
        action_config.append(
            {
                "action": act_id,
                "word": word_expr,
                "trigger_items": [],
                "ctrl_items": ctrl_items,
            }
        )

    cmd_obj = {
        "cmdSensitivity": sensitivity if sensitivity in ("low", "middle", "high") else "middle",
        "cmdWord": cmd_words,
        "cmdReply": [w["word"].split("|")[0] for w in cmd_words[:9]],
        "cmdWrong": {"word": "", "wordTips": ""},
    }

    # Other config (exit timeout)
    other_obj = json.loads(base_ver["other_config"])
    other_obj["exitTime"] = int(lex.get("wake_timeout_sec", 300))

    # Study config (built-in offline voice self-learning toggle)
    study_obj = json.loads(base_ver["study_config"])
    study_obj["open"] = "1" if enable_self_study else "0"

    # Speaker config
    voice_obj = json.loads(base_ver["custom_voice"])
    if volume is not None:
        voice_obj["volume"] = max(10, min(100, int(volume)))
    if speed is not None:
        voice_obj["speed"] = max(0, min(100, int(speed)))

    now = dt.datetime.now()
    ver_tag = now.strftime("%Y%m%d001")
    new_ver = copy.deepcopy(base_ver)
    new_ver["version"] = ver_tag
    new_ver["version_describe"] = version_note
    new_ver["wakeup"] = json.dumps(wakeup_obj, ensure_ascii=False, separators=(",", ":"))
    new_ver["cmd"] = json.dumps(cmd_obj, ensure_ascii=False, separators=(",", ":"))
    new_ver["action_config"] = json.dumps(action_config, ensure_ascii=False, separators=(",", ":"))
    new_ver["other_config"] = json.dumps(other_obj, ensure_ascii=False, separators=(",", ":"))
    new_ver["study_config"] = json.dumps(study_obj, ensure_ascii=False, separators=(",", ":"))
    new_ver["custom_voice"] = json.dumps(voice_obj, ensure_ascii=False, separators=(",", ":"))
    new_ver["create_time"] = int(now.timestamp())

    exported = copy.deepcopy(tpl)
    exported["_ver_list"] = [new_ver]

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    target = out_path if out_path is not None else (OUT_DIR / f"su03t_cleverdog_{now.strftime('%Y%m%d_%H%M%S')}.json")
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(exported, ensure_ascii=False, indent=2), encoding="utf-8")

    # Also update a stable 'latest' copy for easy upload to smartpi.cn
    latest = OUT_DIR / "su03t_cleverdog_latest.json"
    if target.resolve() != latest.resolve():
        latest.write_text(json.dumps(exported, ensure_ascii=False, indent=2), encoding="utf-8")

    binding = build_audio_binding(lex)
    for entry in binding["bindings"]:
        iid = entry.get("item_id")
        if iid in action_id_by_item:
            entry["action_hint"] = action_id_by_item[iid]
    binding_path = OUT_DIR / "audio_binding.json"
    binding_path.write_text(json.dumps(binding, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    next_steps = [
        "Open https://www.smartpi.cn -> Product Management -> Import Product JSON.",
        f"Upload {latest} (or {target}).",
    ]
    if binding["bindings"]:
        next_steps.append(
            f"Upload personalized audio per {binding_path} "
            f"({len(binding['bindings'])} bindings, {binding['total_bytes']} bytes referenced)."
        )
    next_steps.extend(
        [
            "Click 'Publish / Build SDK Firmware' (~1-2 min) and download jx_su_03t_release_update.bin.",
            "Place the downloaded *_update.bin in voice/firmware/ and flash via voice/su03t_flash.py or the sim web panel.",
        ]
    )

    return {
        "ok": True,
        "exported_json": str(target),
        "latest_json": str(latest),
        "audio_binding_json": str(binding_path),
        "audio_binding": binding,
        "template_used": str(tpl_path),
        "version": ver_tag,
        "wake_words": [w["word"] for w in wakeup_words],
        "command_count": len(cmd_words),
        "enable_self_study": bool(enable_self_study),
        "validation": validation,
        "next_steps": next_steps,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Export voice/lexicon.json to smartpi.cn SU-03T project JSON")
    parser.add_argument("--out", default="", help="Output JSON path (optional)")
    parser.add_argument("--self-study", action="store_true", help="Enable SU-03T built-in offline voice self-learning")
    parser.add_argument("--volume", type=int, default=None, help="Speaker volume 10..100")
    parser.add_argument("--speed", type=int, default=None, help="Speaker speed 0..100")
    parser.add_argument("--sensitivity", default="middle", choices=["low", "middle", "high"])
    args = parser.parse_args()

    res = export_su03t_project(
        out_path=Path(args.out) if args.out else None,
        enable_self_study=args.self_study,
        volume=args.volume,
        speed=args.speed,
        sensitivity=args.sensitivity,
    )
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
