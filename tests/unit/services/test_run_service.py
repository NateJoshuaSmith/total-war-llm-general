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
