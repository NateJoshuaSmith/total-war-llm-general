import json
import logging
from pathlib import Path

import pytest

from tw_general.models.battle_state import BattleState, Unit, UnitType
from tw_general.models.decision import AbilityIntent, Decision, HaltIntent
from tw_general.models.scenario import OrdersStep, OrderStep, WaitStep
from tw_general.repositories.battle_files import BattleRepository
from tw_general.repositories.orders_file import OrdersFileRepository
from tw_general.repositories.run_files import ScenarioRepository
from tw_general.repositories.unit_abilities import (
    MENU_ABILITIES,
    UnitAbilitiesRepository,
    packaged_unit_abilities,
)
from tw_general.services.bridge_service import BridgeService
from tw_general.services.commander_decider import CommanderDecider
from tw_general.services.commander_menu import menu_text
from tw_general.services.order_service import OrderService
from tw_general.services.order_validator import OrderValidator
from tw_general.services.report import build_report
from tw_general.services.unit_abilities import (
    AbilityBook,
    table_from_probe_log,
    types_for_alliance,
)

_REPO = Path(__file__).resolve().parents[3]
_FUSILIERS = "Inf_Line_Austrian_German_Fusiliers"
_GENERAL = "Gen_Johann_Beaulieu"
_GUN = "Art_Foot_Austrian_12_lber"
_TOGGLES = frozenset(
    {"square_formation", "wedge_formation", "unlimber", "light_infantry_behaviour"}
)
_PROBE_TABLE = {
    _GENERAL: ("rally",),
    _GUN: ("unlimber",),
    _FUSILIERS: ("square_formation", "fire_and_advance"),
    "Inf_Light_Austrian_Grenzers": ("light_infantry_behaviour",),
    "Inf_Gren_Austrian_German_Grenadiers": ("square_formation", "fire_and_advance"),
    "Inf_Militia_Austrian_Landwehr": (),
    "Gen_Early_Napoleon": ("rally",),
    "Cav_Heavy_French_Dragoons": ("wedge_formation",),
    "Inf_Gren_French_Grenadiers": ("square_formation", "fire_and_advance"),
    "Inf_Line_French_Fusiliers": ("square_formation", "fire_and_advance"),
    "Inf_Line_French_Revolutionary_Infantry": ("square_formation",),
    "Art_Horse_French_6_lber": ("unlimber",),
}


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


def _unit(index: int = 3, *, routing: bool = False) -> Unit:
    return Unit(
        alliance=2,
        army=1,
        index=index,
        x=0.0,
        z=0.0,
        men=100,
        initial_men=100,
        type=UnitType.inf,
        routing=routing,
    )


def _book(table: dict[str, list[str]], types: dict[int, str] | None = None) -> AbilityBook:
    mapped = {3: _FUSILIERS} if types is None else types
    return AbilityBook(table, mapped)


def _check(book: AbilityBook, *orders: AbilityIntent, routing: bool = False, index: int = 3):
    state = BattleState(tick=1, units=[_unit(index, routing=routing)])
    return OrderValidator(abilities=book).validate(state, 2, list(orders))


def test_test1_maps_our_unit_index_to_its_type() -> None:
    battle = BattleRepository().read(_REPO / "eval" / "battles" / "test1.json")
    ours = types_for_alliance(battle, 2)
    assert ours[1] == _GENERAL
    assert ours[2] == "Art_Foot_Austrian_12_lber"
    assert ours[3] == _FUSILIERS
    assert ours[5] == _FUSILIERS
    assert len(ours) == len(battle.sides[1].units)
    assert types_for_alliance(battle, 1)[1] == "Gen_Early_Napoleon"
    assert types_for_alliance(battle, 0) == {}


def test_packaged_table_matches_the_probe() -> None:
    path = packaged_unit_abilities()
    raw = json.loads(path.read_text(encoding="utf-8"))
    assert "limber" in raw["_note"]
    table = UnitAbilitiesRepository(path).read()
    assert table == _PROBE_TABLE
    assert "_note" not in table


def test_a_listed_ability_is_allowed_and_rally_on_fusiliers_is_not() -> None:
    book = _book({_FUSILIERS: ["square_formation", "fire_and_advance"]})
    rally = AbilityIntent(unit=3, name="rally")
    square = AbilityIntent(unit=3, name="square_formation")
    refused = _check(book, rally)
    assert refused.accepted == ()
    assert refused.rejected[0].kind == "no_ability"
    assert refused.rejected[0].reason == "unit 3: no rally ability"
    assert _check(book, square).accepted == (square,)


def test_unknown_type_and_a_missing_table_entry_are_allowed() -> None:
    rally = AbilityIntent(unit=3, name="rally")
    unmapped = _check(_book({_FUSILIERS: ["square_formation"]}, types={}), rally)
    assert unmapped.accepted == (rally,)
    missing = _check(_book({}, types={3: "Inf_Not_In_The_Table"}), rally)
    assert missing.accepted == (rally,)


def test_an_empty_list_offers_nothing() -> None:
    book = _book({_FUSILIERS: []})
    state = BattleState(tick=1, units=[_unit()])
    assert "abilities: none" in build_report(state, abilities=book)
    refused = _check(book, AbilityIntent(unit=3, name="square_formation"))
    assert refused.rejected[0].reason == "unit 3: no square_formation ability"


def test_the_report_and_the_request_list_abilities(tmp_path: Path) -> None:
    book = _book({_FUSILIERS: ["square_formation", "fire_and_advance"]})
    state = BattleState(tick=4, units=[_unit()])
    report = build_report(state, abilities=book)
    assert "a2.1.3 inf 100% (0,0) ok abilities: square_formation, fire_and_advance near" in report
    folder = tmp_path / "commander"
    decider = CommanderDecider(
        folder,
        tmp_path / "run",
        validator=OrderValidator(abilities=book),
        abilities=book,
    )
    decider.prepare()
    decider.decide(state, report)
    body = json.loads((folder / "request.json").read_text(encoding="utf-8"))
    assert "abilities: square_formation, fire_and_advance" in body["report"]


def test_a_log_line_marks_the_ability_unavailable_for_the_battle() -> None:
    book = _book({})
    attempt, failed = _game_refusal("8", 3, "rally")
    stamped = [f"2026-12-18 12:00:00 {attempt}", f"2026-12-18 12:00:01 {failed}"]
    assert book.note_log_line(stamped[0]) is False
    assert book.note_log_line(stamped[1]) is True
    assert book.note_log_line(stamped[0]) is False
    assert book.note_log_line(stamped[1]) is False
    state = BattleState(tick=5, units=[_unit()])
    report = build_report(state, abilities=book)
    assert "abilities: unknown unavailable: rally" in report
    refused = _check(book, AbilityIntent(unit=3, name="rally"))
    assert refused.rejected[0].reason == "unit 3: no rally ability"
    other = AbilityIntent(unit=3, name="square_formation")
    assert _check(book, other).accepted == (other,)
    wrong_unit = failed.replace("unit '3'", "unit '9'")
    wrong_seq = failed.replace("seq=8 FAILED", "seq=9 FAILED")
    assert book.note_log_line(attempt) is False
    assert book.note_log_line(wrong_unit) is False
    assert book.note_log_line(attempt) is False
    assert book.note_log_line(wrong_seq) is False
    inspire = _game_refusal("8", 3, "inspire_unit")
    assert book.note_log_line(inspire[0]) is False
    assert book.note_log_line(inspire[1]) is False


def test_an_unlimber_refusal_is_not_remembered() -> None:
    book = _book({_GUN: ["unlimber"]}, types={2: _GUN})
    attempt, failed = _game_refusal("8", 2, "unlimber")
    assert book.note_log_line(attempt) is False
    assert book.note_log_line(failed) is False
    assert book.unavailable(2) == ()
    unlimber = AbilityIntent(unit=2, name="unlimber")
    assert _check(book, unlimber, index=2).accepted == (unlimber,)
    rally_attempt, rally_failed = _game_refusal("9", 2, "rally")
    assert book.note_log_line(rally_attempt) is False
    assert book.note_log_line(rally_failed) is True
    assert book.unavailable(2) == ("rally",)


def test_type_name_comes_from_the_battle_file() -> None:
    book = _book({_FUSILIERS: ["square_formation"]}, types={3: _FUSILIERS})
    assert book.type_name(3) == _FUSILIERS
    assert book.type_name(9) is None


def test_a_note_key_is_not_a_unit_type(tmp_path: Path) -> None:
    path = tmp_path / "unit_abilities.json"
    path.write_text(
        json.dumps({"_note": "unlimber depends on limber", _FUSILIERS: ["rally"]}),
        encoding="utf-8",
    )
    assert UnitAbilitiesRepository(path).read() == {_FUSILIERS: ("rally",)}


def test_a_routing_unit_may_rally_only_when_it_has_rally() -> None:
    book = _book(
        {_FUSILIERS: ["square_formation"], _GENERAL: ["rally"]},
        types={3: _FUSILIERS, 1: _GENERAL},
    )
    rally = AbilityIntent(unit=3, name="rally")
    refused = _check(book, rally, routing=True)
    assert refused.rejected[0].reason == "unit 3: routing (only release or camera)"
    general = AbilityIntent(unit=1, name="rally")
    assert _check(book, general, routing=True, index=1).accepted == (general,)
    move_reason = _check(
        book,
        AbilityIntent(unit=1, name="square_formation"),
        routing=True,
        index=1,
    )
    assert move_reason.rejected[0].reason == "unit 1: routing (only release, camera, or rally)"


def test_menu_says_abilities_depend_on_the_unit() -> None:
    text = menu_text()
    ability = text.split("\nability\n", 1)[1].split("\n\n", 1)[0]
    assert "abilities depend on the unit" in ability
    assert "report" in ability


def test_probe_log_builds_a_table_only_for_a_finished_type() -> None:
    types = {3: _FUSILIERS, 5: _FUSILIERS}
    lines: list[str] = []
    for unit in (3, 5):
        for name in MENU_ABILITIES:
            attempt, failed = _game_refusal("1", unit, name)
            lines.append(attempt)
            if name == "rally":
                lines.append(failed)
    table = table_from_probe_log(lines, types)
    assert table == {
        _FUSILIERS: [
            "square_formation",
            "fire_and_advance",
            "wedge_formation",
            "unlimber",
            "light_infantry_behaviour",
        ]
    }
    assert table_from_probe_log(_game_refusal("1", 3, "rally"), types) == {}
    refused_all = [line for name in MENU_ABILITIES for line in _game_refusal("1", 3, name)]
    assert table_from_probe_log(refused_all, {3: _FUSILIERS}) == {_FUSILIERS: []}
    old_line = "order seq=1 unit 3 ability=rally unsupported: does not support this special ability"
    assert table_from_probe_log([old_line], {3: _FUSILIERS}) == {}


def test_repository_rejects_an_unknown_ability_name(tmp_path: Path) -> None:
    path = tmp_path / "unit_abilities.json"
    path.write_text(json.dumps({_FUSILIERS: ["fly"]}), encoding="utf-8")
    with pytest.raises(ValueError, match="unknown ability"):
        UnitAbilitiesRepository(path).read()


def test_ability_probe_orders_every_ability_and_records_refusals() -> None:
    scenario = ScenarioRepository(_REPO / "eval" / "scenarios").read("ability_probe")
    battle = BattleRepository().read(_REPO / "eval" / "battles" / "test1.json")
    assert scenario.battle == "test1"
    assert scenario.record_unsupported is True
    expected = []
    for name in MENU_ABILITIES:
        expected.append(name)
        if name in _TOGGLES:
            expected.append(name)
    by_unit: dict[int, list[str]] = {}
    saw_release = False
    for step in scenario.steps:
        if isinstance(step, OrderStep):
            assert step.order.action == "ability"
            by_unit.setdefault(step.order.unit, []).append(step.order.name)
        elif isinstance(step, WaitStep):
            assert step.wait == 1
        elif isinstance(step, OrdersStep):
            saw_release = True
            released = [order.unit for order in step.orders]
            assert [order.action for order in step.orders] == ["release"] * len(released)
            assert released == list(range(1, len(battle.sides[1].units) + 1))
        else:
            raise AssertionError(type(step))
    indexes = list(range(1, len(battle.sides[1].units) + 1))
    assert list(by_unit) == indexes
    assert all(names == expected for names in by_unit.values())
    assert saw_release


def test_french_ability_probe_orders_every_ability_on_the_player_side() -> None:
    scenario = ScenarioRepository(_REPO / "eval" / "scenarios").read("french_ability_probe")
    battle = BattleRepository().read(_REPO / "eval" / "battles" / "french_probe.json")
    assert scenario.battle == "french_probe"
    assert battle.our_side == 0
    assert scenario.record_unsupported is True
    expected = []
    for name in MENU_ABILITIES:
        expected.append(name)
        if name in _TOGGLES:
            expected.append(name)
    by_unit: dict[int, list[str]] = {}
    saw_release = False
    for step in scenario.steps:
        if isinstance(step, OrderStep):
            assert step.order.action == "ability"
            by_unit.setdefault(step.order.unit, []).append(step.order.name)
        elif isinstance(step, WaitStep):
            assert step.wait == 1
        elif isinstance(step, OrdersStep):
            saw_release = True
            released = [order.unit for order in step.orders]
            assert [order.action for order in step.orders] == ["release"] * len(released)
            assert released == list(range(1, len(battle.sides[0].units) + 1))
        else:
            raise AssertionError(type(step))
    indexes = list(range(1, len(battle.sides[0].units) + 1))
    assert list(by_unit) == indexes
    assert all(names == expected for names in by_unit.values())
    assert saw_release


class _States:
    def __init__(self, text: str) -> None:
        self._text = text

    def read(self) -> str:
        return self._text


class _Log:
    def __init__(self, lines: list[str]) -> None:
        self._lines = lines

    def read_new(self) -> list[str]:
        found, self._lines = self._lines, []
        return found


class _Decider:
    def __init__(self, decision: Decision) -> None:
        self._decision = decision
        self.report = ""

    def decide(self, state: BattleState, report: str) -> Decision:
        self.report = report
        return self._decision


class _Orders:
    def write_batch(self, *args: object, **kwargs: object) -> None:
        raise AssertionError(args)


def test_the_bridge_learns_a_refusal_before_the_next_order_is_written() -> None:
    book = _book({})
    decider = _Decider(Decision(orders=[AbilityIntent(unit=3, name="rally")]))
    service = BridgeService(
        _States("tick=4\nu=2,1,3,0,0,100\nend\n"),
        OrderService(_Orders(), clock=lambda: 1000),
        decider,
        logging.getLogger("test.unit_abilities"),
        abilities=book,
        lua_log=_Log(_game_refusal("8", 3, "rally")),
    )
    service.tick()
    assert "unavailable: rally" in decider.report
    assert service.metrics.rejections == {"no_ability": 1}


def test_square_units_lists_units_that_can_form_square() -> None:
    battle = BattleRepository().read(_REPO / "eval" / "battles" / "test1.json")
    book = AbilityBook(
        UnitAbilitiesRepository(packaged_unit_abilities()).read(),
        types_for_alliance(battle, 2),
    )
    units = [
        Unit(
            alliance=2,
            army=1,
            index=index,
            x=0.0,
            z=0.0,
            men=100,
            type=UnitType.inf,
        )
        for index in range(1, 8)
    ]
    assert book.square_units(units, 2) == (3, 5, 6)
    gone = [
        unit.model_copy(update={"gone": True, "men": 0}) if unit.index == 5 else unit
        for unit in units
    ]
    assert book.square_units(gone, 2) == (3, 6)


def test_a_square_refusal_drops_that_unit_from_the_list() -> None:
    book = _book({_FUSILIERS: ["square_formation", "fire_and_advance"]})
    units = [_unit(3)]
    assert book.square_units(units, 2) == (3,)
    attempt, failed = _game_refusal("8", 3, "square_formation")
    assert book.note_log_line(attempt) is False
    assert book.note_log_line(failed) is True
    assert book.square_units(units, 2) == ()


def test_the_bridge_writes_square_units_from_the_ability_table(tmp_path: Path) -> None:
    battle = BattleRepository().read(_REPO / "eval" / "battles" / "test1.json")
    book = AbilityBook(
        UnitAbilitiesRepository(packaged_unit_abilities()).read(),
        types_for_alliance(battle, 2),
    )
    state = (
        "tick=4\n"
        "u=2,1,1,0,0,24\n"
        "u=2,1,3,0,0,100\n"
        "u=2,1,4,0,0,100\n"
        "u=2,1,5,0,0,100\n"
        "u=2,1,6,0,0,100\n"
        "u=2,1,7,0,0,100\n"
        "end\n"
    )
    orders_path = tmp_path / "twllm_orders.txt"
    service = BridgeService(
        _States(state),
        OrderService(OrdersFileRepository(orders_path), clock=lambda: 1000),
        _Decider(Decision(orders=[HaltIntent(unit=3)])),
        logging.getLogger("test.square_units"),
        square_book=book,
    )
    service.tick()
    written = orders_path.read_bytes()
    assert b"square_units=3,5,6\n" in written
    assert b"unit=3\n" in written
    assert b"action=halt\n" in written
