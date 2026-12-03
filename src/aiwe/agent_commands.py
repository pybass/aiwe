"""`aiwe ask` and `aiwe title`: the thin clients an agent runs in its shell to act on the app.

The docstring of each command's function is its `--help`.
"""

import http.client
import json
import os
import sys
from urllib.parse import urlsplit


def ask(agent_name: str, text: str) -> int:
    """Ask another agent a question, wait for its answer and print it.

    Only the agent the user wrote to can ask, while it writes its answer. The app runs the asked agent; this command
    only talks to the app, which it finds by AIWE_URL and AIWE_TOKEN in the environment of the agent that runs it.
    Exit code 0: the answer is on stdout. 1: the asked agent failed: the reason is on stderr, and the part of the
    answer it finished on stdout. 2: the app refused the question or gave no answer: stderr says why.
    """
    reply = _post("/api/ask", {"agent_name": agent_name, "text": text})
    if reply is None:
        return 2
    status, body = reply
    if status != 200:
        sys.stderr.write(body + "\n")
        return 2
    try:
        answer = json.loads(body)
    except ValueError:
        answer = None
    match answer:
        case {"text": str() | None as answer_text, "error": str() | None as error}:
            if answer_text is not None:
                sys.stdout.write(answer_text + "\n")
            if error is not None:
                sys.stderr.write(f"{agent_name} failed: {error}\n")
                return 1
            return 0
        case _:
            sys.stderr.write(f"the app gave an answer `aiwe ask` cannot read: {body}\n")
            return 2


def title(text: str) -> int:
    """Give the chat a title, while it has none.

    Only the agent the user wrote to can name the chat, while it writes its answer, and only once: after that the
    user alone changes the title. This command only talks to the app, which it finds by AIWE_URL and AIWE_TOKEN in
    the environment of the agent that runs it. Exit code 0: the chat has the title. 2: the app refused the title or
    gave no answer: stderr says why.
    """
    reply = _post("/api/title", {"title": text})
    if reply is None:
        return 2
    status, body = reply
    if status != 204:
        sys.stderr.write(body + "\n")
        return 2
    sys.stdout.write("the chat has the title\n")
    return 0


def _post(path: str, payload: dict[str, str]) -> tuple[int, str] | None:
    """Post *payload* as JSON to *path* of the app, with the token of the agent; give the status and the body.

    None when the app was not asked or gave no answer: stderr then says why.
    """
    url = urlsplit(os.environ.get("AIWE_URL", ""))
    token = os.environ.get("AIWE_TOKEN")
    if url.hostname is None or not token:
        sys.stderr.write("only the agent the user wrote to can run this: AIWE_URL or AIWE_TOKEN is not set\n")
        return None
    # http.client, not urllib: it ignores HTTP_PROXY, which would send this local request elsewhere. No timeout: an
    # asked agent may write for many minutes.
    connection = http.client.HTTPConnection(url.hostname, url.port)
    headers = {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}
    try:
        connection.request("POST", path, body=json.dumps(payload), headers=headers)
        response = connection.getresponse()
        return response.status, response.read().decode(errors="replace")
    except (OSError, http.client.HTTPException) as e:
        sys.stderr.write(f"cannot reach the app at {url.geturl()}: {e}\n")
        return None
    finally:
        connection.close()
