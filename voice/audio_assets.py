"""Local audio asset helpers for SU-03T custom reply SFX and action music.

Assets live under voice/sounds/. Lexicon items may reference them via:
  reply_audio:  "sounds/live_yaru.mp3"   (replaces TTS reply)
  action_music: "sounds/matcha_like.mp3" (plays when voice triggers that command)
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any

VOICE_DIR = Path(__file__).resolve().parent
SOUNDS_DIR = VOICE_DIR / "sounds"
ALLOWED_EXT = {".wav", ".mp3"}
# Soft per-file guidance for SU-03T 2MB flash budget
SUGGEST_MAX_BYTES = 200 * 1024
FLASH_BUDGET_BYTES = 2 * 1024 * 1024

_SAFE_NAME = re.compile(r"^[A-Za-z0-9_-]{1,48}$")


def ensure_sounds_dir() -> Path:
    SOUNDS_DIR.mkdir(parents=True, exist_ok=True)
    return SOUNDS_DIR


def normalize_audio_ref(raw: str | None) -> str | None:
    """Normalize a lexicon audio field to 'sounds/<file>' or None."""
    if raw is None:
        return None
    s = str(raw).strip().replace("\\", "/")
    if not s:
        return None
    if s.startswith("./"):
        s = s[2:]
    if "/" not in s:
        s = f"sounds/{s}"
    if not s.startswith("sounds/"):
        raise ValueError(f"audio path must be under sounds/, got {raw!r}")
    name = s.split("/", 1)[1]
    if "/" in name or name in ("", ".", ".."):
        raise ValueError(f"audio filename must be a single path segment, got {raw!r}")
    stem = Path(name).stem
    ext = Path(name).suffix.lower()
    if ext not in ALLOWED_EXT:
        raise ValueError(f"audio must be .wav or .mp3, got {raw!r}")
    if not _SAFE_NAME.fullmatch(stem):
        raise ValueError(f"audio filename stem must be [A-Za-z0-9_-], got {stem!r}")
    return f"sounds/{stem}{ext}"


def resolve_audio_path(ref: str | None, *, base: Path | None = None) -> Path | None:
    """Resolve a normalized 'sounds/...' ref to an absolute Path."""
    if not ref:
        return None
    norm = normalize_audio_ref(ref)
    assert norm is not None
    root = base or VOICE_DIR
    return (root / norm).resolve()


SILENT_MAX_DB = -60.0
_silence_cache: dict[tuple[str, int, int], bool | None] = {}


def is_silent(path: Path) -> bool | None:
    """True when the clip's peak is below -60 dB (e.g. a video exported with an empty audio track).

    Returns None when ffmpeg is unavailable or the file cannot be decoded. Cached per file version.
    """
    ffmpeg = shutil.which("ffmpeg")
    if ffmpeg is None or not path.is_file():
        return None
    st = path.stat()
    key = (str(path), st.st_mtime_ns, st.st_size)
    if key in _silence_cache:
        return _silence_cache[key]
    result: bool | None = None
    try:
        proc = subprocess.run(
            [ffmpeg, "-hide_banner", "-nostats", "-i", str(path), "-af", "volumedetect", "-f", "null", os.devnull],
            capture_output=True, text=True, timeout=15, check=False,
        )
        match = re.search(r"max_volume:\s*(-?[\d.]+|-inf) dB", proc.stderr)
        if match:
            result = match.group(1) == "-inf" or float(match.group(1)) < SILENT_MAX_DB
    except (OSError, subprocess.SubprocessError):
        result = None
    _silence_cache[key] = result
    return result


def list_sounds() -> list[dict[str, Any]]:
    ensure_sounds_dir()
    out: list[dict[str, Any]] = []
    for p in sorted(SOUNDS_DIR.iterdir()):
        if not p.is_file() or p.suffix.lower() not in ALLOWED_EXT:
            continue
        size = p.stat().st_size
        out.append(
            {
                "name": p.name,
                "ref": f"sounds/{p.name}",
                "size_bytes": size,
                "ext": p.suffix.lower(),
                "oversize_hint": size > SUGGEST_MAX_BYTES,
                "silent": is_silent(p),
            }
        )
    return out


def validate_audio_fields(item: dict[str, Any], *, base: Path | None = None, require_files: bool = True) -> list[str]:
    """Return error strings for reply_audio / action_music on one lexicon item."""
    errors: list[str] = []
    iid = item.get("id")
    for key in ("reply_audio", "action_music"):
        raw = item.get(key)
        if raw is None or raw == "":
            continue
        try:
            norm = normalize_audio_ref(raw)
        except ValueError as exc:
            errors.append(f"item id={iid} {key}: {exc}")
            continue
        item[key] = norm  # normalize in place for callers that persist
        if require_files:
            path = resolve_audio_path(norm, base=base)
            if path is None or not path.is_file():
                errors.append(f"item id={iid} {key}: file not found: {norm}")
    return errors


def audio_budget(lexicon: dict[str, Any], *, base: Path | None = None) -> dict[str, Any]:
    """Sum unique referenced audio files and warn near the 2MB SU-03T flash limit."""
    refs: set[str] = set()
    sources = list(lexicon.get("items") or [])
    if isinstance(lexicon.get("touch"), dict):
        sources.append(lexicon["touch"])
    for it in sources:
        for key in ("reply_audio", "action_music"):
            raw = it.get(key)
            if not raw:
                continue
            try:
                refs.add(normalize_audio_ref(raw) or "")
            except ValueError:
                pass
    refs.discard("")
    total = 0
    missing: list[str] = []
    files: list[dict[str, Any]] = []
    for ref in sorted(refs):
        path = resolve_audio_path(ref, base=base)
        if path is None or not path.is_file():
            missing.append(ref)
            continue
        size = path.stat().st_size
        total += size
        files.append({"ref": ref, "size_bytes": size})
    return {
        "file_count": len(files),
        "total_bytes": total,
        "flash_budget_bytes": FLASH_BUDGET_BYTES,
        "near_limit": total > int(FLASH_BUDGET_BYTES * 0.7),
        "over_budget": total > FLASH_BUDGET_BYTES,
        "missing": missing,
        "files": files,
    }


def music_binding_token(phrase: str) -> str:
    """Synthetic reply 词条 used when action_music is set but reply text is empty."""
    p = str(phrase or "").strip() or "动作"
    # Keep short for SU-03T UI; Chinese brackets mark non-spoken binding keys.
    return f"【配乐_{p}】"


def save_uploaded_sound(filename: str, data: bytes) -> dict[str, Any]:
    """Write an uploaded wav/mp3 into voice/sounds/ with a safe name."""
    ensure_sounds_dir()
    name = Path(filename).name
    stem = Path(name).stem
    ext = Path(name).suffix.lower()
    if ext not in ALLOWED_EXT:
        raise ValueError("only .wav or .mp3 uploads are allowed")
    # Sanitize stem
    safe = re.sub(r"[^A-Za-z0-9_-]+", "_", stem).strip("_") or "clip"
    safe = safe[:48]
    out_name = f"{safe}{ext}"
    target = SOUNDS_DIR / out_name
    # Avoid clobbering: add numeric suffix
    n = 1
    while target.exists():
        out_name = f"{safe}_{n}{ext}"
        target = SOUNDS_DIR / out_name
        n += 1
    if len(data) > FLASH_BUDGET_BYTES:
        raise ValueError("file larger than SU-03T 2MB flash budget")
    target.write_bytes(data)
    return {
        "ok": True,
        "name": out_name,
        "ref": f"sounds/{out_name}",
        "size_bytes": len(data),
        "oversize_hint": len(data) > SUGGEST_MAX_BYTES,
    }
