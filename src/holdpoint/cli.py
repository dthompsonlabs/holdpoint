"""Command line: start the app and open it in a browser."""

from __future__ import annotations

import argparse
import json
import socket
import sys
import threading
import webbrowser

import uvicorn
from pydantic import ValidationError

from holdpoint import __version__
from holdpoint.app import create_app
from holdpoint.config import Settings
from holdpoint.measure import measure
from holdpoint.server import STATIC


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="holdpoint", description="AI workflows that stop and wait for a person before they act."
    )
    parser.add_argument("--version", action="version", version=f"Holdpoint {__version__}")
    parser.add_argument("--port", type=int, default=4201, help="port to use (default: 4201)")
    parser.add_argument(
        "--host", default="127.0.0.1", choices=["127.0.0.1", "0.0.0.0"],  # noqa: S104  # nosec B104
        help="0.0.0.0 is for containers only; the app has no sign-in",
    )  # fmt: skip
    parser.add_argument("--no-browser", action="store_true", help="do not open a browser window")
    commands = parser.add_subparsers(dest="command")
    test = commands.add_parser("measure", help="run the 36 labeled cases on a model on this computer")
    test.add_argument("--place", choices=["lmstudio", "ollama"], default="lmstudio")
    test.add_argument("--model", required=True)
    return parser


def load_settings() -> Settings:
    try:
        return Settings()
    except ValidationError as error:
        for item in error.errors(include_input=False, include_url=False):
            print(f"Setting HOLDPOINT_{str(item['loc'][0]).upper()}: {item['msg']}", file=sys.stderr)
        raise SystemExit(2) from None


def _port_in_use(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.settimeout(0.5)
        return probe.connect_ex(("127.0.0.1", port)) == 0


def serve(args: argparse.Namespace, settings: Settings) -> None:
    url = f"http://127.0.0.1:{args.port}"
    if _port_in_use(args.port):
        print(f"Port {args.port} is in use. Holdpoint may already be open at {url}", file=sys.stderr)
        raise SystemExit(1)
    if not (STATIC / "index.html").is_file():
        print("The interface has not been built. Run: pnpm --dir web build", file=sys.stderr)
        raise SystemExit(1)
    print(f"Holdpoint {__version__} is running at {url}\nPress Ctrl+C to stop.")
    if not args.no_browser:
        timer = threading.Timer(1.2, webbrowser.open, [url])
        timer.daemon = True
        timer.start()
    uvicorn.run(create_app(settings), host=args.host, port=args.port, log_level="warning", server_header=False)


def main(argv: list[str] | None = None) -> None:
    args = _parser().parse_args(argv)
    settings = load_settings()
    if args.command == "measure":
        print(json.dumps(measure(settings, args.place, args.model), indent=2))
        return
    serve(args, settings)
