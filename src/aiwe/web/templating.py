"""The Jinja environment every page is rendered through, with its filters."""

import hashlib
import posixpath
import re
from datetime import UTC, datetime
from functools import cache
from html import escape
from importlib.metadata import version
from itertools import pairwise
from pathlib import Path
from urllib.parse import quote, unquote

from fastapi.templating import Jinja2Templates
from markdown_it import MarkdownIt
from markdown_it.token import Token

templates = Jinja2Templates(directory=Path(__file__).parent / "templates")
# A project file or an answer may come from a tricked agent: with `html` off its raw HTML is shown as text, never run.
# The parser drops links such as `javascript:` by itself.
_markdown = MarkdownIt("js-default", {"html": False})
# For the text of a chat: an agent writes it for a terminal, where every line break shows.
_chat_markdown = MarkdownIt("js-default", {"html": False, "breaks": True})
# A table cannot scroll by itself: the box around it does.
for _parser in (_markdown, _chat_markdown):
    _parser.add_render_rule("table_open", lambda *_: '<div class="table"><table>\n')
    _parser.add_render_rule("table_close", lambda *_: "</table></div>\n")
# How a text names a chat of its project, and one message of it: `chats/12`, `chats/12#345`. It is the end of the
# address of the chat page, and of that page at the message.
_CHAT_LINK = r"chats/\d+(?:#\d+)?"


def _render_markdown(text: str, project_dirname: str, path: str | None = None) -> str:
    """The HTML of *text*, Markdown from project *project_dirname*; a template must mark it `safe`.

    *path* is the file the text is from. None = the text of a chat message: every line break of it is kept.

    A link to `chats/<chat number>` or `chats/<chat number>#<message number>` leads to that chat of the project, or to
    that message of it. Any other link or image with no scheme and no host leads to a file of the project: from the
    folder of *path*, or from the project folder when it starts with `/` or the text is from no file. Such a link has
    the class `chat-link` or `file-link`.

    Each table stands in a `div` with the class `table`, and its cells are labelled by `_label_cells`.
    """
    markdown = _chat_markdown if path is None else _markdown
    tokens = markdown.parse(text)
    _label_cells(tokens)
    routes = {"link_open": ("href", "files"), "image": ("src", "raw")}
    for token in (child for block in tokens for child in block.children or [] if child.type in routes):
        attr, route = routes[token.type]
        address = str(token.attrGet(attr))
        if token.type == "link_open" and re.fullmatch(_CHAT_LINK, address):
            token.attrSet("href", f"/projects/{project_dirname}/{address}")
            token.attrSet("class", "chat-link")
        # The path, then the `?query#fragment` after it. A link that is only a fragment stays in the page.
        elif match := re.fullmatch(r"(?![a-zA-Z][a-zA-Z0-9+.-]*:|//)([^?#]+)(.*)", address, re.DOTALL):
            # Joined from `/`, which stands for the project folder, so `..` cannot climb out of it.
            target = posixpath.normpath(posixpath.join("/", posixpath.dirname(path or ""), unquote(match[1])))
            token.attrSet(attr, f"/projects/{project_dirname}/{route}{quote(target)}{match[2]}")
            if token.type == "link_open":
                token.attrSet("class", "file-link")
    html: str = markdown.renderer.render(tokens, markdown.options, {})
    return html


def _label_cells(tokens: list[Token]) -> None:
    """Give each body cell of the tables in *tokens* the heading of its column as `data-label`.

    A phone shows a row as a block, with the label before the text of the cell. A column with no heading gives none.
    """
    headings: list[str] = []
    column = 0
    for token, content in pairwise(tokens):
        if token.type == "table_open":
            headings = []
        elif token.type == "tr_open":
            column = 0
        elif token.type == "th_open":
            headings.append("".join(child.content for child in content.children or []))
        elif token.type == "td_open":
            if headings[column]:
                token.attrSet("data-label", headings[column])
            column += 1


def _link_chats(text: str, project_dirname: str) -> str:
    """The HTML of *text*, a message or a proposal as a user wrote it; a template must mark it `safe`.

    The text is escaped. Each `chats/<chat number>` and `chats/<chat number>#<message number>` in it is a link to that
    chat of project *project_dirname*, or to that message of it, with the class `chat-link`. One inside a longer path,
    such as `.aiwe/chats/12.txt`, stays text. No chat is looked up: a link to a chat that is not there leads to a
    page that says so.
    """
    link = rf'<a class="chat-link" href="/projects/{project_dirname}/\g<0>">\g<0></a>'
    return re.sub(rf"(?<![\w/.]){_CHAT_LINK}(?![\w/]|\.\w)", link, escape(text))


def _format_elapsed(moment: datetime) -> str:
    """The time since *moment* as `0:42`, and as `1:05:09` from an hour on."""
    minutes, seconds = divmod(int((datetime.now(UTC) - moment).total_seconds()), 60)
    hours, minutes = divmod(minutes, 60)
    return f"{hours}:{minutes:02}:{seconds:02}" if hours else f"{minutes}:{seconds:02}"


def _format_age(moment: datetime) -> str:
    """How long ago *moment* was, for a list: `now`, `5m`, `2h`, `3d`.

    From a week on it is the date, in UTC: `Nov 12`, or `Nov 2025` for another year than this one.
    """
    now = datetime.now(UTC)
    minutes = int((now - moment).total_seconds()) // 60
    if minutes < 1:
        return "now"
    if minutes < 60:
        return f"{minutes}m"
    if minutes < 24 * 60:
        return f"{minutes // 60}h"
    if minutes < 7 * 24 * 60:
        return f"{minutes // (24 * 60)}d"
    return f"{moment:%b} {moment.day}" if moment.year == now.year else f"{moment:%b %Y}"


@cache
def _static_with_hash(name: str) -> str:
    """The address of the static file *name*, with a hash of its content, so that no cache serves an old copy.

    The file is read once: it changes only with the app, and the dev app restarts on a change.
    """
    digest = hashlib.sha256((Path(__file__).parent / "static" / name).read_bytes()).hexdigest()[:8]
    return f"/static/{name}?v={digest}"


templates.env.filters["markdown"] = _render_markdown
templates.env.filters["chat_links"] = _link_chats
templates.env.filters["elapsed"] = _format_elapsed
templates.env.filters["age"] = _format_age
templates.env.globals["version"] = version("aiwe")
templates.env.globals["static_with_hash"] = _static_with_hash
