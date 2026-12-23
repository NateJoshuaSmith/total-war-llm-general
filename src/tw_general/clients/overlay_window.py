"""A click-through, never-activated overlay drawn over Napoleon's window."""

from __future__ import annotations

import ctypes
import os
import sys
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path

WINDOW_CLASS = "Napoleon"
OVERLAY_WIDTH = 340
MARGIN = 16
MENU_OFFSET_1080 = 100
MAX_HEIGHT_FRACTION = 0.4
PANEL_PADX = 12
PANEL_PADY = 10
INK = "#3b2a1a"
REFUSED = "#8b1e1e"
BRASS_OUTER = "#8a6a2f"
BRASS_INNER = "#c9a24a"
PARCHMENT_TOP = "#efe3c2"
PARCHMENT_BOTTOM = "#dcc89a"
PARCHMENT_EDGE = "#c4ae78"
TRANSPARENT = "magenta"
WINDOW_ALPHA = 0.97
FONT_CHOICES = ("Palatino Linotype", "Georgia")
TK_DEFAULT_FONT = "TkDefaultFont"
CORNER = 7
RULE = "#8a6a2f"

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


@dataclass(frozen=True)
class OverlayContent:
    surveying: bool
    header: str
    subtitle: str
    plan: str
    signature: str
    orders_heading: str
    orders: tuple[str, ...]
    staff_heading: str
    staff: tuple[str, ...]
    rejected: tuple[str, ...]
    status: str
    studying: str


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


def pick_font_family(available: Sequence[str]) -> str:
    """Palatino Linotype, then Georgia, then the Tk default."""
    names = set(available)
    for family in FONT_CHOICES:
        if family in names:
            return family
    return TK_DEFAULT_FONT


class OverlayWindow:
    """Borderless, always on top, click-through. Never takes focus."""

    def __init__(self) -> None:
        ensure_tcl_library()
        import tkinter as tk
        import tkinter.font as tkfont

        self._tk = tk
        self._tkfont = tkfont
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
        picked = pick_font_family(tkfont.families())
        if picked == TK_DEFAULT_FONT:
            self._family = str(tkfont.nametofont(TK_DEFAULT_FONT).cget("family"))
        else:
            self._family = picked
        self._canvas = tk.Canvas(
            self._root,
            width=OVERLAY_WIDTH,
            height=80,
            highlightthickness=0,
            bd=0,
            bg=PARCHMENT_TOP,
        )
        self._canvas.pack()
        self._root.update_idletasks()
        self._apply_click_through()
        self._place(80)
        self._root.deiconify()
        self._apply_click_through()
        self._keep_topmost()

    def show(self, content: OverlayContent) -> None:
        height = self._draw(content)
        self._place(height)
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

    def _place(self, content_height: int) -> None:
        x, y, width, max_height = overlay_box()
        height = min(max(content_height, 1), max_height)
        self._canvas.configure(width=width, height=height)
        self._root.geometry(f"{width}x{height}+{x}+{y}")

    def _font(self, size: int, *styles: str) -> tuple[str, int] | tuple[str, int, str]:
        if styles:
            return (self._family, size, " ".join(styles))
        return (self._family, size)

    def _draw(self, content: OverlayContent) -> int:
        _x, _y, width, max_height = overlay_box()
        staff = content.staff
        height, needed = self._draw_panel(content, staff, width, max_height)
        while staff and needed > max_height:
            staff = staff[1:]
            height, needed = self._draw_panel(content, staff, width, max_height)
        return height

    def _draw_panel(
        self,
        content: OverlayContent,
        staff: tuple[str, ...],
        width: int,
        max_height: int,
    ) -> tuple[int, int]:
        wrap = max(40, width - 2 * PANEL_PADX - 8)
        self._canvas.delete("all")
        self._canvas.configure(width=width, height=max_height)
        y = PANEL_PADY + 4
        y = self._draw_text(PANEL_PADX, y, content.header, self._font(12, "bold"), wrap, INK)
        y = self._draw_text(PANEL_PADX, y + 1, content.subtitle, self._font(9, "italic"), wrap, INK)
        y += 6
        self._canvas.create_line(PANEL_PADX, y, width - PANEL_PADX, y, fill=RULE)
        y += 8
        if content.surveying:
            y = self._draw_text(PANEL_PADX, y, content.status, self._font(9, "italic"), wrap, INK)
        else:
            if content.plan:
                y = self._draw_text(
                    PANEL_PADX, y, content.plan, self._font(10, "italic"), wrap, INK
                )
            if content.signature:
                y = self._draw_text(
                    width - PANEL_PADX,
                    y + 2,
                    content.signature,
                    self._font(9, "italic"),
                    wrap,
                    INK,
                    anchor="ne",
                )
            if content.orders_heading:
                y = self._draw_text(
                    PANEL_PADX,
                    y + 8,
                    content.orders_heading,
                    self._font(10, "bold"),
                    wrap,
                    INK,
                )
            for order in content.orders:
                y = self._draw_text(PANEL_PADX, y + 2, f"– {order}", self._font(9), wrap, INK)
            for line in content.rejected:
                y = self._draw_text(PANEL_PADX, y + 3, line, self._font(9), wrap, REFUSED)
            if staff:
                heading = content.staff_heading or "Staff actions"
                y = self._draw_text(
                    PANEL_PADX,
                    y + 8,
                    heading,
                    self._font(10, "bold"),
                    wrap,
                    INK,
                )
                for line in staff:
                    y = self._draw_text(PANEL_PADX, y + 2, f"– {line}", self._font(9), wrap, INK)
            if content.status:
                y = self._draw_text(
                    PANEL_PADX, y + 8, content.status, self._font(8, "italic"), wrap, INK
                )
            if content.studying:
                y = self._draw_text(
                    PANEL_PADX, y + 2, content.studying, self._font(8, "italic"), wrap, INK
                )
        needed = max(y + PANEL_PADY + 4, 1)
        height = min(needed, max_height)
        self._paint_panel(width, height)
        return height, needed

    def _draw_text(
        self,
        x: int,
        y: int,
        text: str,
        font: tuple[str, int] | tuple[str, int, str],
        wrap: int,
        fill: str,
        anchor: str = "nw",
    ) -> int:
        if not text:
            return y
        item = self._canvas.create_text(
            x,
            y,
            text=text,
            font=font,
            width=wrap,
            fill=fill,
            anchor=anchor,
            tags="ink",
        )
        box = self._canvas.bbox(item)
        if box is None:
            return y
        return int(box[3])

    def _paint_panel(self, width: int, height: int) -> None:
        self._canvas.delete("panel")
        last = max(height - 1, 1)
        for row in range(height):
            color = _mix(PARCHMENT_TOP, PARCHMENT_BOTTOM, row / last)
            self._canvas.create_line(0, row, width, row, fill=color, tags="panel")
        self._canvas.create_rectangle(
            1, 1, width - 2, height - 2, outline=PARCHMENT_EDGE, tags="panel"
        )
        self._canvas.create_rectangle(
            3, 3, width - 4, height - 4, outline=BRASS_OUTER, width=2, tags="panel"
        )
        self._canvas.create_rectangle(
            7, 7, width - 8, height - 8, outline=BRASS_INNER, tags="panel"
        )
        for left, top in (
            (3, 3),
            (width - 3 - CORNER, 3),
            (3, height - 3 - CORNER),
            (width - 3 - CORNER, height - 3 - CORNER),
        ):
            self._canvas.create_rectangle(
                left,
                top,
                left + CORNER,
                top + CORNER,
                outline=BRASS_OUTER,
                fill=BRASS_INNER,
                tags="panel",
            )
        self._canvas.tag_raise("ink")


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


def _mix(start: str, end: str, t: float) -> str:
    def rgb(color: str) -> tuple[int, int, int]:
        value = color.lstrip("#")
        return int(value[0:2], 16), int(value[2:4], 16), int(value[4:6], 16)

    clamped = 0.0 if t < 0 else 1.0 if t > 1 else t
    sr, sg, sb = rgb(start)
    er, eg, eb = rgb(end)
    red = int(sr + (er - sr) * clamped)
    green = int(sg + (eg - sg) * clamped)
    blue = int(sb + (eb - sb) * clamped)
    return f"#{red:02x}{green:02x}{blue:02x}"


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
