"""Wait for the next battle request and send orders. No API calls."""

import argparse
import sys
from pathlib import Path

from tw_general.clients.claude_cli import ClaudeCliClient
from tw_general.controllers.bridge import default_commander_dir
from tw_general.models.wing import WING_NAME_ERROR, is_wing_name
from tw_general.repositories.commander_files import CommanderFiles
from tw_general.repositories.playbook import (
    PlaybookRepository,
    packaged_playbook,
    packaged_wing_playbook,
)
from tw_general.services.commander_auto import DEFAULT_EVERY_S, DEFAULT_MODEL, CommanderAuto
from tw_general.services.commander_tool import CommanderTool


def _parser() -> argparse.ArgumentParser:
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument(
        "--commander-dir",
        default=None,
        help="Folder the bridge writes requests to. Defaults to runs/commander.",
    )
    common.add_argument(
        "--wing",
        default=None,
        help="Talk to this wing's folder. Omit to talk to the general.",
    )
    parser = argparse.ArgumentParser(
        description="Command a battle from a live session. Does not call an API.",
    )
    commands = parser.add_subparsers(dest="command", required=True)

    wait = commands.add_parser("wait", parents=[common], help="Print the next request.")
    wait.add_argument(
        "--timeout",
        type=float,
        default=120,
        help="Seconds to wait for a new request. Default 120.",
    )

    send = commands.add_parser("send", parents=[common], help="Write a decision for the bridge.")
    send.add_argument("decision", nargs="?", help="Decision JSON: request_id, plan, orders.")
    send.add_argument("--file", help="Read the decision JSON from this file.")
    send.add_argument(
        "--request",
        type=int,
        default=None,
        help="Request id. Defaults to the id in the JSON, or the last request wait printed.",
    )

    commands.add_parser("menu", parents=[common], help="Print the orders the general can give.")
    commands.add_parser("playbook", parents=[common], help="Print the tactics playbook.")
    commands.add_parser(
        "status",
        parents=[common],
        help="Say whether the bridge is writing requests.",
    )
    auto = commands.add_parser(
        "auto",
        parents=[common],
        help="Decide each request with one short Claude call.",
    )
    auto.add_argument(
        "--model",
        default=DEFAULT_MODEL,
        help="Claude model alias. Default sonnet.",
    )
    auto.add_argument(
        "--every",
        type=float,
        default=DEFAULT_EVERY_S,
        help="Seconds to wait between decisions. Default 20.",
    )
    return parser


def _folder(folder: str | None, wing: str | None) -> Path:
    path = Path(folder) if folder else default_commander_dir()
    if wing is not None:
        if not is_wing_name(wing):
            print(WING_NAME_ERROR)
            raise SystemExit(2)
        path = path / wing
    return path


def _tool(folder: str | None, wing: str | None) -> CommanderTool:
    path = _folder(folder, wing)
    book = packaged_wing_playbook() if wing is not None else packaged_playbook()
    return CommanderTool(
        CommanderFiles(path),
        PlaybookRepository(book),
        wing=wing,
    )


def _claude_client() -> ClaudeCliClient:
    return ClaudeCliClient()


def _decision_text(args: argparse.Namespace) -> str:
    if args.file and args.decision:
        print("Pass the decision as JSON or --file, not both.")
        raise SystemExit(2)
    if args.file:
        path = Path(args.file)
        try:
            return path.read_text(encoding="utf-8")
        except OSError as exc:
            detail = exc.strerror or "could not read the file"
            print(f"could not read {path}: {detail}")
            raise SystemExit(2) from exc
    if not args.decision:
        print("Pass the decision as JSON, or use --file.")
        raise SystemExit(2)
    return str(args.decision)


def main(argv: list[str] | None = None) -> None:
    args = _parser().parse_args(argv)
    tool = _tool(args.commander_dir, args.wing)
    if args.command == "wait":
        code, text = tool.wait(args.timeout)
    elif args.command == "send":
        code, text = tool.send(_decision_text(args), args.request)
    elif args.command == "menu":
        code, text = 0, tool.menu()
    elif args.command == "playbook":
        code, text = 0, tool.playbook()
    elif args.command == "status":
        code, text = 0, tool.status()
    elif args.command == "auto":
        path = _folder(args.commander_dir, args.wing)
        loop = CommanderAuto(
            tool,
            CommanderFiles(path),
            _claude_client(),
            model=args.model,
            every_s=args.every,
            log=lambda line: sys.stdout.write(line if line.endswith("\n") else line + "\n"),
        )
        raise SystemExit(loop.run())
    else:
        print(f"unknown command: {args.command}")
        raise SystemExit(2)
    if not text.endswith("\n"):
        text += "\n"
    sys.stdout.write(text)
    raise SystemExit(code)


if __name__ == "__main__":
    main()
