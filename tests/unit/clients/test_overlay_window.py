from tw_general.clients.overlay_window import OVERLAY_WIDTH, overlay_box


def test_overlay_sits_in_the_top_right_of_the_game_client() -> None:
    x, y, width, height = overlay_box((100, 40, 1920, 1080))
    assert width == OVERLAY_WIDTH
    assert x == 100 + 1920 - OVERLAY_WIDTH - 16
    assert y == 40 + 16
    assert height <= 360
