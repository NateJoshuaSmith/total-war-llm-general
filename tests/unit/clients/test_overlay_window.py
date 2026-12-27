import os
from pathlib import Path

import pytest

from tw_general.clients.overlay_window import (
    OVERLAY_WIDTH,
    TK_DEFAULT_FONT,
    WINDOW_ALPHA,
    ensure_tcl_library,
    overlay_box,
    pick_font_family,
)


def test_overlay_alpha_is_almost_opaque() -> None:
    assert WINDOW_ALPHA == 0.97


def test_font_picker_falls_back_when_palatino_linotype_is_missing() -> None:
    assert pick_font_family(("Segoe UI", "Georgia", "Arial")) == "Georgia"
    assert pick_font_family(("Segoe UI", "Arial")) == TK_DEFAULT_FONT
    assert pick_font_family(("Palatino Linotype", "Georgia")) == "Palatino Linotype"


def test_overlay_sits_on_the_left_below_the_advisor_box() -> None:
    x, y, width, max_height = overlay_box((100, 40, 1920, 1080))
    assert width == OVERLAY_WIDTH == 340
    assert x == 100 + 16
    assert y == 40 + 260
    assert max_height == int(1080 * 0.4)


def test_overlay_menu_offset_and_height_cap_scale_with_client_height() -> None:
    x, y, width, max_height = overlay_box((0, 0, 1280, 720))
    assert width == OVERLAY_WIDTH
    assert x == 16
    assert y == round(260 * 720 / 1080)
    assert max_height == int(720 * 0.4)


def test_sets_tcl_and_tk_library_from_the_base_prefix(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    tcl = tmp_path / "tcl" / "tcl8.6"
    tk_dir = tmp_path / "tcl" / "tk8.6"
    tcl.mkdir(parents=True)
    tk_dir.mkdir()
    monkeypatch.delenv("TCL_LIBRARY", raising=False)
    monkeypatch.delenv("TK_LIBRARY", raising=False)
    ensure_tcl_library(tmp_path)
    assert os.environ["TCL_LIBRARY"] == str(tcl)
    assert os.environ["TK_LIBRARY"] == str(tk_dir)


def test_leaves_tcl_and_tk_library_alone_when_already_set(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "tcl" / "tcl8.6").mkdir(parents=True)
    (tmp_path / "tcl" / "tk8.6").mkdir()
    monkeypatch.setenv("TCL_LIBRARY", "already-tcl")
    monkeypatch.setenv("TK_LIBRARY", "already-tk")
    ensure_tcl_library(tmp_path)
    assert os.environ["TCL_LIBRARY"] == "already-tcl"
    assert os.environ["TK_LIBRARY"] == "already-tk"
