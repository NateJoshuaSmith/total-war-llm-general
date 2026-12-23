from pathlib import Path

import pytest

from tw_general.clients.overlay_window import OverlayStartError
from tw_general.controllers import overlay


def test_overlay_writes_a_clear_line_when_the_window_cannot_open(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def boom(*args: object, **kwargs: object) -> None:
        raise OverlayStartError("Can't find a usable init.tcl")

    monkeypatch.setattr(overlay, "run_overlay_loop", boom)
    with pytest.raises(SystemExit) as caught:
        overlay.main(["--run-dir", str(tmp_path)])
    assert caught.value.code == 1
    assert (
        capsys.readouterr().out == "overlay: could not open window: Can't find a usable init.tcl\n"
    )
