"""A click-through, never-activated overlay drawn over Napoleon's window."""

from __future__ import annotations

import ctypes
import os
import sys
import time
from collections.abc import Callable
from pathlib import Path

WINDOW_CLASS = "Napoleon"
OVERLAY_WIDTH = 340
MARGIN = 16
MENU_OFFSET_1080 = 100
MAX_HEIGHT_FRACTION = 0.4
PANEL_PADX = 8
PANEL_PADY = 6
WRAPLENGTH = OVERLAY_WIDTH - 2 * PANEL_PADX
PANEL = "#1c1c1c"
TEXT = "#f2f2f2"
WAITING = "Waiting for the general…"
TRANSPARENT = "magenta"
WINDOW_ALPHA = 0.85

GWL_EXSTYLE = -20
WS_EX_TRANSPARENT = 0x00000020
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_LAYERED = 0x00080000
WS_EX_NOACTIVATE = 0x08000000
HWND_TOPMOST = -1
SWP_NOSIZE = 0x0001
SWP_NOMOVE = 0x0002
SWP_NOACTIVATE = 0x0010
SWP_SHOWWINDOW = 0x0040

# waiting, plan, orders, rejected, seconds
OverlayContent = tuple[bool, str, tuple[str, ...], tuple[str, ...], float | None]


class OverlayStartError(Exception):
    """The overlay window could not be created."""


def ensure_tcl_library(base_prefix: str | Path | None = None) -> None:
    """Point Tcl/Tk at the base Python install when a venv cannot find them."""
    root = Path(sys.base_prefix if base_prefix is None else base_prefix)
    tcl = root / "tcl" / "tcl8.6"
    tk_dir = root / "tcl" / "tk8.6"
    if not os.environ.get("TCL_LIBRARY") and tcl.is_dir():
        os.environ["TCL_LIBRARY"] = str(tcl)
    if not os.environ.get("TK_LIBRARY") and tk_dir.is_dir():
        os.environ["TK_LIBRARY"] = str(tk_dir)


class OverlayWindow:
    """Borderless, always on top, click-through. Never takes focus."""

    def __init__(self) -> None:
        ensure_tcl_library()
        import tkinter as tk

        self._tk = tk
        self._root = tk.Tk()
        self._root.withdraw()
        self._root.overrideredirect(True)
        self._root.attributes("-topmost", True)
        self._root.configure(bg=TRANSPARENT)
        try:
            self._root.attributes("-transparentcolor", TRANSPARENT)
        except tk.TclError:
            pass
        try:
            self._root.attributes("-alpha", WINDOW_ALPHA)
        except tk.TclError:
            pass
        self._panel = tk.Frame(self._root, bg=PANEL, padx=PANEL_PADX, pady=PANEL_PADY)
        self._panel.pack(fill="x")
        self._plan = tk.Label(
            self._panel,
            text=WAITING,
            bg=PANEL,
            fg=TEXT,
            font=("Segoe UI", 11, "bold"),
            wraplength=WRAPLENGTH,
            justify="left",
            anchor="w",
        )
        self._plan.pack(fill="x")
        self._body = tk.Label(
            self._panel,
            text="",
            bg=PANEL,
            fg=TEXT,
            font=("Segoe UI", 9),
            wraplength=WRAPLENGTH,
            justify="left",
            anchor="w",
        )
        self._body.pack(fill="x", pady=(8, 0))
        self._root.update_idletasks()
        self._apply_click_through()
        self._place()
        self._root.deiconify()
        self._apply_click_through()
        self._keep_topmost()

    def show(self, content: OverlayContent) -> None:
        waiting, plan, orders, rejected, seconds = content
        if waiting:
            self._plan.configure(text=WAITING)
            self._body.configure(text="")
        else:
            self._plan.configure(text=plan or WAITING)
            body = list(orders) + list(rejected)
            if seconds is not None:
                body.append(f"Decision took {_seconds(seconds)} s")
            self._body.configure(text="\n".join(body))
        self._place()
        self._keep_topmost()
        self.pump()

    def pump(self) -> None:
        self._root.update_idletasks()
        self._root.update()

    def close(self) -> None:
        try:
            self._root.destroy()
        except self._tk.TclError:
            pass

    def _hwnd(self) -> int:
        self._root.update_idletasks()
        hwnd = int(self._root.winfo_id())
        if sys.platform != "win32":
            return hwnd
        parent = ctypes.windll.user32.GetParent(hwnd)  # type: ignore[attr-defined]
        return int(parent) if parent else hwnd

    def _apply_click_through(self) -> None:
        if sys.platform != "win32":
            return
        user32 = ctypes.windll.user32  # type: ignore[attr-defined]
        hwnd = self._hwnd()
        style = user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
        user32.SetWindowLongW(
            hwnd,
            GWL_EXSTYLE,
            style | WS_EX_LAYERED | WS_EX_TRANSPARENT | WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW,
        )

    def _keep_topmost(self) -> None:
        if sys.platform != "win32":
            return
        user32 = ctypes.windll.user32  # type: ignore[attr-defined]
        user32.SetWindowPos(
            self._hwnd(),
            HWND_TOPMOST,
            0,
            0,
            0,
            0,
            SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE | SWP_SHOWWINDOW,
        )

    def _place(self) -> None:
        x, y, width, max_height = overlay_box()
        self._root.update_idletasks()
        height = min(max(self._root.winfo_reqheight(), 1), max_height)
        self._root.geometry(f"{width}x{height}+{x}+{y}")


def overlay_box(
    client: tuple[int, int, int, int] | None = None,
) -> tuple[int, int, int, int]:
    """Left of the game client, below the Menu bar, or of the screen if the game is missing.

    The fourth value is the height cap (40 percent of the client height). Tk sizes
    the window to its content up to that cap.
    """
    if client is None:
        client = game_client_rect()
    if client is None:
        screen_w, screen_h = _screen_size()
        left, top, width, height = 0, 0, screen_w, screen_h
    else:
        left, top, width, height = client
    box_w = min(OVERLAY_WIDTH, max(200, width - 2 * MARGIN))
    max_h = max(1, int(height * MAX_HEIGHT_FRACTION))
    x = left + MARGIN
    y = top + int(round(MENU_OFFSET_1080 * height / 1080))
    return x, y, box_w, max_h


def game_client_rect() -> tuple[int, int, int, int] | None:
    """Game client origin and size in screen pixels. None if the window is missing."""
    if sys.platform != "win32":
        return None
    user32 = ctypes.windll.user32  # type: ignore[attr-defined]
    hwnd = user32.FindWindowW(WINDOW_CLASS, None)
    if not hwnd:
        return None

    class _Rect(ctypes.Structure):
        _fields_ = [(n, ctypes.c_long) for n in ("left", "top", "right", "bottom")]

    class _Point(ctypes.Structure):
        _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]

    rect, origin = _Rect(), _Point(0, 0)
    user32.GetClientRect(hwnd, ctypes.byref(rect))
    user32.ClientToScreen(hwnd, ctypes.byref(origin))
    return origin.x, origin.y, int(rect.right), int(rect.bottom)


def foreground_window_class() -> str:
    """Class name of the foreground window, or empty if none."""
    if sys.platform != "win32":
        return ""
    user32 = ctypes.windll.user32  # type: ignore[attr-defined]
    hwnd = user32.GetForegroundWindow()
    if not hwnd:
        return ""
    buf = ctypes.create_unicode_buffer(256)
    user32.GetClassNameW(hwnd, buf, 256)
    return buf.value


def _screen_size() -> tuple[int, int]:
    if sys.platform != "win32":
        return 1920, 1080
    user32 = ctypes.windll.user32  # type: ignore[attr-defined]
    return int(user32.GetSystemMetrics(0)), int(user32.GetSystemMetrics(1))


def _seconds(value: float) -> str:
    if value == int(value):
        return str(int(value))
    return f"{value:.3f}".rstrip("0").rstrip(".")


def run_overlay_loop(
    read_content: Callable[[], OverlayContent],
    on_tick: Callable[[], None] | None = None,
    should_stop: Callable[[], bool] | None = None,
    interval_s: float = 1.0,
) -> None:
    """Show the overlay until should_stop is true. Re-reads the view every interval."""
    try:
        window = OverlayWindow()
    except Exception as error:
        raise OverlayStartError(str(error)) from error
    try:
        while True:
            if should_stop is not None and should_stop():
                break
            window.show(read_content())
            if on_tick is not None:
                on_tick()
            deadline = time.monotonic() + interval_s
            while time.monotonic() < deadline:
                if should_stop is not None and should_stop():
                    return
                window.pump()
                time.sleep(0.05)
    except KeyboardInterrupt:
        return
    finally:
        window.close()
