"""The Jinja environment every page is rendered through, with its filters."""

import hashlib
import posixpath
import re
from datetime import UTC, datetime
from functools import cache
from html import escape
from importlib.metadata import version
from itertools import pairwise
from pathlib import Path, PurePosixPath
from urllib.parse import quote, unquote

from fastapi.templating import Jinja2Templates
from markdown_it import MarkdownIt
from markdown_it.token import Token

from aiwe.core.features.file.folder import SOUND_TYPES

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
# The end of a link to a moment of a sound, in seconds.
_MOMENT = r"#t=\d+(?:\.\d+)?"
# What is a link in the text of a user: a chat or a message, and a path of a sound with a moment, as the button beside a
# player copies it. A chat inside a longer path, such as `.aiwe/chats/12.txt`, and the address of another site are none. A
# path starts after a space or a mark such as `(`, a quote or a backtick. Its length has a limit: without one a long text
# with no spaces takes minutes.
_USER_LINK = re.compile(
    rf"(?<![\w/.])(?P<chat>{_CHAT_LINK})(?![\w/]|\.\w)"
    r"|(?<![^\s(\"'`*<«“])(?![a-zA-Z][\w+.-]*://)"
    rf"(?P<sound>[^\s(\[\"'`*<«“]\S{{0,1000}}?(?i:{'|'.join(map(re.escape, SOUND_TYPES))}))(?P<moment>{_MOMENT})(?!\w)"
)


def _render_markdown(text: str, project_dirname: str, path: str | None = None, *, players: bool = False) -> str:
    """The HTML of *text*, Markdown from project *project_dirname*; a template must mark it `safe`.

    *path* is the file the text is from. None = the text of a chat message: every line break of it is kept.

    A link to `chats/<chat number>` or `chats/<chat number>#<message number>` leads to that chat of the project, or to
    that message of it. Any other link or image with no scheme and no host leads to a file of the project: from the
    folder of *path*, or from the project folder when it starts with `/` or the text is from no file. Such a link has
    the class `chat-link` or `file-link`.

    A link to a moment of a sound, such as `audio/clean.mp3#t=4.1`, has the path of the sound as `data-sound`. With
    *players* a link to a sound that stands alone in a paragraph or a list item has a player under it.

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
                if PurePosixPath(target).suffix.lower() in SOUND_TYPES:
                    moment = match[2].removeprefix("#t=") if re.fullmatch(_MOMENT, match[2]) else None
                    token.meta = {"sound": target[1:], "moment": moment}
                    if moment:
                        token.attrSet("data-sound", target[1:])
    if players:
        _add_players(tokens, project_dirname)
    html: str = markdown.renderer.render(tokens, markdown.options, {})
    return html


def _add_players(tokens: list[Token], project_dirname: str) -> None:
    """Put a player under each link to a sound in *tokens* that stands alone in a paragraph or a list item.

    Bold or italics around the link change nothing. The link and the player share a `div` with the class `sound`, in place
    of the paragraph: a `p` cannot hold a player.
    Each link to a sound has the keys `sound`, its path in the project, and `moment` in its `meta`.
    """
    for opening, content, closing in zip(tokens, tokens[1:], tokens[2:], strict=False):
        # The text of a list item is a paragraph too, a hidden one when the list has no empty lines.
        if opening.type != "paragraph_open" or not content.children:
            continue
        marks = {"strong_open", "strong_close", "em_open", "em_close"}
        # The parser leaves empty texts beside such marks.
        children = [child for child in content.children if child.type not in marks and (child.type != "text" or child.content)]
        if not children or sum(child.type == "link_open" for child in children) != 1 or children[-1].type != "link_close":
            continue
        link = children[0]
        if "sound" in link.meta:
            opening.tag = closing.tag = "div"
            opening.hidden = closing.hidden = False
            opening.attrSet("class", "sound")
            player = templates.get_template("file/sound_player.html").render(
                project_dirname=project_dirname, path=link.meta["sound"], moment=link.meta["moment"]
            )
            content.children.append(Token("html_inline", "", 0, content=player))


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


def _render_user_text(text: str, project_dirname: str) -> str:
    """The HTML of *text*, a message or a proposal as a user wrote it; a template must mark it `safe`.

    The text is escaped. Two kinds of names in it are links in project *project_dirname*. `chats/<chat number>` and
    `chats/<chat number>#<message number>` lead to that chat or message, with the class `chat-link`. The path of a sound
    with a moment, such as `audio/clean.mp3#t=4.1`, leads to the page of the sound, with the class `file-link`; a space in
    the path is `%20`. Nothing is looked up: a link to what is not there leads to a page that says so.
    """
    parts = []
    end = 0
    for match in _USER_LINK.finditer(text):
        if match["chat"]:
            kind, address = "chat-link", match["chat"]
        else:
            path = posixpath.normpath(posixpath.join("/", unquote(match["sound"])))
            kind, address = "file-link", f"files{quote(path)}{match['moment']}"
        link = f'<a class="{kind}" href="/projects/{project_dirname}/{address}">{escape(match[0])}</a>'
        parts += [escape(text[end : match.start()]), link]
        end = match.end()
    return "".join([*parts, escape(text[end:])])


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
templates.env.filters["user_text"] = _render_user_text
templates.env.filters["elapsed"] = _format_elapsed
templates.env.filters["age"] = _format_age
templates.env.globals["version"] = version("aiwe")
templates.env.globals["static_with_hash"] = _static_with_hash
