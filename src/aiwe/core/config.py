"""`config.toml` in the data dir: the settings of a server, which the admin writes by hand or on the pages of Admin."""

import os
import re
import threading
import tomllib
from dataclasses import dataclass
from pathlib import Path

import tomlkit

from aiwe.core.features.dictation.voxo import Voxo
from aiwe.core.features.taskwe.connection import TaskweConnection

_save_lock = threading.Lock()  # one save at a time: two would write the same new file and lose one change


@dataclass(frozen=True)
class CloudflareAccess:
    """The Cloudflare Access application that guards the public host: the table `cloudflare_access` of the file."""

    team_domain: str  # the name that signs the tokens, such as myteam.cloudflareaccess.com
    audience: str  # the Application Audience (AUD) tag of the application


@dataclass(frozen=True)
class Config:
    """What `config.toml` in the data dir sets. The file is optional.

    The server reads `public_host` and `cloudflare_access` once, at its start. The tables `voxo` and `taskwe` are
    read again at every use, so a change of them works at once. Only the admin may change them on a page.
    """

    public_host: str | None  # the name a proxy serves the app by, with no scheme and no port; None = local names only
    cloudflare_access: CloudflareAccess | None  # None = a request under the public host needs no token of Access
    voxo: Voxo | None  # the table `voxo` of the file; None = the app has no dictation
    taskwe: TaskweConnection | None  # the table `taskwe` of the file; None = no taskwe may ask an agent

    @classmethod
    def load(cls, data_dir: Path) -> Config:
        """The config of the server on *data_dir*; with no file there, nothing is set.

        ValueError that names the file: for a file that is not TOML, for a key the app does not know, for a value of
        the wrong form, for `cloudflare_access` with no public host, and for a file the app cannot read. A mistyped key
        would otherwise leave its setting off without a word, and the app open.
        """
        path = data_dir / "config.toml"
        if not path.exists():
            return cls(None, None, None, None)
        try:
            text = path.read_text()
        except OSError as e:
            raise ValueError(f"{path}: {e.strerror}") from e
        return cls._parse(text, path)

    @staticmethod
    def save_service(data_dir: Path, name: str, url: str, token: str) -> None:
        """Write the table *name*, `voxo` or `taskwe`, of the file on *data_dir* with *url* and *token*.

        Both empty remove the table. The rest of the file stays as it is, its comments and line ends too, but for the
        comments between a removed table and the next one. The errors of `load`, for the file as it is and as it would
        be; the file is then left as it was. A link is followed: the file it points to is written.
        """
        path = (data_dir / "config.toml").resolve()
        with _save_lock:
            text = ""
            if path.exists():
                # newline="": line ends as the admin wrote them, so a save changes none outside its table.
                with path.open(newline="") as f:
                    text = f.read()
                Config._parse(text, path)  # a wrong file is the admin's to fix: a save would drop what it does not know
            document = tomlkit.parse(text)
            if not url and not token:
                if name in document:
                    del document[name]
            elif name in document:
                # Changed in place: a new table would drop the comments tomlkit keeps in the old one.
                document[name]["url"] = url
                document[name]["token"] = token
            else:
                document[name] = tomlkit.table()
                document[name]["url"] = url
                document[name]["token"] = token
            text = tomlkit.dumps(document)
            Config._parse(text, path)
            # A new file put in place of the old: a crash never leaves half a file, which would stop the next start.
            # Made with the access of the old file, or the owner's alone, from the first byte: it holds tokens.
            new = path.with_name("config.toml.new")
            mode = path.stat().st_mode & 0o777 if path.exists() else 0o600
            with os.fdopen(os.open(new, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, mode), "w", newline="") as f:
                f.write(text)
            new.chmod(mode)  # O_CREAT takes the mode only for a file it makes
            new.replace(path)

    @classmethod
    def _parse(cls, text: str, path: Path) -> Config:
        """The config in *text*, the content of the file *path*; the errors of `load`."""
        try:
            values = tomllib.loads(text)
        except tomllib.TOMLDecodeError as e:
            raise ValueError(f"{path}: {e}") from e
        if unknown := values.keys() - {"public_host", "cloudflare_access", "voxo", "taskwe"}:
            raise ValueError(f"{path}: unknown key {', '.join(sorted(unknown))}")
        public_host = values.get("public_host")
        if public_host is not None and not _is_host_name(public_host):
            raise ValueError(f"{path}: public_host is a name such as aiwe.example.com, in lowercase, with no scheme or port")
        access = values.get("cloudflare_access")
        if access is not None:
            if public_host is None:
                raise ValueError(f"{path}: cloudflare_access needs public_host")
            if not isinstance(access, dict) or access.keys() != {"team_domain", "audience"}:
                raise ValueError(f"{path}: cloudflare_access is a table of team_domain and audience, and nothing else")
            if not _is_host_name(access["team_domain"]):
                raise ValueError(f"{path}: team_domain is a name such as myteam.cloudflareaccess.com, with no scheme")
            if not isinstance(access["audience"], str) or not access["audience"]:
                raise ValueError(f"{path}: audience is the Application Audience (AUD) tag of the Access application")
            access = CloudflareAccess(access["team_domain"], access["audience"])
        voxo = values.get("voxo")
        if voxo is not None:
            if not isinstance(voxo, dict) or voxo.keys() != {"url", "token"}:
                raise ValueError(f"{path}: voxo is a table of url and token, and nothing else")
            if not _is_service_url(voxo["url"]):
                raise ValueError(f"{path}: url of voxo is an address such as http://127.0.0.1:7711, with no path")
            # The token goes in a header, which takes only ASCII.
            if not isinstance(voxo["token"], str) or re.fullmatch(r"[!-~]+", voxo["token"]) is None:
                raise ValueError(f"{path}: token of voxo is what `voxo token` prints, with no spaces")
            voxo = Voxo(voxo["url"], voxo["token"])
        taskwe = values.get("taskwe")
        if taskwe is not None:
            if not isinstance(taskwe, dict) or taskwe.keys() != {"url", "token"}:
                raise ValueError(f"{path}: taskwe is a table of url and token, and nothing else")
            if not _is_service_url(taskwe["url"]):
                raise ValueError(f"{path}: url of taskwe is an address such as http://127.0.0.1:3000, with no path")
            # taskwe sends it in a header, which takes only ASCII: another token would never match.
            if not isinstance(taskwe["token"], str) or re.fullmatch(r"[!-~]+", taskwe["token"]) is None:
                raise ValueError(f"{path}: token of taskwe is the one taskwe has for aiwe, with no spaces")
            taskwe = TaskweConnection(taskwe["url"], taskwe["token"])
        return cls(public_host, access, voxo, taskwe)


def _is_host_name(value: object) -> bool:
    """Whether *value* is a host name as the config takes one: lowercase, with a dot, and no scheme, port or path."""
    return isinstance(value, str) and re.fullmatch(r"[a-z0-9-]+(\.[a-z0-9-]+)+", value) is not None


def _is_service_url(value: object) -> bool:
    """Whether *value* is the address of a service: `http` or `https`, a host, maybe a port, and no path.

    Checked whole: a host or a port that the socket refuses would break every page that asks the service.
    """
    if not isinstance(value, str):
        return False
    address = re.fullmatch(r"https?://[a-z0-9-]{1,63}(?:\.[a-z0-9-]{1,63})*(?::(\d{1,5}))?", value)
    return address is not None and int(address[1] or 0) <= 65535
