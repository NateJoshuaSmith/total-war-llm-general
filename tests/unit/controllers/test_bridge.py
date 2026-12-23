import json
from pathlib import Path

import pytest

from tw_general.clients.bridge_process import BridgeProcess
from tw_general.controllers import bridge, test_run
from tw_general.models.run_result import RunResult


def test_default_commander_folder_is_under_runs() -> None:
    path = bridge.default_commander_dir()
    assert path.parts[-2:] == ("runs", "commander")


def test_display_off_is_accepted(tmp_path: Path) -> None:
    game = tmp_path / "game"
    game.mkdir()
    run = tmp_path / "run"
    run.mkdir()
    (run / "stop").write_text("stop\n", encoding="ascii")
    bridge.main(["--run-dir", str(run), "--game-dir", str(game), "--display", "off"])
    text = (run / "bridge_log.txt").read_text(encoding="utf-8")
    assert "display=off" in text


def test_scripted_bridge_still_starts(tmp_path: Path) -> None:
    game = tmp_path / "game"
    game.mkdir()
    (game / "twllm_square_units.txt").write_text("square=9\n", encoding="ascii")
    run = tmp_path / "run"
    run.mkdir()
    (run / "stop").write_text("stop\n", encoding="ascii")
    bridge.main(["--run-dir", str(run), "--game-dir", str(game)])
    text = (run / "bridge_log.txt").read_text(encoding="utf-8")
    assert "decider=scripted" in text
    assert "display=plan" in text
    assert (game / "twllm_square_units.txt").read_text(encoding="ascii") == "square=3,5,6\n"


def test_commander_bridge_empties_its_folder_on_start(tmp_path: Path) -> None:
    game = tmp_path / "game"
    game.mkdir()
    run = tmp_path / "run"
    run.mkdir()
    (run / "stop").write_text("stop\n", encoding="ascii")
    commander = tmp_path / "commander"
    commander.mkdir()
    (commander / "decision.json").write_text("old", encoding="utf-8")
    nested = commander / "leftover"
    nested.mkdir()
    (nested / "x.txt").write_text("x", encoding="utf-8")
    bridge.main(
        [
            "--run-dir",
            str(run),
            "--game-dir",
            str(game),
            "--decider",
            "commander",
            "--commander-dir",
            str(commander),
        ]
    )
    assert list(commander.iterdir()) == []
    text = (run / "bridge_log.txt").read_text(encoding="utf-8")
    assert "decider=commander" in text
    assert f"commander folder: {commander}" in text


def test_commander_refuses_a_scenario_flag(tmp_path: Path) -> None:
    game = tmp_path / "game"
    game.mkdir()
    with pytest.raises(SystemExit) as caught:
        bridge.main(
            [
                "--run-dir",
                str(tmp_path / "run"),
                "--game-dir",
                str(game),
                "--decider",
                "commander",
                "--scenario",
                "move_then_halt",
            ]
        )
    assert caught.value.code == 2


def test_test_run_refuses_scenario_and_commander_together() -> None:
    with pytest.raises(SystemExit) as caught:
        test_run.main(["--scenario", "anything", "--decider", "commander"])
    assert caught.value.code == 2


def test_test_run_commander_settings_reach_the_bridge(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    commands: list[list[str]] = []

    def fake_popen(command: list[str], **kwargs: object) -> object:
        commands.append(command)

        class _Proc:
            def poll(self) -> int:
                return 0

            def kill(self) -> None:
                return None

        return _Proc()

    monkeypatch.setattr("tw_general.clients.bridge_process.subprocess.Popen", fake_popen)
    args = test_run._parser().parse_args(
        [
            "--decider",
            "commander",
            "--commander-dir",
            str(tmp_path / "cmd"),
            "--silence-s",
            "30",
            "--max-decision-age-s",
            "10",
        ]
    )
    process = test_run._bridge(args, tmp_path / "run", tmp_path / "game")
    process.start()
    command = commands[0]
    assert command[command.index("--decider") + 1] == "commander"
    assert command[command.index("--commander-dir") + 1] == str(tmp_path / "cmd")
    assert command[command.index("--silence-s") + 1] == "30.0"
    assert command[command.index("--max-decision-age-s") + 1] == "10.0"
    assert command[command.index("--battle") + 1] == "test1"
    assert "--scenario" not in command
    process.stop()


def test_scripted_bridge_process_does_not_pass_commander_flags(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    commands: list[list[str]] = []

    def fake_popen(command: list[str], **kwargs: object) -> object:
        commands.append(command)

        class _Proc:
            def poll(self) -> int:
                return 0

            def kill(self) -> None:
                return None

        return _Proc()

    monkeypatch.setattr("tw_general.clients.bridge_process.subprocess.Popen", fake_popen)
    process = BridgeProcess(tmp_path / "run", tmp_path / "game")
    process.start()
    command = commands[0]
    assert command[command.index("--decider") + 1] == "scripted"
    assert "--commander-dir" not in command
    assert "--silence-s" not in command
    process.stop()


def test_vanilla_bridge_starts_without_orders(tmp_path: Path) -> None:
    game = tmp_path / "game"
    game.mkdir()
    run = tmp_path / "run"
    run.mkdir()
    (run / "stop").write_text("stop\n", encoding="ascii")
    bridge.main(["--run-dir", str(run), "--game-dir", str(game), "--decider", "vanilla"])
    text = (run / "bridge_log.txt").read_text(encoding="utf-8")
    assert "decider=vanilla" in text


def test_vanilla_without_a_full_battle_is_refused() -> None:
    with pytest.raises(SystemExit) as caught:
        test_run.main(["--decider", "vanilla"])
    assert caught.value.code == 2


def test_parser_default_decider_is_scripted() -> None:
    args = bridge._parser().parse_args(["--run-dir", "runs/example"])
    assert args.decider == "scripted"
    assert args.battle == "test1"
    assert args.max_decision_age_s == 45
    assert args.silence_s == 60
    assert not hasattr(args, "our_alliance")


def test_bridge_takes_our_side_from_the_battle_file(tmp_path: Path) -> None:
    game = tmp_path / "game"
    game.mkdir()
    run = tmp_path / "run"
    run.mkdir()
    (run / "stop").write_text("stop\n", encoding="ascii")
    bridge.main(["--run-dir", str(run), "--game-dir", str(game), "--battle", "test2"])
    text = (run / "bridge_log.txt").read_text(encoding="utf-8")
    assert "our side: xml 0 (lua alliance 1)" in text


def test_a_missing_battle_still_commands_lua_alliance_2(tmp_path: Path) -> None:
    game = tmp_path / "game"
    game.mkdir()
    (game / "twllm_square_units.txt").write_text("square=9\n", encoding="ascii")
    run = tmp_path / "run"
    run.mkdir()
    (run / "stop").write_text("stop\n", encoding="ascii")
    bridge.main(["--run-dir", str(run), "--game-dir", str(game), "--battle", "missing_battle"])
    text = (run / "bridge_log.txt").read_text(encoding="utf-8")
    assert "commanding lua alliance 2" in text
    assert not (game / "twllm_square_units.txt").exists()
    assert "square units: not written, unit mapping is empty" in text


def test_commander_request_uses_the_battle_file_side(tmp_path: Path) -> None:
    game = tmp_path / "game"
    game.mkdir()
    (game / "twllm_state.txt").write_text(
        "tick=1\n"
        "u=1,1,1,0,0,100,100,0,inf,0,0,10\n"
        "u=1,1,2,1,0,100,100,0,inf,0,0,10\n"
        "u=2,1,1,2,0,80,80,0,cav,0,0,0\n"
        "end\n",
        encoding="ascii",
    )
    run = tmp_path / "run"
    commander = tmp_path / "commander"
    bridge.main(
        [
            "--run-dir",
            str(run),
            "--game-dir",
            str(game),
            "--decider",
            "commander",
            "--commander-dir",
            str(commander),
            "--battle",
            "test2",
            "--max-seconds",
            "2",
            "--interval",
            "0.1",
        ]
    )
    request = json.loads((commander / "request.json").read_text(encoding="utf-8"))
    assert request["our_units"] == [1, 2]
    assert request["enemy_units"] == [1]
    assert "ours a1 " in request["report"]


def test_test_run_uses_the_battle_file_side(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: dict[str, int] = {}

    class _Run:
        pid = None
        lua_lines = ["ok"]

        def __init__(self, *args: object, **kwargs: object) -> None:
            alliance = kwargs["our_alliance"]
            assert isinstance(alliance, int)
            seen["our_alliance"] = alliance

        def run(self) -> RunResult:
            return RunResult(passed=True, step="unit_moved")

    monkeypatch.setattr(test_run, "RunService", _Run)
    game = tmp_path / "game"
    game.mkdir()
    with pytest.raises(SystemExit) as caught:
        test_run.main(
            [
                "--battle",
                "test2",
                "--game-dir",
                str(game),
                "--scripts-dir",
                str(tmp_path / "scripts"),
                "--runs-dir",
                str(tmp_path / "runs"),
            ]
        )
    assert caught.value.code == 0
    assert seen["our_alliance"] == 1
    script = game / "data" / "twllm_battles" / "test2" / "test2.battle_script"
    assert script.read_text(encoding="utf-8").startswith("TWLLM_OUR_ALLIANCE = 1\n")
