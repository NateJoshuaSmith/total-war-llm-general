"""Flip Napoleon's fullscreen setting without touching any other preference."""

from __future__ import annotations

import re
from typing import Protocol

_FULLSCREEN = re.compile(r"(gfx_fullscreen\s+)(true|false)", re.IGNORECASE)


class PreferencesStore(Protocol):
    def read_bytes(self) -> bytes | None: ...
    def write_bytes(self, data: bytes) -> None: ...
    def backup_once(self, original: bytes) -> None: ...


def windowed_text(text: str) -> str:
    """Return the same preferences text with gfx_fullscreen set to false."""
    updated, count = _FULLSCREEN.subn(r"\1false", text, count=1)
    if count != 1:
        raise ValueError("preferences.script.txt has no gfx_fullscreen line")
    return updated


def windowed_bytes(original: bytes) -> bytes:
    """UTF-16 preferences bytes with only gfx_fullscreen changed to false."""
    if not original.startswith((b"\xff\xfe", b"\xfe\xff")):
        raise UnicodeError("not UTF-16 with a BOM")
    text = original.decode("utf-16")
    updated = windowed_text(text)
    if original.startswith(b"\xff\xfe"):
        return b"\xff\xfe" + updated.encode("utf-16-le")
    return b"\xfe\xff" + updated.encode("utf-16-be")


def enable_windowed(store: PreferencesStore) -> bytes:
    """Back up the file, set gfx_fullscreen false, and return the original bytes."""
    original = store.read_bytes()
    if original is None:
        raise FileNotFoundError("preferences.script.txt")
    store.backup_once(original)
    store.write_bytes(windowed_bytes(original))
    return original


def restore_preferences(store: PreferencesStore, original: bytes) -> None:
    """Put the original bytes back, even if the run failed."""
    store.write_bytes(original)
