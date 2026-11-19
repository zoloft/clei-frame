"""``clei-framectl``: the control CLI.

It talks to the running daemon over a local socket; until that socket exists
(task M2-13) most subcommands report that the backend is unreachable.
"""

from __future__ import annotations

import argparse
import sys

from clei_frame import __version__


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="clei-framectl", description="Control a Clei Frame")
    parser.add_argument("--version", action="version", version=f"clei-framectl {__version__}")
    parser.add_argument(
        "--socket",
        default="/run/clei-frame/api.sock",
        help="daemon control socket (default: /run/clei-frame/api.sock)",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)
    subparsers.add_parser("status", help="show what the frame is doing")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)

    if args.command == "status":
        print(f"backend not reachable on {args.socket}")
        print("the control socket arrives with task M2-13; the daemon currently")
        print("only holds the service lifetime")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
