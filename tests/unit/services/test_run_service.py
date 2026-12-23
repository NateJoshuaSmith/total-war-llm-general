from tw_general.models.decision import BridgeMetrics
from tw_general.services.run_service import RunService, Timeouts, percentile

STATE_START = "tick=1\nlast_seq=\nu=2,1,1,0.0,-366.0,24\nend\n"
STATE_MOVED = "tick=3\nlast_seq=55\nu=2,1,1,0.0,-330.0,24\nend\n"


class _Clock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.now += seconds


class _Game:
    def __init__(self, crash_at: float | None = None, clock: _Clock | None = None) -> None:
        self.launched = False
        self.clicks = 0
        self._crash_at = crash_at
        self._clock = clock

    def launch(self) -> None:
        self.launched = True

    def pids(self) -> list[int]:
        if not self.launched:
            return []
        if self._crash_at is not None and self._clock and self._clock.now >= self._crash_at:
            return []
        return [42]

    def kill(self, pid: int) -> None:
        pass

    def click_start_battle(self) -> bool:
        self.clicks += 1
        return True


class _Bridge:
    def start(self) -> None:
        pass

    def is_running(self) -> bool:
        return True

    def stop(self) -> None:
        pass


class _ScriptedWorld:
    """Lua log lines and files that appear at set times, like a real battle."""

    def __init__(self, clock: _Clock, game: _Game) -> None:
        self._clock = clock
        self._game = game
        self._sent: set[int] = set()
        self.timeline = [
            (5, "lodi battle script loaded"),
            (6, "phase: Deployment"),
            (None, "phase: Deployed"),  # appears after the click
            (None, "tick 1 state written (13 units)"),
            (None, "order seq=55 read: move unit 1"),
            (None, "order seq=55 unit 1 at (0.0, -366.0) -> (0.0, -183.0) run=true"),
            (None, "order seq=55 applied"),
        ]
        self.metrics: BridgeMetrics | None = None
        self.state: str | None = None

    def skip_existing(self) -> None:
        pass

    def read_new(self) -> list[str]:
        out = []
        for i, (at, line) in enumerate(self.timeline):
            if i in self._sent:
                continue
            ready = at is not None and self._clock.now >= at
            if at is None and self._game.clicks and i - 1 in self._sent:
                ready = True
            if ready:
                self._sent.add(i)
                out.append(line)
                if "state written" in line:
                    self.state = STATE_START
                    self.metrics = BridgeMetrics(
                        decisions=1, decision_ms=[3.0], orders_sent=1, first_order_seq="55"
                    )
                if "applied" in line:
                    self.state = STATE_MOVED
                break  # one line per poll
        return out


def _service(game: _Game, world: _ScriptedWorld, clock: _Clock, **timeouts) -> RunService:
    return RunService(
        game,
        _Bridge(),
        world,
        lambda: world.state,
        lambda: world.metrics,
        Timeouts(**timeouts),
        clock=clock,
        sleep=clock.sleep,
        say=lambda _: None,
    )


def test_happy_path_passes_with_metrics() -> None:
    clock = _Clock()
    game = _Game()
    world = _ScriptedWorld(clock, game)
    result = _service(game, world, clock).run()
    assert result.error is None
    assert result.passed
    assert result.step == "unit_moved"
    assert result.unit_moved_m == 36.0
    assert result.decision_ms_p50 == 3.0
    assert game.clicks == 1


def test_crash_is_reported_with_the_step_reached() -> None:
    clock = _Clock()
    game = _Game(crash_at=8, clock=clock)
    world = _ScriptedWorld(clock, game)
    world.timeline = world.timeline[:2]
    result = _service(game, world, clock, click_every_s=100).run()
    assert not result.passed
    assert result.step == "deployment"
    assert "exited" in (result.error or "")
    assert result.crash_last_lua == "phase: Deployment"
    assert result.crash_seconds_after_deployed is None
    assert result.crash_last_click_s is not None


class _HoldAfterStart(_ScriptedWorld):
    """After the battle starts, keep writing ticks so a full battle stays open."""

    def read_new(self) -> list[str]:
        out = super().read_new()
        if out:
            return out
        if self.state is not None:
            n = 2 + int(self._clock.now)
            return [f"tick {n} state written (13 units)"]
        return []


def test_crash_records_last_lua_line_seconds_after_deployed_and_last_click() -> None:
    clock = _Clock()
    game = _Game(crash_at=20, clock=clock)
    world = _HoldAfterStart(clock, game)
    service = RunService(
        game,
        _Bridge(),
        world,
        lambda: world.state,
        lambda: world.metrics,
        Timeouts(total_s=60, max_battle_s=120, silence_s=60),
        clock=clock,
        sleep=clock.sleep,
        say=lambda _: None,
        full_battle=True,
    )
    result = service.run()
    assert not result.passed
    assert "exited" in (result.error or "")
    assert result.crash_last_lua is not None
    assert "state written" in result.crash_last_lua
    assert result.crash_seconds_after_deployed is not None
    assert result.crash_seconds_after_deployed >= 5
    assert result.crash_last_click_s is not None
    assert result.crash_last_click_s < result.crash_seconds_after_deployed + 10
    assert game.clicks == 1


def test_silence_counts_as_a_freeze() -> None:
    clock = _Clock()
    game = _Game()
    world = _ScriptedWorld(clock, game)
    world.timeline = world.timeline[:1]
    result = _service(game, world, clock, silence_s=60).run()
    assert not result.passed
    assert result.step == "script_loaded"
    assert "no new Lua log line" in (result.error or "")


def test_lua_error_line_fails_the_run() -> None:
    clock = _Clock()
    game = _Game()
    world = _ScriptedWorld(clock, game)
    world.timeline = [(5, "lodi battle script loaded"), (6, "tick ERR: something broke")]
    result = _service(game, world, clock).run()
    assert not result.passed
    assert "tick ERR" in (result.error or "")
    assert result.tick_errors == 1
    assert result.tick_error_first == "tick ERR: something broke"


def test_game_already_running_is_refused() -> None:
    clock = _Clock()
    game = _Game()
    game.launched = True
    result = _service(game, _ScriptedWorld(clock, game), clock).run()
    assert "already running" in (result.error or "")


def test_percentile() -> None:
    values = [float(v) for v in range(1, 101)]
    assert percentile(values, 0.5) == 50.0
    assert percentile(values, 0.95) == 95.0
    assert percentile([], 0.5) is None


# -- scenario mode ------------------------------------------------------------

from tw_general.models.scenario import ScenarioProgress  # noqa: E402


class _Lines:
    """Lua log lines released one per poll, in order."""

    def __init__(self, lines: list[str]) -> None:
        self._lines = list(lines)

    def skip_existing(self) -> None:
        pass

    def read_new(self) -> list[str]:
        return [self._lines.pop(0)] if self._lines else []


def _scenario_service(
    lines,
    progress,
    metrics,
    clock,
    game=None,
    record_unsupported: bool = False,
) -> RunService:
    return RunService(
        game or _Game(),
        _Bridge(),
        _Lines(lines),
        lambda: None,
        lambda: metrics,
        Timeouts(),
        clock=clock,
        sleep=clock.sleep,
        say=lambda _: None,
        read_scenario=lambda: progress,
        record_unsupported=record_unsupported,
    )


_STARTED = ["battle script loaded", "phase: Deployment", "phase: Deployed", "tick 1 state written"]


def test_scenario_passes_only_after_every_order_is_applied() -> None:
    clock = _Clock()
    progress = ScenarioProgress(name="s", status="passed")
    metrics = BridgeMetrics(orders_sent=2)
    lines = [*_STARTED, "order seq=1 applied", "tick 2 state written", "order seq=2 applied"]
    service = _scenario_service(lines, progress, metrics, clock)
    result = service.run()
    assert result.passed
    assert result.step == "scenario_passed"
    assert service.lua_lines[-1] == "order seq=2 applied"


def test_failed_scenario_fails_the_run_with_its_message() -> None:
    clock = _Clock()
    progress = ScenarioProgress(name="s", status="failed", message="step 1 (moved) failed: 3 m")
    result = _scenario_service(_STARTED, progress, BridgeMetrics(), clock).run()
    assert not result.passed
    assert "step 1 (moved) failed" in (result.error or "")


def test_any_failed_order_fails_a_scenario_run() -> None:
    clock = _Clock()
    progress = ScenarioProgress(name="s")
    lines = [*_STARTED, "order seq=9 FAILED: attempt to call nil"]
    result = _scenario_service(lines, progress, BridgeMetrics(), clock).run()
    assert "FAILED" in (result.error or "")


def _game_refusal(seq: str, unit: int, name: str) -> list[str]:
    """The two lines Napoleon logs when a unit cannot use an ability."""
    return [
        f"order seq={seq} unit {unit} ability={name}",
        (
            f"order seq={seq} FAILED: lodi_battle.battle_script:662: "
            f"calling 'perform_special_ability' on bad self "
            f"(error: unit '{unit}' does not support this special ability)"
        ),
    ]


def test_an_unsupported_ability_fails_unless_the_scenario_records_it() -> None:
    clock = _Clock()
    progress = ScenarioProgress(name="ability_probe", status="passed")
    failed = _scenario_service(
        [*_STARTED, *_game_refusal("9", 1, "square_formation")],
        progress,
        BridgeMetrics(orders_sent=1),
        clock,
    ).run()
    assert "does not support" in (failed.error or "")

    metrics = BridgeMetrics(orders_sent=2)
    lines = [
        *_STARTED,
        *_game_refusal("1", 3, "rally"),
        "order seq=2 applied",
    ]
    recorded = _scenario_service(
        lines,
        progress,
        metrics,
        clock,
        record_unsupported=True,
    ).run()
    assert recorded.passed

    other = _scenario_service(
        [*_STARTED, "order seq=9 FAILED: attempt to call nil"],
        progress,
        BridgeMetrics(orders_sent=1),
        clock,
        record_unsupported=True,
    ).run()
    assert "attempt to call nil" in (other.error or "")


def test_a_refusal_does_not_fail_the_probe_through_a_tick_error_or_the_reflex() -> None:
    clock = _Clock()
    progress = ScenarioProgress(name="ability_probe", status="passed")
    lines = [
        *_STARTED,
        *_game_refusal("1", 1, "square_formation"),
        "tick ERR: lodi_battle.battle_script:913: 'for' limit must be a number",
        "reflex: skipped, unit count unreadable",
        "reflex: unit 3 square FAILED: no square",
        "order seq=2 applied",
    ]
    result = _scenario_service(
        lines,
        progress,
        BridgeMetrics(orders_sent=2),
        clock,
        record_unsupported=True,
    ).run()
    assert result.passed
    assert result.step == "scenario_passed"


def test_a_tick_error_still_fails_a_scenario() -> None:
    clock = _Clock()
    progress = ScenarioProgress(name="s")
    lines = [*_STARTED, "tick ERR: something broke"]
    result = _scenario_service(lines, progress, BridgeMetrics(), clock).run()
    assert not result.passed
    assert "tick ERR" in (result.error or "")
    assert result.tick_errors == 1


def test_a_reflex_failure_still_fails_a_normal_scenario() -> None:
    clock = _Clock()
    progress = ScenarioProgress(name="cavalry_square")
    lines = [*_STARTED, "reflex: unit 6 square FAILED: no square"]
    result = _scenario_service(lines, progress, BridgeMetrics(), clock).run()
    assert not result.passed
    assert "square FAILED" in (result.error or "")


def test_a_rejected_batch_line_fails_a_scenario_run() -> None:
    clock = _Clock()
    progress = ScenarioProgress(name="s")
    lines = [*_STARTED, "order seq=9/2 rejected: bad x"]
    result = _scenario_service(lines, progress, BridgeMetrics(), clock).run()
    assert "rejected" in (result.error or "")


def test_scenario_counts_batch_applied_lines() -> None:
    clock = _Clock()
    progress = ScenarioProgress(name="s", status="passed")
    metrics = BridgeMetrics(orders_sent=2)
    lines = [*_STARTED, "order seq=9/1 applied", "order seq=9/2 applied"]
    result = _scenario_service(lines, progress, metrics, clock).run()
    assert result.passed
    assert result.step == "scenario_passed"


def test_scenario_counts_group_move_applied_lines() -> None:
    clock = _Clock()
    progress = ScenarioProgress(name="group_move", status="passed")
    metrics = BridgeMetrics(orders_sent=2)
    lines = [
        *_STARTED,
        "group_move units=3,5,6,7 -> (0.0, -210.0) angle=0 width=280 applied",
        "order seq=2 applied",
    ]
    result = _scenario_service(lines, progress, metrics, clock).run()
    assert result.passed
    assert result.step == "scenario_passed"


def test_batch_ids_still_count_as_the_order_applied() -> None:
    clock = _Clock()
    game = _Game()
    world = _ScriptedWorld(clock, game)
    world.timeline = [
        (5, "lodi battle script loaded"),
        (6, "phase: Deployment"),
        (None, "phase: Deployed"),
        (None, "tick 1 state written (13 units)"),
        (None, "order seq=55/1 read: move unit 1"),
        (None, "order seq=55/1 unit 1 at (0.0, -366.0) -> (0.0, -183.0) run=true"),
        (None, "order seq=55/1 applied"),
    ]
    result = _service(game, world, clock).run()
    assert result.passed, result.error
    assert result.step == "unit_moved"


def test_a_failed_batch_line_fails_the_smoke_test() -> None:
    clock = _Clock()
    game = _Game()
    world = _ScriptedWorld(clock, game)
    world.timeline = [
        (5, "lodi battle script loaded"),
        (6, "phase: Deployment"),
        (None, "phase: Deployed"),
        (None, "tick 1 state written (13 units)"),
        (None, "order seq=55/2 FAILED: boom"),
    ]
    result = _service(game, world, clock).run()
    assert not result.passed
    assert "FAILED" in (result.error or "")


class _RelaunchingGame(_Game):
    """Napoleon.exe vanishes once at t=3 s and comes back under a new ID at t=5 s."""

    def __init__(self, clock: _Clock) -> None:
        super().__init__()
        self._clock = clock

    def pids(self) -> list[int]:
        if not self.launched:
            return []
        if 3 <= self._clock.now < 5:
            return []
        return [42] if self._clock.now < 3 else [43]


def test_a_relaunched_game_is_followed_not_treated_as_a_crash() -> None:
    clock = _Clock()
    game = _RelaunchingGame(clock)
    progress = ScenarioProgress(name="s", status="passed")
    lines = ["", "", "", "", "", "", *_STARTED]
    service = _scenario_service(lines, progress, BridgeMetrics(), clock, game=game)
    result = service.run()
    assert result.passed, result.error
    assert service.pid == 43


# -- full battle -------------------------------------------------------------

_FIGHTING = (
    "tick=1\nlast_seq=\nu=1,1,1,0,300,100,100,180,inf,0,,0\nu=2,1,1,0,-300,80,80,0,inf,0,,0\nend\n"
)
_THEY_ROUT = (
    "tick=9\nlast_seq=\nu=1,1,1,0,300,40,100,180,inf,1,,0\nu=2,1,1,0,-300,70,80,0,inf,0,,0\nend\n"
)
_OURS_2X = (
    "tick=1\nlast_seq=\nu=1,1,1,0,300,21,100,180,inf,0,,0\nu=2,1,1,0,-300,468,468,0,inf,0,,0\nend\n"
)


class _States:
    """State texts handed out in turn; the last one stays."""

    def __init__(self, texts: list[str]) -> None:
        self._texts = list(texts)

    def __call__(self) -> str:
        return self._texts.pop(0) if len(self._texts) > 1 else self._texts[0]


def _full_service(lines, states, clock, metrics=None, **timeouts) -> RunService:
    return RunService(
        _Game(),
        _Bridge(),
        _Lines(lines),
        states,
        lambda: metrics,
        Timeouts(**timeouts),
        clock=clock,
        sleep=clock.sleep,
        say=lambda _: None,
        full_battle=True,
    )


def test_full_battle_ends_when_one_side_routs() -> None:
    clock = _Clock()
    metrics = BridgeMetrics(orders_sent=3, invalid_orders=1, rejections={"dead": 1}, errors=2)
    service = _full_service(
        [*_STARTED, "tick 2 state written"],
        _States([_FIGHTING, _FIGHTING, _THEY_ROUT]),
        clock,
        metrics,
    )
    result = service.run()
    assert result.passed
    assert result.step == "battle_over"
    assert result.winner == "ours"
    assert result.end_reason == "one side beaten"
    assert result.men_start == {"ours": 80, "theirs": 100}
    assert result.men_end == {"ours": 70, "theirs": 40}
    assert result.rejections == {"dead": 1}
    assert result.bridge_errors == 2
    assert result.phases == ["Deployment", "Deployed"]
    assert result.minutes_played is not None


def test_full_battle_ends_when_the_game_says_so() -> None:
    clock = _Clock()
    lines = [*_STARTED, "phase: VictoryCountdown"]
    result = _full_service(lines, _States([_FIGHTING]), clock).run()
    assert result.passed
    assert result.end_reason == "game phase VictoryCountdown"
    assert result.winner == "none"  # 80 vs 100 is not 2x, and nobody is beaten


def test_full_battle_time_limit_is_a_result_with_no_winner() -> None:
    clock = _Clock()
    lines = [*_STARTED] + [f"tick {n} state written" for n in range(2, 200)]
    result = _full_service(lines, _States([_FIGHTING]), clock, max_battle_s=120).run()
    assert result.passed
    assert result.winner == "none"
    assert result.end_reason == "time limit (2 min)"
    assert result.step == "state_written"


def test_full_battle_time_limit_scores_ours_when_we_have_2x_their_men() -> None:
    clock = _Clock()
    lines = [*_STARTED] + [f"tick {n} state written" for n in range(2, 200)]
    result = _full_service(lines, _States([_OURS_2X]), clock, max_battle_s=120).run()
    assert result.passed
    assert result.winner == "ours"
    assert result.end_reason.startswith("time limit")
    assert result.end_reason == "time limit (2 min)"


def test_full_battle_game_end_with_nobody_beaten_uses_the_2x_rule() -> None:
    clock = _Clock()
    lines = [*_STARTED, "phase: Complete"]
    result = _full_service(lines, _States([_OURS_2X]), clock).run()
    assert result.passed
    assert result.end_reason == "game phase Complete"
    assert result.winner == "ours"


def test_full_battle_does_not_fail_on_a_failed_order() -> None:
    clock = _Clock()
    lines = [*_STARTED, "order seq=5 FAILED: no such unit", "tick 2 state written"]
    result = _full_service(lines, _States([_FIGHTING, _THEY_ROUT]), clock).run()
    assert result.passed
    assert result.winner == "ours"


def _error_ticks(count: int) -> list[str]:
    return [f"tick ERR: boom {i + 1}" for i in range(count)]


def test_full_battle_one_tick_error_is_counted_and_the_battle_goes_on() -> None:
    clock = _Clock()
    lines = [*_STARTED, "tick ERR: once", "tick 2 state written"]
    result = _full_service(lines, _States([_FIGHTING, _THEY_ROUT]), clock).run()
    assert result.passed
    assert result.winner == "ours"
    assert result.tick_errors == 1
    assert result.tick_error_first == "tick ERR: once"


def test_full_battle_five_tick_errors_in_a_row_fail() -> None:
    clock = _Clock()
    lines = [*_STARTED, *_error_ticks(5)]
    result = _full_service(lines, _States([_FIGHTING]), clock).run()
    assert not result.passed
    assert result.error == "Lua error: tick ERR: boom 5"
    assert result.tick_errors == 5
    assert result.tick_error_first == "tick ERR: boom 1"


def test_full_battle_five_tick_errors_without_state_written_fail() -> None:
    clock = _Clock()
    lines = [
        *_STARTED,
        "tick ERR: write_state broke 1",
        "tick ERR: write_state broke 2",
        "tick ERR: write_state broke 3",
        "tick ERR: write_state broke 4",
        "tick ERR: write_state broke 5",
    ]
    result = _full_service(lines, _States([_FIGHTING]), clock).run()
    assert not result.passed
    assert result.error == "Lua error: tick ERR: write_state broke 5"
    assert result.tick_errors == 5
    assert result.tick_error_first == "tick ERR: write_state broke 1"


def test_full_battle_a_clean_tick_resets_the_error_streak() -> None:
    clock = _Clock()
    lines = [
        *_STARTED,
        *_error_ticks(4),
        "tick 2 state written",
        *_error_ticks(4),
        "tick 3 state written",
    ]
    result = _full_service(lines, _States([_FIGHTING] * 40 + [_THEY_ROUT]), clock).run()
    assert result.passed
    assert result.tick_errors == 8
