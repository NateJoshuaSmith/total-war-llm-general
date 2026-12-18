import subprocess
import sys
import time
from pathlib import Path

STOP_FILE = "stop"


class BridgeProcess:
    """Runs the bridge controller as a child process for one test run."""

    def __init__(
        self,
        run_dir: Path,
        game_dir: Path,
        decider: str = "scripted",
        scenario: str | None = None,
    ) -> None:
        self._run_dir = Path(run_dir)
        self._game_dir = Path(game_dir)
        self._decider = decider
        self._scenario = scenario
        self._process: subprocess.Popen[bytes] | None = None

    def start(self) -> None:
        self._run_dir.mkdir(parents=True, exist_ok=True)
        output = (self._run_dir / "bridge_stdout.txt").open("wb")
        command = [
            sys.executable,
            "-m",
            "tw_general.controllers.bridge",
            "--run-dir",
            str(self._run_dir),
            "--game-dir",
            str(self._game_dir),
            "--decider",
            self._decider,
        ]
        if self._scenario:
            command += ["--scenario", self._scenario]
        self._process = subprocess.Popen(
            command,
            stdout=output,
            stderr=subprocess.STDOUT,
        )

    def is_running(self) -> bool:
        return self._process is not None and self._process.poll() is None

    def stop(self, wait_s: float = 5.0) -> None:
        if self._process is None:
            return
        (self._run_dir / STOP_FILE).write_text("stop\n", encoding="ascii")
        deadline = time.monotonic() + wait_s
        while self._process.poll() is None and time.monotonic() < deadline:
            time.sleep(0.2)
        if self._process.poll() is None:
            self._process.kill()
