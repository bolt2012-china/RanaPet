from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path


_STRIP = " \t\r\n，。,.!！?？、"


@dataclass(frozen=True)
class Item:
    id: int
    kind: str
    phrases: tuple[str, ...]
    reply: str
    serial: str | None
    sign: int | None
    reply_audio: str | None = None
    action_music: str | None = None
    face_mode: int | None = None
    # Phrases only the PC simulator / PC voice loop should match (e.g. the Latin
    # name "Rana"). The SU-03T chip can only recognise Chinese words.
    sim_phrases: tuple[str, ...] = ()


@dataclass(frozen=True)
class Decision:
    item: Item
    serial_byte: bytes | None


class Engine:
    def __init__(self, items: list[Item], wake_timeout_sec: float):
        self.items = items
        self.wake_timeout_sec = wake_timeout_sec
        self.awake = False
        self.awake_until = 0.0
        self.touch: dict | None = None

    @classmethod
    def from_lexicon(cls, path: Path | None = None) -> "Engine":
        path = path or Path(__file__).with_name("lexicon.json")
        data = json.loads(path.read_text(encoding="utf-8"))
        items = []
        for raw in data["items"]:
            ra = raw.get("reply_audio") or None
            am = raw.get("action_music") or None
            if ra == "":
                ra = None
            if am == "":
                am = None
            fm = raw.get("face_mode")
            items.append(
                Item(
                    id=int(raw["id"]),
                    kind=raw["kind"],
                    phrases=tuple(raw["phrases"]),
                    reply=raw.get("reply") or "",
                    serial=raw.get("serial"),
                    sign=raw.get("sign"),
                    reply_audio=ra,
                    action_music=am,
                    face_mode=int(fm) if fm is not None else None,
                    sim_phrases=tuple(raw.get("sim_phrases") or ()),
                )
            )
        eng = cls(items, float(data["wake_timeout_sec"]))
        touch = data.get("touch")
        eng.touch = dict(touch) if isinstance(touch, dict) else None
        return eng

    def feed(self, text: str, now: float) -> Decision | None:
        self._expire(now)
        item = self._match(text, allow_command=self.awake)
        if item is None:
            return None
        self.awake = True
        self.awake_until = now + self.wake_timeout_sec
        serial = None
        if item.serial:
            # Support hex serials like "0x44" / "44" as well as single ASCII chars
            s = str(item.serial)
            if s.lower().startswith("0x"):
                serial = bytes([int(s, 16) & 0xFF])
            elif len(s) == 2 and all(c in "0123456789abcdefABCDEF" for c in s):
                serial = bytes([int(s, 16) & 0xFF])
            else:
                serial = s.encode("ascii")[:1]
        return Decision(item=item, serial_byte=serial)

    def _expire(self, now: float) -> None:
        if self.awake and now >= self.awake_until:
            self.awake = False

    def _match(self, text: str, allow_command: bool) -> Item | None:
        normalized = _normalize(text)
        if not normalized:
            return None
        found: list[tuple[int, Item]] = []
        for item in self.items:
            if item.kind == "command" and not allow_command:
                continue
            for phrase in (*item.phrases, *item.sim_phrases):
                key = _normalize(phrase)
                if key and key in normalized:
                    found.append((len(key), item))
        if not found:
            return None
        found.sort(key=lambda pair: pair[0], reverse=True)
        return found[0][1]


def _normalize(text: str) -> str:
    out = text.strip().lower()
    for ch in _STRIP:
        out = out.replace(ch, "")
    return out
