import os
from pathlib import Path

import pytest

from tw_general.clients.overlay_window import OVERLAY_WIDTH, ensure_tcl_library, overlay_box


def test_overlay_sits_in_the_top_right_of_the_game_client() -> None:
    x, y, width, height = overlay_box((100, 40, 1920, 1080))
    assert width == OVERLAY_WIDTH
    assert x == 100 + 1920 - OVERLAY_WIDTH - 16
    assert y == 40 + 16
    assert height <= 360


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
