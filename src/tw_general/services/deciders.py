from tw_general.models.battle_state import BattleState
from tw_general.models.decision import Decision, MoveIntent


class ScriptedDecider:
    """Stand-in for Claude: on the first state, move our unit 1 halfway to the map centre.

    No API call, so a smoke test costs nothing and always gives the same order.
    """

    def __init__(self, our_alliance: int = 2, unit: int = 1) -> None:
        self._our_alliance = our_alliance
        self._unit = unit
        self._done = False

    def decide(self, state: BattleState, report: str) -> Decision:
        if self._done:
            return Decision(note="scripted: already ordered")
        for unit in state.units:
            if unit.alliance == self._our_alliance and unit.index == self._unit:
                self._done = True
                return Decision(
                    orders=[MoveIntent(unit=unit.index, x=unit.x / 2, z=unit.z / 2, run=True)],
                    note="scripted: move unit halfway to the map centre",
                )
        return Decision(note=f"scripted: unit {self._unit} not in state")


class VanillaDecider:
    """The game's own AI fights our side. We never write an order, so we never take control."""

    def decide(self, state: BattleState, report: str) -> Decision:
        return Decision(note="vanilla: game AI has our side")
