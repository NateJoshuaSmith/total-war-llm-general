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
        commander_dir: Path | None = None,
        max_decision_age_s: float | None = None,
        silence_s: float | None = None,
        battle: str | None = None,
        max_minutes: float | None = None,
    ) -> None:
        self._run_dir = Path(run_dir)
        self._game_dir = Path(game_dir)
        self._decider = decider
        self._scenario = scenario
        self._commander_dir = None if commander_dir is None else Path(commander_dir)
        self._max_decision_age_s = max_decision_age_s
        self._silence_s = silence_s
        self._battle = battle
        self._max_minutes = max_minutes
        self._process: subprocess.Popen[bytes] | None = None

    def start(self) -> None:
        self._run_dir.mkdir(parents=True, exist_ok=True)
        output = (self._run_dir / "bridge_stdout.txt").open("wb")
        try:
            self._process = subprocess.Popen(
                self._command(),
                stdout=output,
                stderr=subprocess.STDOUT,
            )
        finally:
            output.close()

    def _command(self) -> list[str]:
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
        if self._decider == "commander" and self._commander_dir is not None:
            command += ["--commander-dir", str(self._commander_dir)]
        if self._decider == "commander" and self._max_decision_age_s is not None:
            command += ["--max-decision-age-s", str(self._max_decision_age_s)]
        if self._decider == "commander" and self._silence_s is not None:
            command += ["--silence-s", str(self._silence_s)]
        if self._battle:
            command += ["--battle", self._battle]
        if self._max_minutes is not None:
            command += ["--max-minutes", str(self._max_minutes)]
        return command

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
