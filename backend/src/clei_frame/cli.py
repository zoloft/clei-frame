"""``clei-framectl``: the control CLI.

Every command is one request to the running daemon over its local socket, so
the CLI never opens the database or the panel itself. If the daemon is not
running, it says so instead of half-doing something.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path

from clei_frame import __version__
from clei_frame.control import CommandError, request


def build_parser() -> argparse.ArgumentParser:
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument(
        "--socket",
        default="/run/clei-frame/api.sock",
        help="daemon control socket (default: /run/clei-frame/api.sock)",
    )

    parser = argparse.ArgumentParser(prog="clei-framectl", description="Control a Clei Frame")
    parser.add_argument("--version", action="version", version=f"clei-framectl {__version__}")
    parser.add_argument("--socket", default="/run/clei-frame/api.sock", help=argparse.SUPPRESS)
    parser.add_argument("--json", action="store_true", help="print the raw reply")

    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("status", help="what the frame is doing")

    photos = commands.add_parser("photos", help="the library").add_subparsers(
        dest="photos_command", required=True
    )
    photos.add_parser("list", help="list photos")
    add = photos.add_parser("add", help="add a photo")
    add.add_argument("path", type=Path)
    add.add_argument("--title", default="")
    remove = photos.add_parser("delete", help="remove a photo")
    remove.add_argument("id")
    photos.add_parser("current", help="show the current photo again")

    display = commands.add_parser("display", help="what the panel shows").add_subparsers(
        dest="display_command", required=True
    )
    show = display.add_parser("show", help="show one photo")
    show.add_argument("id")
    display.add_parser("next", help="next photo")
    display.add_parser("previous", help="previous photo")
    display.add_parser("test-pattern", help="draw colour bars")

    pairing = commands.add_parser("pairing", help="pairing with a device").add_subparsers(
        dest="pairing_command", required=True
    )
    pairing.add_parser("start", help="open a window and show the code on the panel")

    power = commands.add_parser("power", help="the power board").add_subparsers(
        dest="power_command", required=True
    )
    power.add_parser("status", help="what the Witty Pi reports")

    screen = commands.add_parser("screen", help="draw a status screen").add_subparsers(
        dest="screen_command", required=True
    )
    ready = screen.add_parser("ready", help="the ready dialogue")
    ready.add_argument("--detail", default="")
    info = screen.add_parser("info", help="a panel of facts")
    info.add_argument("--title", default="Frame")
    info.add_argument("line", nargs="*")

    return parser


def to_request(args: argparse.Namespace) -> tuple[str, dict]:
    """Translate parsed arguments into one command for the daemon."""
    if args.command == "status":
        return "status", {}
    if args.command == "pairing" and args.pairing_command == "start":
        return "pairing.start", {}
    if args.command == "power" and args.power_command == "status":
        return "power.status", {}
    if args.command == "photos":
        if args.photos_command == "list":
            return "photos.list", {}
        if args.photos_command == "add":
            return "photos.add", {"path": str(args.path.resolve()), "title": args.title}
        if args.photos_command == "delete":
            return "photos.delete", {"id": args.id}
        if args.photos_command == "current":
            return "display.current", {}
    if args.command == "display":
        if args.display_command == "show":
            return "display.show", {"id": args.id}
        if args.display_command == "next":
            return "display.next", {}
        if args.display_command == "previous":
            return "display.previous", {}
        if args.display_command == "test-pattern":
            return "screen", {"kind": "test"}
    if args.command == "screen":
        if args.screen_command == "ready":
            return "screen", {"kind": "ready", "detail": args.detail}
        if args.screen_command == "info":
            return "screen", {"kind": "info", "title": args.title, "lines": args.line}
    raise SystemExit(f"unsupported command: {args.command}")


def format_status(result: dict) -> str:
    identity = result["identity"]
    photos = result["photos"]
    display = result["display"]
    power = result["power"]
    current = photos["current"]

    lines = [
        f"frame       {identity['name'] or identity['hostname']} ({identity['short_id']})",
        f"hostname    {identity['hostname']}.local",
        f"version     {result['version']}",
        f"panel       {display['size'][0]}x{display['size'][1]}, {display['speed']} refresh"
        + (", busy" if display["busy"] else ""),
        f"photos      {photos['count']} ({photos['bytes'] // 1024} KiB)",
        f"showing     {current['title'] if current else 'nothing'}",
        "power off   "
        + (
            f"after {power['idle_seconds']}s idle"
            if power["managed"] and power["idle_seconds"]
            else "never"
        ),
    ]
    if display["last_error"]:
        lines.append(f"last error  {display['last_error']}")
    return "\n".join(lines)


async def send(socket_path: str, command: str, args: dict, *, raw: bool) -> int:
    try:
        result = await request(Path(socket_path), command, **args)
    except (CommandError, FileNotFoundError, ConnectionError) as error:
        print(f"clei-framectl: {error}", file=sys.stderr)
        if isinstance(error, (FileNotFoundError, ConnectionError)):
            print("is the daemon running? try: sudo systemctl status clei-frame", file=sys.stderr)
        return 1

    if raw:
        print(json.dumps(result, indent=2))
    elif command == "status":
        print(format_status(result))
    elif command == "pairing.start":
        print(f"pairing code {result['code']} (shown on the panel, {result['expires_in']}s)")
    elif command == "power.status":
        board = result.get("board")
        print(f"manage power  {'yes' if result['manage_power'] else 'no'}")
        print(f"idle timeout  {result['idle_seconds']}s")
        print(f"send SYS_UP   {'yes' if result['send_sysup'] else 'no (reroute first)'}")
        if board:
            low = board["low_voltage"]
            firmware = f"0x{board['firmware_id']:02x} rev {board['firmware_revision']}"
            print(f"witty pi      firmware {firmware}, input {board['input_voltage']:.2f} V")
            print(
                f"cut delay     {board['cut_delay']:.0f}s, low voltage "
                + ("disabled" if low is None else f"{low:.1f} V")
            )
            print(f"last wake     {board['action_reason']}")
        else:
            print("witty pi      not present")
        if result.get("error"):
            print(f"error         {result['error']}")
    elif command == "photos.list":
        for photo in result["photos"]:
            print(f"{photo['id']}  {photo['title']}")
    elif result.get("shown"):
        print(f"showing {result['shown']['title']}")
    elif "photo" in result:
        verb = "added" if result["created"] else "already present"
        print(f"{verb}: {result['photo']['id']}  {result['photo']['title']}")
    elif "deleted" in result:
        print(f"deleted {result['deleted']}")
    elif "screen" in result:
        print(f"drew the {result['screen']} screen")
    else:
        print(json.dumps(result, indent=2))
    return 0


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    command, payload = to_request(args)
    return asyncio.run(send(args.socket, command, payload, raw=args.json))


if __name__ == "__main__":
    sys.exit(main())
