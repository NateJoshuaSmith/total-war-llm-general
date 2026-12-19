from typing import Annotated, Any, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Discriminator,
    Field,
    Tag,
    ValidationError,
    field_validator,
    model_validator,
)

from tw_general.models.decision import OrderIntent

# Same limit as a wing's intent on the roster.
INTENT_MAX = 200

_COMMAND_ACTIONS = frozenset({"assign", "intent"})


class AssignOrder(BaseModel):
    """Move units to a wing, or back to the general. Not sent to the game."""

    model_config = ConfigDict(frozen=True)

    action: Literal["assign"] = "assign"
    wing: str
    units: list[int] = Field(min_length=1)

    @field_validator("units")
    @classmethod
    def _units(cls, value: list[int]) -> list[int]:
        if any(unit < 1 for unit in value):
            raise ValueError("unit indexes start at 1")
        if len(value) != len(set(value)):
            raise ValueError("a unit is listed twice")
        return value


class IntentOrder(BaseModel):
    """Set a wing's intent. Not sent to the game."""

    model_config = ConfigDict(frozen=True)

    action: Literal["intent"] = "intent"
    wing: str
    text: str = Field(max_length=INTENT_MAX)

    @field_validator("text")
    @classmethod
    def _one_line(cls, value: str) -> str:
        if "\n" in value or "\r" in value:
            raise ValueError("intent must be one line")
        return value


def _action_of(value: Any) -> str:
    if isinstance(value, dict):
        return str(value.get("action", "move"))
    return str(getattr(value, "action", "move"))


CommandOrder = Annotated[
    Annotated[AssignOrder, Tag("assign")] | Annotated[IntentOrder, Tag("intent")],
    Discriminator(_action_of),
]


class CommanderDecision(BaseModel):
    """The decision.json a live session writes. Orders may be empty (hold).

    Assign and intent stay on the decision. They are not unit orders.
    """

    model_config = ConfigDict(frozen=True)

    request_id: int
    plan: str = Field(default="", max_length=120)
    orders: list[OrderIntent] = Field(default_factory=list)
    commands: list[CommandOrder] = Field(default_factory=list)
    # Original positions, so the file keeps the order the session wrote.
    slots: list[str] = Field(default_factory=list, exclude=True)

    @field_validator("plan")
    @classmethod
    def _one_line(cls, value: str) -> str:
        if "\n" in value or "\r" in value:
            raise ValueError("plan must be one line")
        return value

    @model_validator(mode="before")
    @classmethod
    def _split_commands(cls, value: object) -> object:
        if not isinstance(value, dict):
            return value
        raw = value.get("orders", [])
        if raw is None:
            raw = []
        if not isinstance(raw, list):
            return value
        unit_orders: list[object] = []
        commands: list[object] = []
        slots: list[str] = []
        problems: list[str] = []
        for index, item in enumerate(raw):
            action = _action_of(item) if isinstance(item, (dict, BaseModel)) else ""
            if action not in _COMMAND_ACTIONS:
                unit_orders.append(item)
                slots.append("order")
                continue
            try:
                commands.append(_parse_command(item))
            except ValidationError as exc:
                problems.append(f"order {index + 1}: {_first_message(exc)}")
            slots.append("command")
        if problems:
            raise ValueError("; ".join(problems))
        updated = dict(value)
        updated["orders"] = unit_orders
        updated["commands"] = commands
        updated["slots"] = slots
        return updated

    def file_payload(self) -> dict[str, object]:
        """decision.json: one orders list, in the order the session sent them."""
        dumped_orders = [order.model_dump(mode="json", exclude_none=True) for order in self.orders]
        dumped_commands = [
            command.model_dump(mode="json", exclude_none=True) for command in self.commands
        ]
        if len(self.slots) != len(dumped_orders) + len(dumped_commands):
            orders: list[dict[str, object]] = [*dumped_commands, *dumped_orders]
        else:
            orders = []
            order_at = 0
            command_at = 0
            for slot in self.slots:
                if slot == "command":
                    orders.append(dumped_commands[command_at])
                    command_at += 1
                else:
                    orders.append(dumped_orders[order_at])
                    order_at += 1
        return {"request_id": self.request_id, "plan": self.plan, "orders": orders}

    def order_count(self) -> int:
        return len(self.orders) + len(self.commands)


def _parse_command(item: object) -> AssignOrder | IntentOrder:
    action = _action_of(item)
    if action == "assign":
        return AssignOrder.model_validate(item)
    return IntentOrder.model_validate(item)


def _first_message(exc: ValidationError) -> str:
    error = exc.errors()[0]
    message = str(error["msg"])
    prefix = "Value error, "
    if message.startswith(prefix):
        message = message[len(prefix) :]
    where = ".".join(str(part) for part in error["loc"])
    if where:
        return f"{where}: {message}"
    return message
