"""`config.toml` in the data dir: the settings of a server that only a person with the server itself may change."""

import re
import tomllib
from dataclasses import dataclass
from pathlib import Path

from aiwe.core.features.dictation.voxo import Voxo
from aiwe.core.features.taskwe.connection import TaskweConnection


@dataclass(frozen=True)
class CloudflareAccess:
    """The Cloudflare Access application that guards the public host: the table `cloudflare_access` of the file."""

    team_domain: str  # the name that signs the tokens, such as myteam.cloudflareaccess.com
    audience: str  # the Application Audience (AUD) tag of the application


@dataclass(frozen=True)
class Config:
    """What `config.toml` in the data dir sets. The file is optional, and the server reads it once, at its start."""

    public_host: str | None  # the name a proxy serves the app by, with no scheme and no port; None = local names only
    cloudflare_access: CloudflareAccess | None  # None = a request under the public host needs no token of Access
    voxo: Voxo | None  # the table `voxo` of the file; None = the app has no dictation
    taskwe: TaskweConnection | None  # the table `taskwe` of the file; None = no taskwe may ask an agent

    @classmethod
    def load(cls, data_dir: Path) -> Config:
        """The config of the server on *data_dir*; with no file there, nothing is set.

        ValueError that names the file: for a file that is not TOML, for a key the app does not know, for a value of
        the wrong form, and for `cloudflare_access` with no public host. A mistyped key would otherwise leave its
        setting off without a word, and the app open.
        """
        path = data_dir / "config.toml"
        if not path.exists():
            return cls(public_host=None, cloudflare_access=None, voxo=None, taskwe=None)
        try:
            with path.open("rb") as f:
                values = tomllib.load(f)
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
            if not isinstance(voxo["url"], str) or re.fullmatch(r"https?://[a-z0-9.-]+(:\d+)?", voxo["url"]) is None:
                raise ValueError(f"{path}: url of voxo is an address such as http://127.0.0.1:7711, with no path")
            if not isinstance(voxo["token"], str) or not voxo["token"]:
                raise ValueError(f"{path}: token of voxo is what `voxo token` prints")
            voxo = Voxo(voxo["url"], voxo["token"])
        taskwe = values.get("taskwe")
        if taskwe is not None:
            if not isinstance(taskwe, dict) or taskwe.keys() != {"url", "token"}:
                raise ValueError(f"{path}: taskwe is a table of url and token, and nothing else")
            if not isinstance(taskwe["url"], str) or re.fullmatch(r"https?://[a-z0-9.-]+(:\d+)?", taskwe["url"]) is None:
                raise ValueError(f"{path}: url of taskwe is an address such as http://127.0.0.1:3000, with no path")
            if not isinstance(taskwe["token"], str) or not taskwe["token"]:
                raise ValueError(f"{path}: token of taskwe is the one taskwe has for aiwe")
            taskwe = TaskweConnection(taskwe["url"], taskwe["token"])
        return cls(public_host, access, voxo, taskwe)


def _is_host_name(value: object) -> bool:
    """Whether *value* is a host name as the config takes one: lowercase, with a dot, and no scheme, port or path."""
    return isinstance(value, str) and re.fullmatch(r"[a-z0-9-]+(\.[a-z0-9-]+)+", value) is not None
