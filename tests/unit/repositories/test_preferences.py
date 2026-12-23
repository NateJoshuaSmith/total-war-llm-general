from pathlib import Path

from tw_general.repositories.preferences import PreferencesRepository
from tw_general.services.windowed_mode import enable_windowed, restore_preferences, windowed_bytes

_TEXT = (
    "gfx_fullscreen true;\r\n"
    "x_res 1920;\r\n"
    "y_res 1080;\r\n"
    "x_pos 0;\r\n"
    "y_pos 0;\r\n"
    "gfx_vsync true;\r\n"
)


def _utf16(text: str) -> bytes:
    return b"\xff\xfe" + text.encode("utf-16-le")


def test_windowed_edit_flips_only_gfx_fullscreen_and_keeps_utf16_bom(tmp_path: Path) -> None:
    path = tmp_path / "preferences.script.txt"
    original = _utf16(_TEXT)
    path.write_bytes(original)
    store = PreferencesRepository(tmp_path)

    saved = enable_windowed(store)
    edited = path.read_bytes()

    assert saved == original
    assert edited.startswith(b"\xff\xfe")
    assert edited.decode("utf-16") == _TEXT.replace("gfx_fullscreen true;", "gfx_fullscreen false;")
    assert windowed_bytes(original) == edited
    # Every other character is unchanged: putting true back recovers the original text.
    assert edited.decode("utf-16").replace("gfx_fullscreen false;", "gfx_fullscreen true;") == _TEXT
    backup = Path(str(path) + ".twllm-backup")
    assert backup.read_bytes() == original

    restore_preferences(store, saved)
    assert path.read_bytes() == original


def test_restore_returns_the_original_bytes_even_when_already_windowed(tmp_path: Path) -> None:
    path = tmp_path / "preferences.script.txt"
    original = _utf16(_TEXT.replace("gfx_fullscreen true;", "gfx_fullscreen false;"))
    path.write_bytes(original)
    store = PreferencesRepository(tmp_path)
    saved = enable_windowed(store)
    restore_preferences(store, saved)
    assert path.read_bytes() == original
