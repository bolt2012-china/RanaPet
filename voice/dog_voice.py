"""CleverDog PC voice runtime (replaces Tianwen / mirrors SU-03T voice/lexicon.json).

Can drive:
  --backend http   : live browser 3D digital twin (sim/server.py @ http://127.0.0.1:8765)
  --backend sim    : in-process simulator
  --port COMx      : direct raw single-byte UART to STM32 USART1 (9600) or USART3 (115200)

Text mode always works. Microphone mode uses the Windows Chinese speech
recognizer when installed. Replies play through Windows SAPI TTS.
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from voice.engine import Engine

LEXICON = Path(__file__).with_name("lexicon.json")


def main() -> int:
    parser = argparse.ArgumentParser(description="CleverDog SU-03T-compatible PC voice runtime")
    parser.add_argument("--text", action="store_true", help="type phrases instead of using the mic")
    parser.add_argument("--mic", action="store_true", help="Windows speech recognition")
    parser.add_argument("--backend", default="", choices=["", "sim", "http", "loopback"], help="drive CleverDog SDK backend")
    parser.add_argument("--url", default="http://127.0.0.1:8765", help="sim/server.py URL when --backend http")
    parser.add_argument("--port", default="", help="serial port to STM32 USART1 (9600) or USART3 (115200)")
    parser.add_argument("--baud", type=int, default=0, help="override serial baud rate (default from lexicon.json)")
    parser.add_argument("--no-speak", action="store_true", help="print replies, do not play TTS")
    parser.add_argument("--list", action="store_true", help="print the lexicon and exit")
    args = parser.parse_args()

    if args.list:
        print(LEXICON.read_text(encoding="utf-8"))
        return 0

    engine = Engine.from_lexicon(LEXICON)
    baud = args.baud or _baud()
    port = _open_port(args.port, baud)
    dog = _open_sdk(args.backend, args.url)
    speak = (lambda text: None) if args.no_speak else _speak

    try:
        if args.mic:
            return _mic_loop(engine, port, dog, speak)
        return _text_loop(engine, port, dog, speak)
    finally:
        if dog is not None:
            dog.close()
        if port is not None:
            port.close()


def _baud() -> int:
    return int(json.loads(LEXICON.read_text(encoding="utf-8")).get("serial_baud", 9600))


def _open_sdk(backend: str, url: str):
    if not backend:
        return None
    from sdk.dog import CleverDog

    dog = CleverDog.connect(backend, url=url)
    print(f"SDK backend connected: {backend}" + (f" ({url})" if backend == "http" else ""))
    return dog


def _open_port(name: str, baud: int):
    if not name:
        return None
    try:
        import serial
    except ImportError:
        print("Missing pyserial: pip install pyserial", file=sys.stderr)
        raise SystemExit(1)
    ser = serial.Serial(name, baud, timeout=0)
    print(f"Serial {name} @ {baud}")
    return ser


def _text_loop(engine: Engine, port, dog, speak) -> int:
    print("Text mode: enter wake word first, then commands. Blank line exits.")
    while True:
        try:
            line = input("> ")
        except EOFError:
            return 0
        if not line.strip():
            return 0
        _handle(engine, line, port, dog, speak)


def _mic_loop(engine: Engine, port, dog, speak) -> int:
    phrases = []
    for item in engine.items:
        phrases.extend(item.phrases)
    print("Mic mode. Phrases:", " / ".join(phrases))
    proc = subprocess.Popen(
        ["powershell", "-NoProfile", "-File", _write_listener(phrases)],
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    assert proc.stdout is not None
    try:
        for line in proc.stdout:
            line = line.strip()
            if not line:
                continue
            if line.startswith("ERR "):
                print(line)
                return 1
            print("Heard:", line)
            _handle(engine, line, port, dog, speak)
    finally:
        proc.kill()
    return 0


def _handle(engine: Engine, text: str, port, dog, speak) -> None:
    decision = engine.feed(text, time.time())
    if decision is None:
        print("Ignored (asleep or phrase not in lexicon)")
        return
    item = decision.item
    print(
        f"Matched id={item.id} {item.phrases[0]} reply={item.reply!r} "
        f"reply_audio={item.reply_audio!r} action_music={item.action_music!r}"
    )
    # Action music only on the voice path (2A); bluetooth/AI never reach here.
    play_music = bool(item.action_music and (decision.serial_byte is not None or item.sign is not None))
    # Audio runs on its own thread so the action (serial byte) starts together with it.
    _start_feedback(item, speak, play_music)
    if decision.serial_byte:
        if port is not None:
            port.write(decision.serial_byte)
            port.flush()
            print(f"Sent serial byte: 0x{decision.serial_byte[0]:02X}")
        if dog is not None:
            dog.execute_action(decision.serial_byte[0])
            print(f"Dispatched to SDK: 0x{decision.serial_byte[0]:02X}")


def _start_feedback(item, speak, play_music: bool) -> threading.Thread:
    """Play the reply (audio file, else TTS) then the action music, without blocking the caller.

    Not a daemon thread: the process waits for the clip to finish before exiting.
    """
    def run() -> None:
        played_reply = False
        if item.reply_audio:
            played_reply = _play_audio_ref(item.reply_audio)
        if not played_reply and item.reply:
            speak(item.reply)
        if play_music and item.action_music:
            _play_audio_ref(item.action_music)

    thread = threading.Thread(target=run, name="voice-feedback")
    thread.start()
    return thread


def _play_audio_ref(ref: str) -> bool:
    """Play a lexicon audio ref from voice/sounds/. Returns True if a file was played."""
    from voice.audio_assets import resolve_audio_path

    path = resolve_audio_path(ref)
    if path is None or not path.is_file():
        print(f"Audio missing: {ref}")
        return False
    return _play_audio_file(path)


def _play_audio_file(path: Path) -> bool:
    """Play wav/mp3 with the OS default player (winsound / afplay / ffplay)."""
    suffix = path.suffix.lower()
    try:
        if suffix == ".wav" and sys.platform.startswith("win"):
            import winsound

            winsound.PlaySound(str(path), winsound.SND_FILENAME)
            print(f"Played audio: {path.name}")
            return True
        if sys.platform.startswith("win"):
            # Synchronous-ish play via Windows Media Player ActiveX when available.
            literal = str(path).replace("'", "''")
            ps = _ps1(
                f"""
Add-Type -AssemblyName presentationCore
$p = New-Object System.Windows.Media.MediaPlayer
$p.Open([Uri]::new('{literal}'))
$sw = [Diagnostics.Stopwatch]::StartNew()
while (-not $p.NaturalDuration.HasTimeSpan) {{
  if ($sw.ElapsedMilliseconds -gt 3000) {{ break }}
  Start-Sleep -Milliseconds 50
}}
$p.Play()
if ($p.NaturalDuration.HasTimeSpan) {{
  Start-Sleep -Milliseconds ([int]$p.NaturalDuration.TimeSpan.TotalMilliseconds + 120)
}} else {{
  Start-Sleep -Milliseconds 1500
}}
$p.Stop(); $p.Close()
"""
            )
            subprocess.run(
                ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(ps)],
                check=False,
            )
        elif sys.platform == "darwin":
            subprocess.run(["afplay", str(path)], check=False)
        else:
            for cmd in (("ffplay", "-nodisp", "-autoexit", "-loglevel", "quiet", str(path)), ("aplay", str(path))):
                try:
                    subprocess.run(list(cmd), check=False)
                    break
                except FileNotFoundError:
                    continue
        print(f"Played audio: {path.name}")
        return True
    except Exception as exc:
        print(f"Audio play failed ({path.name}): {exc}")
        return False


def _speak(text: str) -> None:
    path = _ps1(
        f"""
Add-Type -AssemblyName System.Speech
$s = New-Object System.Speech.Synthesis.SpeechSynthesizer
$s.Speak((Get-Content -Raw -Encoding UTF8 -LiteralPath '{_utf8_file(text)}'))
"""
    )
    subprocess.run(
        ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(path)],
        check=False,
    )


def _write_listener(phrases: list[str]) -> str:
    joined = "\n".join(phrases)
    phrase_file = _utf8_file(joined)
    script = f"""
[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false)
Add-Type -AssemblyName System.Speech
$engine = New-Object System.Speech.Recognition.SpeechRecognitionEngine
$zh = $engine.InstalledRecognizers() | Where-Object {{ $_.Culture.Name -like 'zh*' }} | Select-Object -First 1
if (-not $zh) {{
  Write-Output 'ERR No Chinese speech recognizer installed in Windows. Use --text mode.'
  exit 1
}}
$engine = New-Object System.Speech.Recognition.SpeechRecognitionEngine($zh)
$engine.SetInputToDefaultAudioDevice()
$choices = New-Object System.Speech.Recognition.Choices
Get-Content -Encoding UTF8 -LiteralPath '{phrase_file}' | ForEach-Object {{
  if ($_.Trim()) {{ $choices.Add($_.Trim()) }}
}}
$builder = New-Object System.Speech.Recognition.GrammarBuilder($zh.Culture)
$builder.Append($choices)
$engine.LoadGrammar((New-Object System.Speech.Recognition.Grammar($builder)))
while ($true) {{
  $result = $engine.Recognize()
  if ($result) {{ Write-Output $result.Text }}
}}
"""
    return str(_ps1(script))


def _utf8_file(text: str) -> Path:
    handle = tempfile.NamedTemporaryFile(
        prefix="cleverdog-", suffix=".txt", delete=False, mode="w", encoding="utf-8"
    )
    handle.write(text)
    handle.close()
    return Path(handle.name)


def _ps1(body: str) -> Path:
    handle = tempfile.NamedTemporaryFile(
        prefix="cleverdog-", suffix=".ps1", delete=False, mode="w", encoding="utf-8-sig"
    )
    handle.write(body)
    handle.close()
    return Path(handle.name)


if __name__ == "__main__":
    raise SystemExit(main())
