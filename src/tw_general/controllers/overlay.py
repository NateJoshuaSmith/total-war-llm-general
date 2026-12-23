"""Show the general's latest plan and orders over the game."""

import argparse
import time
from pathlib import Path

from tw_general.clients.overlay_window import (
    OverlayContent,
    OverlayStartError,
    foreground_window_class,
    run_overlay_loop,
)
from tw_general.clients.screenshot import ScreenshotClient
from tw_general.repositories.run_files import RunLogs
from tw_general.services.overlay_display import OverlayView, format_decisions

_FOCUS_EVERY_S = 5.0


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Show the current plan and latest orders over the game. Click-through."
    )
    parser.add_argument("--run-dir", required=True, help="Run folder with decisions.jsonl.")
    return parser


def _paint(view: OverlayView) -> OverlayContent:
    return OverlayContent(
        surveying=view.surveying,
        header=view.header,
        subtitle=view.subtitle,
        plan=view.plan,
        signature=view.signature,
        orders_heading=view.orders_heading,
        orders=view.orders,
        staff_heading=view.staff_heading,
        staff=view.staff,
        rejected=view.rejected,
        status=view.status,
        studying=view.studying,
    )


def _content(run_dir: Path) -> OverlayContent:
    return _paint(format_decisions(RunLogs(run_dir).decision_text()))


def main(argv: list[str] | None = None) -> None:
    args = _parser().parse_args(argv)
    run_dir = Path(args.run_dir)
    run_dir.mkdir(parents=True, exist_ok=True)
    logs = RunLogs(run_dir)
    shots = ScreenshotClient(run_dir)
    last_focus = 0.0
    shot_taken = False

    def read_content() -> OverlayContent:
        return _content(run_dir)

    def on_tick() -> None:
        nonlocal last_focus, shot_taken
        now = time.monotonic()
        if now - last_focus >= _FOCUS_EVERY_S:
            stamp = time.strftime("%Y-%m-%d %H:%M:%S")
            logs.append_overlay_focus(f"{stamp} {foreground_window_class() or '-'}")
            last_focus = now
        if not shot_taken and not read_content().surveying:
            shots.take("overlay")
            shot_taken = True

    try:
        run_overlay_loop(
            read_content,
            on_tick=on_tick,
            should_stop=logs.overlay_stop_requested,
        )
    except OverlayStartError as error:
        print(f"overlay: could not open window: {error}", flush=True)
        raise SystemExit(1) from error


if __name__ == "__main__":
    main()
