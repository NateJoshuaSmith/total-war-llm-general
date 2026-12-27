"""Order menu text, built from the order models so it stays in step with them."""

import json
import types
from typing import Literal, Union, get_args, get_origin

from annotated_types import Ge, Gt, Le, Lt
from pydantic import BaseModel, ValidationError
from pydantic.fields import FieldInfo
from pydantic.types import AllowInfNan

from tw_general.models.commander import INTENT_MAX, AssignOrder, IntentOrder
from tw_general.models.decision import (
    LINE_SPACING_MAX,
    LINE_SPACING_MIN,
    OrderIntent,
)
from tw_general.services.order_validator import MAX_WIDTH_M, MIN_WIDTH_M

# The camera order is a test tool. The general's menu does not offer it.
NOT_FOR_THE_GENERAL = frozenset({"camera", "line_shift", "line_wheel", "detach", "rejoin"})
# A wing commands its own units. The line is the general's.
NOT_FOR_A_WING = frozenset(
    {"line", "line_advance", "line_attack", "line_shift", "line_wheel", "detach", "rejoin"}
)

_EXAMPLE_VALUES: dict[str, object] = {
    "unit": 1,
    "target": 1,
    "x": 60,
    "z": 0,
    "run": True,
    "on": True,
    "angle": 90,
    "width": 40,
    "units": [3, 4],
}


def iter_order_models() -> list[tuple[str, type[BaseModel]]]:
    """Each action tag and its model, in the order OrderIntent declares them."""
    union = get_args(OrderIntent)[0]
    found: list[tuple[str, type[BaseModel]]] = []
    for member in get_args(union):
        model, tag = get_args(member)
        found.append((str(tag.tag), model))
    return found


def action_tags() -> frozenset[str]:
    return frozenset(action for action, _model in iter_order_models())


def menu_text(*, for_general: bool = True) -> str:
    """Every order the general can give, with fields, ranges and an example.

    A wing's menu leaves out assign and intent. Those are the general's.
    """
    lines = ["Orders"]
    for action, model in iter_order_models():
        if action in NOT_FOR_THE_GENERAL:
            continue
        if not for_general and action in NOT_FOR_A_WING:
            continue
        example, notes = _example(model, action)
        lines.append("")
        lines.append(action)
        for name, field in model.model_fields.items():
            if name == "action":
                continue
            lines.append(f"  {name}: {_describe(name, field)}")
        for note in notes:
            lines.append(f"  note: {note}")
        if action == "ability":
            lines.append("  note: abilities depend on the unit; see that unit's line in the report")
        if action == "line":
            lines.append(
                "  note: places living infantry in a row; cavalry and guns stay out; "
                "units keep their left-to-right order"
            )
        if action == "line_advance":
            lines.append("  note: moves the formed line as one group; form a line first")
        if action == "line_attack":
            lines.append(
                "  note: marches the line to 85 m from that enemy infantry or guns "
                "and holds; cavalry is refused; form a line first"
            )
        if action == "line_shift":
            lines.append("  note: slides the formed line sideways as one group")
        if action == "line_wheel":
            lines.append(
                "  note: swings one end of the line; positive is forward, up to 60 degrees"
            )
        if action == "detach":
            lines.append("  note: takes the unit out of the line so it can be ordered on its own")
        if action == "rejoin":
            lines.append("  note: puts a detached unit back into the line")
        if action == "group_move":
            lines.append("  note: 2 to 8 of our units, moved as one group")
        lines.append(f"  example: {json.dumps(example, ensure_ascii=False)}")
    if for_general:
        lines.extend(_command_lines())
    return "\n".join(lines) + "\n"


_ASSIGN_EXAMPLE = {"action": "assign", "wing": "left", "units": [3, 4, 9]}
_INTENT_TEXT = "hold z=250 west of x=-100, protect the guns, square if cavalry comes"
_INTENT_EXAMPLE = {"action": "intent", "wing": "left", "text": _INTENT_TEXT}


def command_actions() -> frozenset[str]:
    return frozenset({"assign", "intent"})


def _command_lines() -> list[str]:
    assign = AssignOrder.model_validate(_ASSIGN_EXAMPLE)
    intent = IntentOrder.model_validate(_INTENT_EXAMPLE)
    return [
        "",
        "assign",
        "  wing: text, a wing name or general, required",
        "  units: integers, at least one, required",
        "  note: general takes those units back",
        "  note: checked and logged, and not sent to the game",
        f"  example: {json.dumps(assign.model_dump(mode='json'), ensure_ascii=False)}",
        "",
        "intent",
        "  wing: text, a wing name, required",
        f"  text: text, at most {INTENT_MAX} characters, one line, required",
        "  note: shown on that wing's requests until it is changed",
        "  note: checked and logged, and not sent to the game",
        f"  example: {json.dumps(intent.model_dump(mode='json'), ensure_ascii=False)}",
    ]


def _example(model: type[BaseModel], action: str) -> tuple[dict[str, object], list[str]]:
    custom = {
        "line": {"action": "line", "z": 200},
        "line_advance": {"action": "line_advance", "distance": 60},
        "line_attack": {"action": "line_attack", "target": "a1.1.4"},
        "line_shift": {"action": "line_shift", "dx": 80},
        "line_wheel": {"action": "line_wheel", "end": "left", "angle": 30},
        "detach": {"action": "detach", "unit": 5},
        "rejoin": {"action": "rejoin", "unit": 5},
    }
    if action in custom:
        return custom[action], []
    data: dict[str, object] = {"action": action}
    for name, field in model.model_fields.items():
        if name == "action" or not field.is_required():
            continue
        data[name] = _sample(name, field)
    notes: list[str] = []
    seen: set[str] = set()
    skipped: list[str] = []
    for name, field in model.model_fields.items():
        if name == "action" or field.is_required():
            continue
        trial = dict(data)
        trial[name] = _sample(name, field)
        ok, message = _accepts(model, trial)
        if ok:
            data = trial
            continue
        skipped.append(name)
        if message and message not in seen:
            seen.add(message)
            notes.append(message)
    if skipped:
        trial = dict(data)
        for name in skipped:
            trial[name] = _sample(name, model.model_fields[name])
        ok, _message = _accepts(model, trial)
        if ok:
            data = trial
    built = model.model_validate(data)
    dumped = built.model_dump(mode="json", exclude_none=True)
    return dict(dumped), notes


def _accepts(model: type[BaseModel], data: dict[str, object]) -> tuple[bool, str]:
    try:
        model.model_validate(data)
    except ValidationError as exc:
        return False, _clean_message(str(exc.errors()[0]["msg"]))
    return True, ""


def _sample(name: str, field: FieldInfo) -> object:
    if name in _EXAMPLE_VALUES:
        return _EXAMPLE_VALUES[name]
    core = _unwrap(field.annotation)
    choices = _literal_values(core)
    if choices:
        return choices[0]
    if core is bool:
        return True
    if core is int:
        return _int_sample(field)
    if core is float:
        return _float_sample(field)
    if get_origin(core) is list:
        return [3, 4]
    raise RuntimeError(f"no example value for {name}")


def _int_sample(field: FieldInfo) -> int:
    for item in field.metadata:
        if isinstance(item, Ge):
            return int(item.ge)
        if isinstance(item, Gt):
            return int(item.gt) + 1
    return 1


def _float_sample(field: FieldInfo) -> float:
    for item in field.metadata:
        if isinstance(item, Gt):
            return float(item.gt) + 1
        if isinstance(item, Ge):
            return float(item.ge)
    return 0.0


def _describe(name: str, field: FieldInfo) -> str:
    core = _unwrap(field.annotation)
    parts = [_type_name(core)]
    # Line width uses the order checker's limits.
    if name == "width":
        parts.append(f"{MIN_WIDTH_M:g} to {MAX_WIDTH_M:g} m")
    if name == "spacing":
        parts.append(f"{LINE_SPACING_MIN:g} to {LINE_SPACING_MAX:g} m")
    for item in field.metadata:
        if name == "width" and isinstance(item, (Ge, Gt, Le, Lt)):
            continue
        if name == "spacing" and isinstance(item, (Ge, Gt, Le, Lt)):
            continue
        if isinstance(item, Ge):
            parts.append(f">= {item.ge}")
        elif isinstance(item, Gt):
            parts.append(f"> {item.gt}")
        elif isinstance(item, Le):
            parts.append(f"<= {item.le}")
        elif isinstance(item, Lt):
            parts.append(f"< {item.lt}")
        elif isinstance(item, AllowInfNan) and item.allow_inf_nan is False:
            parts.append("finite")
    choices = _literal_values(core)
    if choices:
        parts.append("one of " + ", ".join(choices))
    parts.append(_default_text(field))
    return ", ".join(parts)


def _default_text(field: FieldInfo) -> str:
    if field.is_required():
        return "required"
    default = field.default
    if isinstance(default, bool):
        return "default true" if default else "default false"
    if default is None:
        return "optional"
    return f"default {default}"


def _unwrap(annotation: object) -> object:
    origin = get_origin(annotation)
    if origin in (Union, types.UnionType):
        parts = [part for part in get_args(annotation) if part is not type(None)]
        if len(parts) == 1:
            return parts[0]
    return annotation


def _literal_values(annotation: object) -> tuple[str, ...] | None:
    if get_origin(annotation) is not Literal:
        return None
    return tuple(str(value) for value in get_args(annotation))


def _type_name(annotation: object) -> str:
    if annotation is int:
        return "integer"
    if annotation is float:
        return "number"
    if annotation is bool:
        return "boolean"
    if annotation is str:
        return "text"
    if get_origin(annotation) is Literal:
        return "choice"
    if get_origin(annotation) is list:
        return "integers"
    return "value"


def _clean_message(message: str) -> str:
    prefix = "Value error, "
    if message.startswith(prefix):
        return message[len(prefix) :]
    return message
