"""The `aiwe` command line. The docstring of each command's function is its `--help`: write it for that reader."""

import argparse
import getpass
import inspect
import signal
import sys
from collections.abc import Callable
from importlib.metadata import version
from pathlib import Path

import uvicorn

from aiwe.agent_commands import ask, title
from aiwe.config import Config
from aiwe.core.api import Api
from aiwe.core.core import Core
from aiwe.core.errors import AiweError
from aiwe.daemon import start, stop
from aiwe.web.app import create_app


def main() -> None:
    """Parse the command line of `aiwe` and run the command it names."""
    parser = argparse.ArgumentParser(prog="aiwe", description="Work on long-lived projects with AI agents.")
    parser.add_argument("--version", action="version", version=f"%(prog)s {version('aiwe')}")
    data_dir = argparse.ArgumentParser(add_help=False)
    data_dir.add_argument("--data-dir", type=Path, default=Path.home() / "aiwe", help="data root (default: ~/aiwe)")
    port = argparse.ArgumentParser(add_help=False)
    port.add_argument("--port", type=int, default=7788, help="port on 127.0.0.1 (default: 7788)")
    commands = parser.add_subparsers(dest="command", required=True)

    def command(handler: Callable[..., object], *parents: argparse.ArgumentParser) -> argparse.ArgumentParser:
        doc = inspect.cleandoc(handler.__doc__ or "")
        return commands.add_parser(handler.__name__, parents=parents, help=doc.split("\n")[0], description=doc)

    command(serve, port, data_dir)
    command(start, port, data_dir)
    command(stop, data_dir)
    command(password, data_dir).add_argument("username", help="the username of the user")
    asking = command(ask)
    asking.add_argument("agent", help="the name of the agent to ask")
    asking.add_argument("text", help="the question; - reads it from the standard input")
    command(title).add_argument("text", help="the title: a few words")
    args = parser.parse_args()
    if args.command == "serve":
        serve(args.port, args.data_dir)
    elif args.command == "start":
        start(args.port, args.data_dir)
    elif args.command == "stop":
        stop(args.data_dir)
    elif args.command == "password":
        password(args.data_dir, args.username)
    elif args.command == "ask":
        sys.exit(ask(args.agent, sys.stdin.read() if args.text == "-" else args.text))
    elif args.command == "title":
        sys.exit(title(args.text))


def serve(port: int, data_dir: Path) -> None:
    """Run the app in this terminal, until Ctrl+C."""
    try:
        config = Config.load(data_dir)
    except ValueError as e:
        sys.exit(str(e))
    core = Core(data_dir, f"http://127.0.0.1:{port}", config.voxo, config.taskwe)
    # After its own clean stop, uvicorn sends itself the SIGTERM it got. The default action would end the process
    # before `finally`, with the agents still running; an exit raised from a handler goes through it.
    signal.signal(signal.SIGTERM, lambda *_: sys.exit())
    try:
        core.start()
        # The timeout, in seconds: uvicorn waits for every open request before it ends, and the request of an
        # `aiwe ask` stays open while the asked agent writes. Without it a stop would wait for that agent.
        uvicorn.run(create_app(Api(core), port, config), host="127.0.0.1", port=port, timeout_graceful_shutdown=5)
    finally:
        core.stop()


def password(data_dir: Path, username: str) -> None:
    """Ask for a new password and set it for a user, with no sign-in: for an admin who forgot theirs.

    Ends every session of the user. Works while the app runs.
    """
    # Checked first: a Core built on a mistyped data dir would make an empty app there.
    if not (data_dir / "aiwe.db").exists():
        sys.exit(f"no aiwe data in {data_dir}")
    new_password = getpass.getpass(f"New password for {username}: ")
    if getpass.getpass("Again: ") != new_password:
        sys.exit("the passwords differ")
    try:
        Core(data_dir).services.user.set_password(username, new_password)
    except AiweError as e:
        sys.exit(str(e))
    sys.stdout.write(f"the password of {username} is set\n")


if __name__ == "__main__":
    main()
