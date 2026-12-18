import csv
import ctypes
import io
import os
import subprocess
import sys
import time

STEAM_APP_ID = 34030
EXE_NAME = "Napoleon.exe"
WINDOW_CLASS = "Napoleon"
# Where the deployment-phase "Start Battle" button sits, as a fraction of the
# game's client area (found from a 1920x1080 screenshot, 2026-12-17).
START_BUTTON = (0.5, 0.178)


class NapoleonClient:
    """Starts, finds, clicks and stops Napoleon. Windows only."""

    def launch(self) -> None:
        os.startfile(f"steam://rungameid/{STEAM_APP_ID}")  # type: ignore[attr-defined]

    def pids(self) -> list[int]:
        result = subprocess.run(
            ["tasklist", "/FI", f"IMAGENAME eq {EXE_NAME}", "/FO", "CSV", "/NH"],
            capture_output=True,
            text=True,
            check=False,
        )
        pids = []
        for row in csv.reader(io.StringIO(result.stdout)):
            if len(row) >= 2 and row[0].lower() == EXE_NAME.lower():
                pids.append(int(row[1]))
        return pids

    def is_running(self, pid: int) -> bool:
        return pid in self.pids()

    def kill(self, pid: int, wait_s: float = 30.0) -> None:
        """Stop the game and wait until it has really gone, so the next run starts clean."""
        subprocess.run(["taskkill", "/PID", str(pid), "/F"], capture_output=True, check=False)
        deadline = time.monotonic() + wait_s
        while self.pids() and time.monotonic() < deadline:
            time.sleep(1.0)
        time.sleep(3.0)  # give Steam a moment to notice the game has closed

    def click_start_battle(self) -> bool:
        """Bring the game to the front and click Start Battle. Returns False if no window."""
        if sys.platform != "win32":
            return False
        user32 = ctypes.windll.user32  # type: ignore[attr-defined]
        hwnd = user32.FindWindowW(WINDOW_CLASS, None)
        if not hwnd:
            return False

        class _Rect(ctypes.Structure):
            _fields_ = [(n, ctypes.c_long) for n in ("left", "top", "right", "bottom")]

        class _Point(ctypes.Structure):
            _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]

        rect, origin = _Rect(), _Point(0, 0)
        user32.GetClientRect(hwnd, ctypes.byref(rect))
        user32.ClientToScreen(hwnd, ctypes.byref(origin))
        # Tapping Alt lets a background process move the focus (Windows' foreground lock).
        user32.keybd_event(0x12, 0, 0, 0)
        user32.keybd_event(0x12, 0, 2, 0)
        user32.ShowWindow(hwnd, 9)
        user32.SetForegroundWindow(hwnd)
        time.sleep(1.0)
        x = origin.x + int(rect.right * START_BUTTON[0])
        y = origin.y + int(rect.bottom * START_BUTTON[1])
        user32.SetCursorPos(x, y)
        time.sleep(0.3)
        user32.mouse_event(2, 0, 0, 0, 0)  # left down
        time.sleep(0.08)
        user32.mouse_event(4, 0, 0, 0, 0)  # left up
        return True
