import subprocess
import sys
import time
from pathlib import Path

STOP_FILE = "overlay_stop"


class OverlayProcess:
    """Runs the overlay controller as a child process for one test run."""

    def __init__(self, run_dir: Path) -> None:
        self._run_dir = Path(run_dir)
        self._process: subprocess.Popen[bytes] | None = None

    def start(self) -> None:
        self._run_dir.mkdir(parents=True, exist_ok=True)
        stop = self._run_dir / STOP_FILE
        if stop.exists():
            stop.unlink()
        output = (self._run_dir / "overlay_stdout.txt").open("wb")
        try:
            self._process = subprocess.Popen(
                self._command(),
                stdout=output,
                stderr=subprocess.STDOUT,
            )
        finally:
            output.close()

    def _command(self) -> list[str]:
        return [
            sys.executable,
            "-m",
            "tw_general.controllers.overlay",
            "--run-dir",
            str(self._run_dir),
        ]

    def is_running(self) -> bool:
        return self._process is not None and self._process.poll() is None

    def failed(self) -> bool:
        """True if the overlay died or wrote that it could not open its window."""
        stdout = self._run_dir / "overlay_stdout.txt"
        if stdout.is_file():
            try:
                text = stdout.read_text(encoding="utf-8", errors="replace")
            except OSError:
                text = ""
            if "overlay: could not open window:" in text:
                return True
        if self._process is None:
            return False
        code = self._process.poll()
        return code is not None and code != 0

    def stop(self, wait_s: float = 5.0) -> None:
        if self._process is None:
            return
        (self._run_dir / STOP_FILE).write_text("stop\n", encoding="ascii")
        deadline = time.monotonic() + wait_s
        while self._process.poll() is None and time.monotonic() < deadline:
            time.sleep(0.2)
        if self._process.poll() is None:
            self._process.kill()
