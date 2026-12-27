# /// script
# requires-python = ">=3.15"
# dependencies = []
# ///
"""Drive the dev app for an agent's checks: `uv run scripts/devapp.py <command>`.

The dev app is `just dev`: port 3000, data in `./data`. Every command signs in by itself, as `admin` or as the user
named with `--as`: in the dev app the password of a user is their username. An empty database first gets the admin
and the agents `claude` and `codex`, open to the admin. For a dev app on another port, such as the one of a git
worktree, name the port in `DEVAPP_PORT`.
"""

import argparse
import http.client
import http.server
import inspect
import json
import os
import secrets
import select
import signal
import sqlite3
import sys
import tempfile
import threading
import time
import tomllib
import uuid
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, override
from urllib.parse import urlsplit

HOST, PORT = "127.0.0.1", int(os.environ.get("DEVAPP_PORT", "3000"))
CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"


@dataclass(frozen=True)
class Reply:
    """What the app answered to one request."""

    status: int
    headers: dict[str, str]  # names in lower case
    body: str

    @property
    def cookie(self) -> str:
        """The `Cookie` header of the session a sign-in opened."""
        return self.headers["set-cookie"].split(";")[0]


def request(method: str, path: str, cookie: str | None, fields: Sequence[tuple[str, str]] = ()) -> Reply:
    """Send one request; a POST carries *fields* as a multipart form, which the app reads like any form."""
    headers = {}
    if cookie:
        headers["Cookie"] = cookie
    body = None
    if method == "POST":
        boundary = secrets.token_hex(16)
        parts = [f'name="{name}"\r\n\r\n'.encode() + value.encode() for name, value in fields]
        body = b"".join(f"--{boundary}\r\nContent-Disposition: form-data; ".encode() + part + b"\r\n" for part in parts)
        body += f"--{boundary}--\r\n".encode()
        headers["Content-Type"] = f"multipart/form-data; boundary={boundary}"
        headers["Origin"] = f"http://{HOST}:{PORT}"  # the app takes a write only from a page of its own
    return send(method, path, headers, body)


def upload(project_dirname: str, cookie: str, files: Sequence[Path]) -> str:
    """Send *files* in parts, as the form of a chat does before its message, and return the field `upload` that names them."""
    upload_id = uuid.uuid4()
    headers = {"Cookie": cookie, "Origin": f"http://{HOST}:{PORT}", "Content-Type": "application/octet-stream"}
    for file_number, path in enumerate(files, 1):
        with path.open("rb") as file:
            offset = 0
            # An empty file has one part too, an empty one.
            while (part := file.read(8 * 1024 * 1024)) or offset == 0:
                url = f"/projects/{project_dirname}/uploads/{upload_id}/files/{file_number}?offset={offset}"
                reply = send("POST", url, headers, part)
                if reply.status != 204:
                    sys.exit(f"{path}: {reply.status} {reply.body}")
                offset += len(part)
                if not part:
                    break
    return json.dumps({"upload_id": str(upload_id), "files": [{"name": f.name, "size": f.stat().st_size} for f in files]})


def send(method: str, path: str, headers: dict[str, str], body: bytes | None) -> Reply:
    """Send one request as it is given; the script ends when the dev app does not answer."""
    connection = http.client.HTTPConnection(HOST, PORT)
    try:
        connection.request(method, path, body=body, headers=headers)
        response = connection.getresponse()
        return Reply(response.status, {k.lower(): v for k, v in response.getheaders()}, response.read().decode(errors="replace"))
    except OSError as e:
        sys.exit(f"cannot reach the dev app at http://{HOST}:{PORT}: {e}")
    finally:
        connection.close()


def login(user: str) -> str:
    """The `Cookie` header of a fresh sign-in of *user*; an empty database first gets the admin and agents open to them."""
    account = [("username", user), ("password", user)]
    reply = request("POST", "/login", None, account)
    # The dev database is deleted with every change of the schema, so the script sets up an empty one itself.
    if reply.status != 303 and request("GET", "/login", None).headers.get("location") == "/setup":
        admin = request("POST", "/setup", None, [("username", "admin"), ("password", "admin")])
        for kind in ("claude", "codex"):
            created = request("POST", "/admin/agents", admin.cookie, [("kind", f"{kind}-cli"), ("name", kind)])
            # A new agent is open to nobody. The answer leads to the page of the agent.
            request("POST", f"{created.headers['location']}/access", admin.cookie, [("admin", "on")])
        sys.stderr.write("the database was empty: created the admin and the agents claude and codex, open to the admin\n")
        reply = request("POST", "/login", None, account)
    if reply.status != 303:
        sys.exit(f"sign-in of {user} failed with {reply.status}: {reply.body}")
    return reply.cookie


def get(args: argparse.Namespace) -> None:
    """Print the HTML of a page, to pipe to rg; any status but 200 ends with exit code 1."""
    reply = request("GET", args.path, login(args.user))
    sys.stdout.write(reply.body)
    if reply.status != 200:
        sys.exit(f"\n{reply.status} {reply.headers.get('location', '')}")


def post(args: argparse.Namespace) -> None:
    """Send a form and print the status, the redirect and the body.

    A 303 with a redirect is a success, and so is the 200 of a sent message, with the messages of its chat as the
    body. The first message of a new chat gives a 200 with the page of the chat it made as the redirect. A 4xx prints
    the app's reason and ends with exit code 1. The files of --file go in parts before the form, which names them:
    for a path in a project that sends a message or a proposal.
    """
    fields = [pair.split("=", 1) for pair in args.field]
    if any(len(pair) != 2 for pair in fields):
        sys.exit("every field is key=value")
    cookie = login(args.user)
    if args.file:
        fields.append(["upload", upload(args.path.split("/")[2], cookie, args.file)])
    reply = request("POST", args.path, cookie, fields)
    # A form that htmx posts names the page it leads to in `HX-Redirect`.
    redirect = reply.headers.get("location") or reply.headers.get("hx-redirect", "")
    sys.stdout.write(f"{reply.status} {redirect}\n{reply.body}")
    if reply.status >= 400:
        sys.exit(1)


def wait(args: argparse.Namespace) -> None:
    """Wait until no agent writes in a chat, or in the side chat of --side-chat, then print the last answer to the user.

    The answers to what its agent asked other agents come under it. Exit code 1: an agent still writes after the
    timeout.
    """
    path = Path(__file__).resolve().parent.parent / "data" / "aiwe.db"
    if not path.is_file():
        sys.exit(f"no database at {path}")
    db = sqlite3.connect(f"{path.as_uri()}?mode=ro", uri=True)
    db.row_factory = sqlite3.Row
    deadline = time.monotonic() + args.timeout
    chat_key: tuple[object, ...] = (args.project_dirname, args.chat_number)
    writing = "SELECT 1 FROM messages WHERE project_dirname = ? AND chat_number = ? AND kind = 'answer' AND finished_at IS NULL"
    if args.side_chat is not None:
        chat_key = (*chat_key, args.side_chat)
        writing = (
            "SELECT 1 FROM side_messages"
            " WHERE project_dirname = ? AND chat_number = ? AND side_chat_number = ? AND finished_at IS NULL"
        )
    while db.execute(writing, chat_key).fetchall():
        if time.monotonic() > deadline:
            sys.exit(f"an agent still writes after {args.timeout:g} s: run wait again")
        time.sleep(1)
    if args.side_chat is not None:
        side_last = """
            SELECT side_message_number, model, effort, answer, error FROM side_messages
            WHERE project_dirname = ? AND chat_number = ? AND side_chat_number = ?
            ORDER BY side_message_number DESC LIMIT ?
        """
        side_messages = db.execute(side_last, (*chat_key, args.last)).fetchall()
        if not side_messages:
            sys.exit(f"no side chat {args.side_chat} in chat {args.chat_number} of {args.project_dirname}")
        for row in reversed(side_messages):
            status = "done" if row["error"] is None else f"failed: {row['error']}"
            sys.stdout.write(
                f"== answer to side message {row['side_message_number']} ({row['model']}, {row['effort']}): {status}\n"
            )
            sys.stdout.write(f"{row['answer'] or ''}\n")
        return
    last = """
        SELECT message_number FROM messages
        WHERE project_dirname = ? AND chat_number = ? AND reply_to_message_number IS NOT NULL
        ORDER BY message_number DESC LIMIT ?
    """
    answer_numbers = [row["message_number"] for row in db.execute(last, (*chat_key, args.last))]
    if not answer_numbers:
        sys.exit(f"no answer in chat {args.chat_number} of {args.project_dirname}")
    # An answer to the user, then the answers to what its agent asked other agents.
    with_talk = """
        SELECT message_number, agent_name, model, effort, text, error, question, reply_to_message_number
        FROM messages
        WHERE project_dirname = ? AND chat_number = ? AND (message_number = ? OR asked_by_message_number = ?)
        ORDER BY message_number
    """
    for answer_number in reversed(answer_numbers):
        for row in db.execute(with_talk, (*chat_key, answer_number, answer_number)):
            to = f"to the agent of answer {answer_number}"
            if row["question"] is None:
                to = f"to message {row['reply_to_message_number']}"
            status = "done" if row["error"] is None else f"failed: {row['error']}"
            name, used = row["agent_name"], f"{row['model']}, {row['effort']}"
            sys.stdout.write(f"== answer {row['message_number']} of {name} ({used}) {to}: {status}\n")
            if row["question"] is not None:
                sys.stdout.write(f"question: {row['question']}\n")
            sys.stdout.write(f"{row['text'] or ''}\n")


class ToolHandler(http.server.BaseHTTPRequestHandler):
    """The MCP server of a taskwe with one tool, `save_draft`: it prints each call of the tool and stores nothing."""

    user_token = secrets.token_urlsafe()  # what the agent must send; each run of the script has its own

    @override
    def log_message(self, format: str, *args: object) -> None:
        """Keep the requests out of the output of the script."""

    def do_POST(self) -> None:
        """Answer one message of MCP: a request gets its result as JSON, and a notification a 202."""
        message = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        if self.headers["Authorization"] != f"Bearer {self.user_token}":
            self._reply(401, {})
            return
        result: dict[str, object]
        match message:
            case {"id": _, "method": "initialize", "params": {"protocolVersion": version}}:
                server = {"name": "taskwe", "version": "0"}
                result = {"protocolVersion": version, "capabilities": {"tools": {}}, "serverInfo": server}
            case {"id": _, "method": "tools/list"}:
                fields = {"title": {"type": "string"}, "due": {"type": "string", "description": "a date, YYYY-MM-DD"}}
                schema = {"type": "object", "properties": fields, "required": ["title"]}
                result = {"tools": [{"name": "save_draft", "description": "Save a draft of a new task", "inputSchema": schema}]}
            case {"id": _, "method": "tools/call", "params": {"name": str(name), "arguments": arguments}}:
                sys.stdout.write(f"tool {name}: {json.dumps(arguments, ensure_ascii=False)}\n")
                result = {"content": [{"type": "text", "text": "saved"}]}
            case {"id": request_id}:
                self._reply(200, {"jsonrpc": "2.0", "id": request_id, "error": {"code": -32601, "message": "no such method"}})
                return
            case _:
                self._reply(202, None)
                return
        self._reply(200, {"jsonrpc": "2.0", "id": message["id"], "result": result})

    def _reply(self, status: int, answer: dict[str, object] | None) -> None:
        """Send *status* with *answer* as JSON, or with no body for None."""
        body = b"" if answer is None else json.dumps(answer).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def taskwe(args: argparse.Namespace) -> None:
    """Play taskwe: send a message of the user to their agent, give it one tool, and print its calls and the answer.

    The tool is save_draft, with a title and a date. The user is the one of --as. The admin first sets their agent on
    /admin/taskwe. The address and the token come from the table `taskwe` of data/config.toml: write there a free port
    of 127.0.0.1, where the tool then is while the command runs, and any token. Exit code 1: the chat is closed to the
    user, or the answer failed.
    """
    path = Path(__file__).resolve().parent.parent / "data" / "config.toml"
    config = tomllib.loads(path.read_text()).get("taskwe") if path.is_file() else None
    if config is None:
        sys.exit(f"no table `taskwe` in {path}")
    address = urlsplit(config["url"])
    server = http.server.ThreadingHTTPServer((address.hostname or HOST, address.port or 80), ToolHandler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    headers = {"Authorization": f"Bearer {config['token']}", "Content-Type": "application/json"}

    def call(method: str, path: str, body: dict[str, str] | None = None) -> Any:  # noqa: ANN401 -- the JSON of any answer
        data = None if body is None else json.dumps(body).encode()
        reply = send(method, f"/api/taskwe/users/{args.user}{path}", headers, data)
        if reply.status >= 400:
            sys.exit(f"{reply.status} {reply.body}")
        return json.loads(reply.body)

    if not call("GET", "")["chat_open"]:
        sys.exit(f"the chat is closed to {args.user}: set their agent on /admin/taskwe")
    instructions = "You help a user of a task manager. When they tell of something to do, save a draft of it as a task."
    started = time.monotonic()
    call("POST", "/answer", {"user_token": ToolHandler.user_token, "instructions": instructions, "prompt": args.text})
    stopped = False
    while (answer := call("GET", "/answer"))["status"] == "writing":
        if args.stop is not None and not stopped and time.monotonic() - started > args.stop:
            call("POST", "/answer/stop")
            stopped = True
        time.sleep(0.2)
    sys.stdout.write(f"{answer['status']} in {time.monotonic() - started:.1f} s: {answer['text'] or answer['error']}\n")
    if answer["status"] != "done":
        sys.exit(1)


class Chrome:
    """A headless Chrome with one tab, driven by the DevTools protocol over a pipe; it ends with `close`."""

    def __init__(self, profile: str, timeout: float) -> None:
        self._deadline = time.monotonic() + timeout
        # Chrome reads its commands on fd 3 and answers on fd 4. `to_chrome` is made first and so has the lowest
        # number: the first dup2 cannot land on `from_chrome`.
        to_chrome, out = os.pipe()
        self._in, from_chrome = os.pipe()
        # A dup2 of an fd onto itself may leave it closed on exec.
        os.set_inheritable(to_chrome, True)
        os.set_inheritable(from_chrome, True)
        argv = [CHROME, "--headless=new", "--remote-debugging-pipe", f"--user-data-dir={profile}", "--no-first-run"]
        actions = [
            (os.POSIX_SPAWN_DUP2, to_chrome, 3),
            (os.POSIX_SPAWN_DUP2, from_chrome, 4),
            (os.POSIX_SPAWN_OPEN, 1, os.devnull, os.O_WRONLY, 0),
            (os.POSIX_SPAWN_DUP2, 1, 2),
        ]
        self._pid = os.posix_spawn(CHROME, argv, os.environ, file_actions=actions)
        os.close(to_chrome)
        os.close(from_chrome)
        self._out = os.fdopen(out, "wb")
        self._buffer = b""
        self._seq = 0
        self._session: str | None = None
        self._events: list[str] = []  # the events that came since the last command was sent
        target = self.call("Target.createTarget", url="about:blank")["targetId"]
        self._session = self.call("Target.attachToTarget", targetId=target, flatten=True)["sessionId"]

    def call(self, method: str, **params: object) -> dict[str, Any]:
        """Send a DevTools command to the tab and return its result; an error from Chrome ends the script."""
        self._seq += 1
        self._events = []
        command = {"id": self._seq, "method": method, "params": params}
        if self._session is not None:
            command["sessionId"] = self._session
        self._out.write(json.dumps(command).encode() + b"\0")
        self._out.flush()
        while True:
            message = self._read()
            if message.get("id") == self._seq:
                if "error" in message:
                    sys.exit(f"{method}: {message['error']}")
                result: dict[str, Any] = message["result"]
                return result

    def wait(self, event: str) -> None:
        """Return once *event* has come after the last command."""
        while event not in self._events:
            self._read()

    def close(self) -> None:
        """Kill Chrome and wait until it is gone, so that its profile folder can be deleted."""
        os.kill(self._pid, signal.SIGTERM)
        os.waitpid(self._pid, 0)

    def _read(self) -> dict[str, Any]:
        """The next message of Chrome; an error of the page goes to stderr on the way."""
        while b"\0" not in self._buffer:
            if not select.select([self._in], [], [], max(0.0, self._deadline - time.monotonic()))[0]:
                sys.exit("the time is up: the page did not load, or the expression did not end")
            chunk = os.read(self._in, 1 << 16)
            if not chunk:
                sys.exit("Chrome exited")
            self._buffer += chunk
        line, _, self._buffer = self._buffer.partition(b"\0")
        message: dict[str, Any] = json.loads(line)
        params = message.get("params", {})
        match message.get("method"):
            case None:
                return message
            case "Runtime.exceptionThrown":
                sys.stderr.write(f"page error: {_thrown(params['exceptionDetails'])}\n")
            case "Runtime.consoleAPICalled" if params["type"] == "error":
                texts = [str(arg.get("value", arg.get("description"))) for arg in params["args"]]
                sys.stderr.write(f"console.error: {' '.join(texts)}\n")
            # The app has no favicon, and Chrome asks for one with the first page.
            case "Log.entryAdded" if params["entry"]["level"] == "error" and "/favicon.ico" not in params["entry"].get("url", ""):
                sys.stderr.write(f"page error: {params['entry']['text']} {params['entry'].get('url', '')}\n")
        self._events.append(message["method"])
        return message


def _thrown(details: dict[str, Any]) -> str:
    """What the `exceptionDetails` of Chrome say was thrown."""
    description: str = details.get("exception", {}).get("description", details["text"])
    return description


def js(args: argparse.Namespace) -> None:
    """Open each page in headless Chrome and print what its expression gives, as JSON.

    The pairs of a path and an expression run one after another in the same tab, so what one left in the
    browser is there for the next. The errors of the page go to stderr. A promise is awaited, so an async
    function can click, wait and read:
      (async () => { ...; await new Promise(r => setTimeout(r, 2000)); return x })()
    """
    if len(args.step) % 2:
        sys.exit("every path needs an expression")
    if not Path(CHROME).is_file():
        sys.exit(f"no Chrome at {CHROME}")
    name, _, value = login(args.user).partition("=")
    # Chrome may still write to its profile for a moment after it is gone.
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as profile:
        chrome = Chrome(profile, args.timeout)
        try:
            chrome.call("Network.setCookie", name=name, value=value, url=f"http://{HOST}:{PORT}", httpOnly=True)
            for domain in ("Page", "Runtime", "Log"):
                chrome.call(f"{domain}.enable")
            for path, expression in zip(args.step[::2], args.step[1::2], strict=True):
                navigation = chrome.call("Page.navigate", url=f"http://{HOST}:{PORT}{path}")
                if "errorText" in navigation:
                    sys.exit(f"{path}: {navigation['errorText']}")
                chrome.wait("Page.loadEventFired")
                result = chrome.call("Runtime.evaluate", expression=expression, returnByValue=True, awaitPromise=True)
                if "exceptionDetails" in result:
                    sys.exit(f"the expression threw: {_thrown(result['exceptionDetails'])}")
                sys.stdout.write(json.dumps(result["result"].get("value"), ensure_ascii=False, indent=2) + "\n")
        finally:
            chrome.close()


def main() -> None:
    """Parse the command line and run the command it names."""
    parser = argparse.ArgumentParser(description=(__doc__ or "").split("\n\n")[1])
    parser.add_argument(
        "--as",
        dest="user",
        default="admin",
        metavar="USER",
        help="sign in as this user, not admin; add one first: post /admin/users username=bob password=bob can_create_projects=on",
    )
    commands = parser.add_subparsers(dest="command", required=True)

    def command(handler: Callable[[argparse.Namespace], None]) -> argparse.ArgumentParser:
        doc = inspect.cleandoc(handler.__doc__ or "")
        raw = argparse.RawDescriptionHelpFormatter  # keeps the line breaks of the docstring
        p = commands.add_parser(handler.__name__, help=doc.split("\n")[0], description=doc, formatter_class=raw)
        p.set_defaults(run=handler)
        return p

    p = command(get)
    p.add_argument("path", help="a path of the app, such as /projects/agent-x/chats/1")
    p = command(post)
    p.add_argument("path")
    p.add_argument("field", nargs="*", help="key=value, as the page's form would send it")
    p.add_argument("--file", action="append", default=[], type=Path, metavar="PATH", help="a file to send with it; may repeat")
    p = command(wait)
    p.add_argument("project_dirname")
    p.add_argument("chat_number", type=int)
    p.add_argument("--timeout", type=float, default=60, help="seconds, default 60")
    p.add_argument("--side-chat", type=int, metavar="N", help="the side chat of the chat with this number")
    p.add_argument("--last", type=int, default=1, metavar="N", help="print the last N answers to the user, default 1")
    p = command(taskwe)
    p.add_argument("text", help="the message of the user")
    p.add_argument("--stop", type=float, metavar="SECONDS", help="stop the agent this long after the message")
    p = command(js)
    p.add_argument("step", nargs="+", metavar="PATH EXPRESSION")
    p.add_argument("--timeout", type=float, default=30, help="seconds for all the steps, default 30")
    args = parser.parse_args()
    args.run(args)


if __name__ == "__main__":
    main()
