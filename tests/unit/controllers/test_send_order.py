from pathlib import Path

import pytest

from tw_general.controllers.send_order import main


def _fields(path: Path) -> dict[str, str]:
    text = path.read_text(encoding="ascii")
    assert "\r" not in text
    assert text.endswith("end\n")
    return dict(line.split("=", 1) for line in text.splitlines() if line != "end")


def test_writes_the_orders_file(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    main(["--unit", "1", "--x", "536", "--z", "363", "--game-dir", str(tmp_path)])
    fields = _fields(tmp_path / "twllm_orders.txt")
    assert int(fields["seq"]) > 0
    assert fields["unit"] == "1"
    assert fields["x"] == "536.0"
    assert fields["z"] == "363.0"
    assert fields["run"] == "1"
    assert not (tmp_path / "twllm_orders.txt.tmp").exists()
    message = capsys.readouterr().out
    assert f"Sent order {fields['seq']}: unit 1 -> (536.0, 363.0), running." in message


def test_angle_and_width_are_written(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    main(
        [
            "--unit",
            "3",
            "--x",
            "0",
            "--z",
            "-200",
            "--angle",
            "0",
            "--width",
            "80",
            "--game-dir",
            str(tmp_path),
        ]
    )
    fields = _fields(tmp_path / "twllm_orders.txt")
    assert fields["unit"] == "3"
    assert fields["x"] == "0.0"
    assert fields["z"] == "-200.0"
    assert fields["run"] == "1"
    assert fields["angle"] == "0.0"
    assert fields["width"] == "80.0"
    assert "action" not in fields
    message = capsys.readouterr().out
    assert (
        f"Sent order {fields['seq']}: unit 3 -> (0.0, -200.0), running, "
        "facing 0.0 deg, line 80.0 m."
    ) in message


@pytest.mark.parametrize(
    "extra",
    [
        ["--angle", "0"],
        ["--width", "80"],
    ],
)
def test_angle_or_width_alone_is_an_error(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], extra: list[str]
) -> None:
    with pytest.raises(SystemExit) as caught:
        main(["--unit", "3", "--x", "0", "--z", "-200", *extra, "--game-dir", str(tmp_path)])
    assert caught.value.code == 2
    assert "--angle and --width" in capsys.readouterr().err
    assert not (tmp_path / "twllm_orders.txt").exists()


@pytest.mark.parametrize("width", ["0", "-5"])
def test_width_that_is_not_positive_is_an_error(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], width: str
) -> None:
    with pytest.raises(SystemExit) as caught:
        main(
            [
                "--unit",
                "3",
                "--x",
                "0",
                "--z",
                "-200",
                "--angle",
                "0",
                "--width",
                width,
                "--game-dir",
                str(tmp_path),
            ]
        )
    assert caught.value.code == 2
    assert "--width" in capsys.readouterr().err
    assert not (tmp_path / "twllm_orders.txt").exists()


def test_angle_with_halt_is_an_error(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as caught:
        main(
            [
                "--unit",
                "3",
                "--halt",
                "--angle",
                "0",
                "--width",
                "80",
                "--game-dir",
                str(tmp_path),
            ]
        )
    assert caught.value.code == 2
    assert "only for a move" in capsys.readouterr().err
    assert not (tmp_path / "twllm_orders.txt").exists()


def test_walk_flag_writes_run_zero(tmp_path: Path) -> None:
    main(["--unit", "1", "--x", "283.5", "--z", "212.7", "--walk", "--game-dir", str(tmp_path)])
    fields = _fields(tmp_path / "twllm_orders.txt")
    assert fields["run"] == "0"
    assert fields["x"] == "283.5"
    assert fields["z"] == "212.7"


def test_missing_game_dir_exits_2(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    missing = tmp_path / "no-such-game"
    with pytest.raises(SystemExit) as caught:
        main(["--unit", "1", "--x", "1", "--z", "1", "--game-dir", str(missing)])
    assert caught.value.code == 2
    assert "does not exist" in capsys.readouterr().err
    assert not (tmp_path / "twllm_orders.txt").exists()


def test_release_writes_a_release_order(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    main(["--unit", "1", "--release", "--game-dir", str(tmp_path)])
    fields = _fields(tmp_path / "twllm_orders.txt")
    assert int(fields["seq"]) > 0
    assert fields["unit"] == "1"
    assert fields["action"] == "release"
    assert "x" not in fields
    assert "z" not in fields
    assert "run" not in fields
    message = capsys.readouterr().out
    assert f"Sent order {fields['seq']}: released unit 1." in message


def test_halt_writes_a_halt_order(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    main(["--unit", "1", "--halt", "--game-dir", str(tmp_path)])
    fields = _fields(tmp_path / "twllm_orders.txt")
    assert int(fields["seq"]) > 0
    assert fields["unit"] == "1"
    assert fields["action"] == "halt"
    assert "x" not in fields
    assert "z" not in fields
    assert "run" not in fields
    message = capsys.readouterr().out
    assert f"Sent order {fields['seq']}: halted unit 1." in message


@pytest.mark.parametrize("extra", [["--x", "1"], ["--z", "1"], ["--x", "1", "--z", "2"]])
def test_halt_with_coordinates_is_an_error(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], extra: list[str]
) -> None:
    with pytest.raises(SystemExit) as caught:
        main(["--unit", "1", "--halt", *extra, "--game-dir", str(tmp_path)])
    assert caught.value.code == 2
    assert "--halt" in capsys.readouterr().err
    assert not (tmp_path / "twllm_orders.txt").exists()


def test_halt_and_release_together_are_an_error(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    with pytest.raises(SystemExit) as caught:
        main(["--unit", "1", "--halt", "--release", "--game-dir", str(tmp_path)])
    assert caught.value.code == 2
    assert "not allowed" in capsys.readouterr().err
    assert not (tmp_path / "twllm_orders.txt").exists()


def test_attack_writes_an_attack_order(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    main(["--unit", "2", "--attack", "4", "--game-dir", str(tmp_path)])
    fields = _fields(tmp_path / "twllm_orders.txt")
    assert int(fields["seq"]) > 0
    assert fields["unit"] == "2"
    assert fields["action"] == "attack"
    assert fields["target"] == "4"
    assert fields["run"] == "1"
    assert "x" not in fields
    assert "z" not in fields
    message = capsys.readouterr().out
    assert f"Sent order {fields['seq']}: unit 2 attacks enemy unit 4, running." in message


def test_attack_walk_writes_run_zero(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    main(["--unit", "1", "--attack", "3", "--walk", "--game-dir", str(tmp_path)])
    fields = _fields(tmp_path / "twllm_orders.txt")
    assert fields["target"] == "3"
    assert fields["run"] == "0"
    assert "walking" in capsys.readouterr().out


@pytest.mark.parametrize("extra", [["--x", "1"], ["--z", "1"], ["--x", "1", "--z", "2"]])
def test_attack_with_coordinates_is_an_error(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], extra: list[str]
) -> None:
    with pytest.raises(SystemExit) as caught:
        main(["--unit", "1", "--attack", "3", *extra, "--game-dir", str(tmp_path)])
    assert caught.value.code == 2
    assert "--attack" in capsys.readouterr().err
    assert not (tmp_path / "twllm_orders.txt").exists()


@pytest.mark.parametrize("other", [["--halt"], ["--release"]])
def test_attack_with_another_mode_is_an_error(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], other: list[str]
) -> None:
    with pytest.raises(SystemExit) as caught:
        main(["--unit", "1", "--attack", "3", *other, "--game-dir", str(tmp_path)])
    assert caught.value.code == 2
    assert "not allowed" in capsys.readouterr().err
    assert not (tmp_path / "twllm_orders.txt").exists()


def test_fire_at_will_off_writes_a_valid_orders_file(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    main(["--unit", "3", "--fire-at-will", "off", "--game-dir", str(tmp_path)])
    fields = _fields(tmp_path / "twllm_orders.txt")
    assert int(fields["seq"]) > 0
    assert fields["unit"] == "3"
    assert fields["action"] == "fire_at_will"
    assert fields["on"] == "0"
    assert "x" not in fields
    assert "z" not in fields
    assert "run" not in fields
    assert "target" not in fields
    message = capsys.readouterr().out
    assert f"Sent order {fields['seq']}: unit 3 fire_at_will off." in message


@pytest.mark.parametrize(
    ("flag", "value", "action", "on_text", "word"),
    [
        ("--skirmish", "on", "skirmish", "1", "on"),
        ("--melee", "off", "melee", "0", "off"),
        ("--fire-at-will", "on", "fire_at_will", "1", "on"),
    ],
)
def test_toggle_flags_write_the_order(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    flag: str,
    value: str,
    action: str,
    on_text: str,
    word: str,
) -> None:
    main(["--unit", "1", flag, value, "--game-dir", str(tmp_path)])
    fields = _fields(tmp_path / "twllm_orders.txt")
    assert fields["unit"] == "1"
    assert fields["action"] == action
    assert fields["on"] == on_text
    assert f"{action} {word}." in capsys.readouterr().out


@pytest.mark.parametrize(
    "extra",
    [
        ["--skirmish", "off"],
        ["--melee", "on"],
        ["--halt"],
        ["--release"],
        ["--attack", "2"],
    ],
)
def test_fire_at_will_with_another_mode_is_an_error(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], extra: list[str]
) -> None:
    with pytest.raises(SystemExit) as caught:
        main(["--unit", "1", "--fire-at-will", "on", *extra, "--game-dir", str(tmp_path)])
    assert caught.value.code == 2
    assert "not allowed" in capsys.readouterr().err
    assert not (tmp_path / "twllm_orders.txt").exists()


@pytest.mark.parametrize("extra", [["--x", "1"], ["--z", "1"], ["--x", "1", "--z", "2"]])
def test_toggle_with_coordinates_is_an_error(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], extra: list[str]
) -> None:
    with pytest.raises(SystemExit) as caught:
        main(["--unit", "1", "--skirmish", "off", *extra, "--game-dir", str(tmp_path)])
    assert caught.value.code == 2
    assert "--skirmish" in capsys.readouterr().err
    assert not (tmp_path / "twllm_orders.txt").exists()


def test_toggle_rejects_a_value_other_than_on_or_off(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    with pytest.raises(SystemExit) as caught:
        main(["--unit", "1", "--melee", "yes", "--game-dir", str(tmp_path)])
    assert caught.value.code == 2
    assert "invalid choice" in capsys.readouterr().err
    assert not (tmp_path / "twllm_orders.txt").exists()


def test_camera_writes_a_camera_order(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    main(["--unit", "3", "--camera", "--game-dir", str(tmp_path)])
    fields = _fields(tmp_path / "twllm_orders.txt")
    assert int(fields["seq"]) > 0
    assert fields["unit"] == "3"
    assert fields["action"] == "camera"
    assert "x" not in fields
    assert "z" not in fields
    assert "run" not in fields
    assert "on" not in fields
    assert "target" not in fields
    message = capsys.readouterr().out
    assert f"Sent order {fields['seq']}: camera on unit 3." in message


@pytest.mark.parametrize("extra", [["--x", "1"], ["--z", "1"], ["--x", "1", "--z", "2"]])
def test_camera_with_coordinates_is_an_error(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], extra: list[str]
) -> None:
    with pytest.raises(SystemExit) as caught:
        main(["--unit", "3", "--camera", *extra, "--game-dir", str(tmp_path)])
    assert caught.value.code == 2
    assert "--camera" in capsys.readouterr().err
    assert not (tmp_path / "twllm_orders.txt").exists()


@pytest.mark.parametrize("other", [["--halt"], ["--release"], ["--fire-at-will", "on"]])
def test_camera_with_another_mode_is_an_error(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], other: list[str]
) -> None:
    with pytest.raises(SystemExit) as caught:
        main(["--unit", "3", "--camera", *other, "--game-dir", str(tmp_path)])
    assert caught.value.code == 2
    assert "not allowed" in capsys.readouterr().err
    assert not (tmp_path / "twllm_orders.txt").exists()


def test_ability_writes_an_ability_order(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    main(["--unit", "3", "--ability", "square_formation", "--game-dir", str(tmp_path)])
    fields = _fields(tmp_path / "twllm_orders.txt")
    assert int(fields["seq"]) > 0
    assert fields["unit"] == "3"
    assert fields["action"] == "ability"
    assert fields["name"] == "square_formation"
    assert "x" not in fields
    assert "z" not in fields
    assert "run" not in fields
    assert "on" not in fields
    assert "target" not in fields
    message = capsys.readouterr().out
    assert f"Sent order {fields['seq']}: unit 3 ability=square_formation." in message


def test_ability_rejects_an_unknown_name(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    with pytest.raises(SystemExit) as caught:
        main(["--unit", "3", "--ability", "inspire_unit", "--game-dir", str(tmp_path)])
    assert caught.value.code == 2
    assert "invalid choice" in capsys.readouterr().err
    assert not (tmp_path / "twllm_orders.txt").exists()


@pytest.mark.parametrize("extra", [["--x", "1"], ["--z", "1"], ["--x", "1", "--z", "2"]])
def test_ability_with_coordinates_is_an_error(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], extra: list[str]
) -> None:
    with pytest.raises(SystemExit) as caught:
        main(["--unit", "3", "--ability", "rally", *extra, "--game-dir", str(tmp_path)])
    assert caught.value.code == 2
    assert "--ability" in capsys.readouterr().err
    assert not (tmp_path / "twllm_orders.txt").exists()


@pytest.mark.parametrize("other", [["--halt"], ["--release"], ["--camera"]])
def test_ability_with_another_mode_is_an_error(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], other: list[str]
) -> None:
    with pytest.raises(SystemExit) as caught:
        main(["--unit", "3", "--ability", "unlimber", *other, "--game-dir", str(tmp_path)])
    assert caught.value.code == 2
    assert "not allowed" in capsys.readouterr().err
    assert not (tmp_path / "twllm_orders.txt").exists()


def test_plan_only_file(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    main(["--plan", "Hold the ridge", "--game-dir", str(tmp_path)])
    fields = _fields(tmp_path / "twllm_orders.txt")
    assert fields == {"seq": fields["seq"], "plan": "Hold the ridge"}
    assert f"Sent plan {fields['seq']}: Hold the ridge." in capsys.readouterr().out


def test_plan_is_made_safe(tmp_path: Path) -> None:
    main(["--plan", "Hold\nthe " + "é" * 200, "--game-dir", str(tmp_path)])
    fields = _fields(tmp_path / "twllm_orders.txt")
    assert fields["plan"] == "Holdthe " + "?" * 112
    assert len(fields["plan"]) == 120


def test_empty_plan_is_an_error(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as caught:
        main(["--plan", "\n", "--game-dir", str(tmp_path)])
    assert caught.value.code == 2
    assert "--plan" in capsys.readouterr().err
    assert not (tmp_path / "twllm_orders.txt").exists()


def test_plan_can_ride_with_an_order(tmp_path: Path) -> None:
    main(["--unit", "1", "--halt", "--plan", "Hold = the ridge", "--game-dir", str(tmp_path)])
    fields = _fields(tmp_path / "twllm_orders.txt")
    assert fields["plan"] == "Hold = the ridge"
    assert fields["action"] == "halt"
    assert fields["unit"] == "1"


def test_speed_only_file(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    main(["--speed", "0.5", "--game-dir", str(tmp_path)])
    fields = _fields(tmp_path / "twllm_orders.txt")
    assert fields == {"seq": fields["seq"], "speed": "0.5"}
    assert int(fields["seq"]) > 0
    assert f"Sent speed {fields['seq']}: battle speed 0.5." in capsys.readouterr().out


def test_speed_can_ride_with_an_order(tmp_path: Path) -> None:
    main(["--unit", "1", "--halt", "--speed", "0.1", "--game-dir", str(tmp_path)])
    fields = _fields(tmp_path / "twllm_orders.txt")
    assert fields["speed"] == "0.1"
    assert fields["action"] == "halt"
    assert fields["unit"] == "1"


@pytest.mark.parametrize("speed", ["0", "0.05", "-0.1", "1.1", "nan", "inf", "nope"])
def test_bad_speed_is_an_error(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], speed: str
) -> None:
    with pytest.raises(SystemExit) as caught:
        main(["--speed", speed, "--game-dir", str(tmp_path)])
    assert caught.value.code == 2
    assert "speed" in capsys.readouterr().err
    assert not (tmp_path / "twllm_orders.txt").exists()


def test_missing_x_without_release_errors(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    with pytest.raises(SystemExit) as caught:
        main(["--unit", "1", "--z", "1", "--game-dir", str(tmp_path)])
    assert caught.value.code == 2
    assert "--x" in capsys.readouterr().err
    assert not (tmp_path / "twllm_orders.txt").exists()
