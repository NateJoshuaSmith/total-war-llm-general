import argparse
import sys
from typing import get_args

from pydantic import ValidationError

from tw_general.controllers.game_dir import resolve_game_dir
from tw_general.models.order import AbilityName, BattleSpeed, ToggleAction
from tw_general.repositories.orders_file import OrdersFileRepository, format_speed, sanitize_plan
from tw_general.services.order_service import OrderService


def _speed_arg(value: str) -> float:
    try:
        number = float(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("speed must be a number from 0.1 to 1") from exc
    try:
        return BattleSpeed(speed=number).speed
    except ValidationError as exc:
        raise argparse.ArgumentTypeError("speed must be a number from 0.1 to 1") from exc


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Write one order for the Lodi battle script.")
    parser.add_argument("--unit", type=int, default=None)
    parser.add_argument("--x", type=float)
    parser.add_argument("--z", type=float)
    parser.add_argument("--walk", action="store_true", help="Walk. The default is to run.")
    parser.add_argument(
        "--angle",
        type=float,
        default=None,
        help="Facing in degrees for a move. 0 is north (+z), clockwise. Use with --width.",
    )
    parser.add_argument(
        "--width",
        type=float,
        default=None,
        help="Line width in metres for a move. Use with --angle.",
    )
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--release",
        action="store_true",
        help="Hand the unit back to the game's AI. Only --unit is needed.",
    )
    mode.add_argument(
        "--halt",
        action="store_true",
        help="Stop the unit. Only --unit is needed.",
    )
    mode.add_argument(
        "--attack",
        type=int,
        metavar="TARGET",
        help="Attack the enemy unit with this index. Add --walk to walk. The default is to run.",
    )
    mode.add_argument(
        "--fire-at-will",
        choices=("on", "off"),
        help="Tell the unit to fire on its own, or not. Only --unit is needed.",
    )
    mode.add_argument(
        "--skirmish",
        choices=("on", "off"),
        help="Turn skirmish mode on or off. Only --unit is needed.",
    )
    mode.add_argument(
        "--melee",
        choices=("on", "off"),
        help="Turn melee mode on or off. Only --unit is needed.",
    )
    mode.add_argument(
        "--camera",
        action="store_true",
        help="Point the camera at the unit. Only --unit is needed. Does not take control.",
    )
    mode.add_argument(
        "--ability",
        choices=get_args(AbilityName),
        metavar="NAME",
        help="Use a special ability. Only --unit is needed.",
    )
    parser.add_argument(
        "--speed",
        type=_speed_arg,
        default=None,
        help="Battle speed from 0.1 to 1. 1 is normal. On its own, writes a speed-only file.",
    )
    parser.add_argument(
        "--plan",
        default=None,
        help=(
            'One line for the advisor, for example "Hold the ridge". '
            "On its own, writes a plan-only file."
        ),
    )
    parser.add_argument(
        "--game-dir",
        default=None,
        help="Napoleon install folder. Defaults to TWLLM_GAME_DIR, else the Steam path.",
    )
    return parser


def _toggle(args: argparse.Namespace) -> tuple[ToggleAction, bool] | None:
    choices: tuple[tuple[ToggleAction, str | None], ...] = (
        ("fire_at_will", args.fire_at_will),
        ("skirmish", args.skirmish),
        ("melee", args.melee),
    )
    for action, value in choices:
        if value is not None:
            return action, value == "on"
    return None


def _wants_an_order(args: argparse.Namespace, toggle: tuple[ToggleAction, bool] | None) -> bool:
    return (
        args.unit is not None
        or args.x is not None
        or args.z is not None
        or args.walk
        or args.angle is not None
        or args.width is not None
        or args.halt
        or args.release
        or args.attack is not None
        or toggle is not None
        or args.camera
        or args.ability is not None
    )


def _say(text: str, plan: str) -> None:
    if plan:
        text = text.replace(
            " Lua picks it up within 3 s.",
            f" Plan: {plan}. Lua picks it up within 3 s.",
            1,
        )
    print(text)


def main(argv: list[str] | None = None) -> None:
    parser = _parser()
    args = parser.parse_args(argv)
    toggle = _toggle(args)
    plan = sanitize_plan(args.plan) if args.plan is not None else ""
    if not _wants_an_order(args, toggle) and (args.speed is not None or plan):
        game_dir = resolve_game_dir(args.game_dir)
        if not game_dir.is_dir():
            print(f"Game directory does not exist: {game_dir}", file=sys.stderr)
            raise SystemExit(2)
        service = OrderService(OrdersFileRepository(game_dir / "twllm_orders.txt"))
        if args.speed is not None:
            seq = service.send_speed(args.speed, plan=plan or None)
            text = f"Sent speed {seq}: battle speed {format_speed(args.speed)}."
            if plan:
                text += f" Plan: {plan}."
            print(f"{text} Lua picks it up within 3 s.")
            return
        seq = service.send_plan(plan)
        print(f"Sent plan {seq}: {plan}. Lua picks it up within 3 s.")
        return
    if not _wants_an_order(args, toggle) and args.plan is not None:
        parser.error("--plan is empty")
    if args.unit is None:
        parser.error("--unit is required")
    if args.halt and (args.x is not None or args.z is not None):
        parser.error("--halt cannot be combined with --x or --z")
    if args.attack is not None and (args.x is not None or args.z is not None):
        parser.error("--attack cannot be combined with --x or --z")
    if toggle is not None and (args.x is not None or args.z is not None):
        parser.error(f"--{toggle[0].replace('_', '-')} cannot be combined with --x or --z")
    if args.camera and (args.x is not None or args.z is not None):
        parser.error("--camera cannot be combined with --x or --z")
    if args.ability is not None and (args.x is not None or args.z is not None):
        parser.error("--ability cannot be combined with --x or --z")
    if (args.angle is None) != (args.width is None):
        parser.error("--angle and --width must be given together")
    if args.width is not None and args.width <= 0:
        parser.error("--width must be greater than 0")
    if args.angle is not None and (
        args.halt
        or args.release
        or args.attack is not None
        or toggle is not None
        or args.camera
        or args.ability is not None
    ):
        parser.error("--angle and --width are only for a move")

    game_dir = resolve_game_dir(args.game_dir)
    if not game_dir.is_dir():
        print(f"Game directory does not exist: {game_dir}", file=sys.stderr)
        raise SystemExit(2)

    service = OrderService(OrdersFileRepository(game_dir / "twllm_orders.txt"))
    speed = args.speed
    shown = plan or None
    if args.halt:
        order = service.send_halt(args.unit, speed=speed, plan=shown)
        _say(f"Sent order {order.seq}: halted unit {order.unit}. Lua picks it up within 3 s.", plan)
        return

    if args.attack is not None:
        order = service.send_attack(
            args.unit, args.attack, run=not args.walk, speed=speed, plan=shown
        )
        pace = "running" if order.run else "walking"
        _say(
            f"Sent order {order.seq}: unit {order.unit} attacks enemy unit {order.target}, "
            f"{pace}. Lua picks it up within 3 s.",
            plan,
        )
        return

    if args.release:
        order = service.send_release(args.unit, speed=speed, plan=shown)
        _say(
            f"Sent order {order.seq}: released unit {order.unit}. Lua picks it up within 3 s.",
            plan,
        )
        return

    if toggle is not None:
        action, enabled = toggle
        order = service.send_toggle(args.unit, action, enabled, speed=speed, plan=shown)
        state = "on" if order.on else "off"
        _say(
            f"Sent order {order.seq}: unit {order.unit} {order.action} {state}. "
            "Lua picks it up within 3 s.",
            plan,
        )
        return

    if args.camera:
        order = service.send_camera(args.unit, speed=speed, plan=shown)
        _say(
            f"Sent order {order.seq}: camera on unit {order.unit}. Lua picks it up within 3 s.",
            plan,
        )
        return

    if args.ability is not None:
        order = service.send_ability(args.unit, args.ability, speed=speed, plan=shown)
        _say(
            f"Sent order {order.seq}: unit {order.unit} ability={order.name}. "
            "Lua picks it up within 3 s.",
            plan,
        )
        return

    if args.x is None or args.z is None:
        parser.error(
            "--x and --z are required unless --release, --halt, --attack, "
            "--fire-at-will, --skirmish, --melee, --camera, --ability or --plan is set"
        )

    order = service.send_move(
        args.unit,
        args.x,
        args.z,
        run=not args.walk,
        angle=args.angle,
        width=args.width,
        speed=speed,
        plan=shown,
    )
    pace = "running" if order.run else "walking"
    facing = ""
    if order.angle is not None and order.width is not None:
        facing = f", facing {order.angle} deg, line {order.width} m"
    _say(
        f"Sent order {order.seq}: unit {order.unit} -> ({order.x}, {order.z}), {pace}{facing}. "
        "Lua picks it up within 3 s.",
        plan,
    )


if __name__ == "__main__":
    main()
