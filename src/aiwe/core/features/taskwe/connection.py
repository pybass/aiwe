from dataclasses import dataclass


@dataclass(frozen=True)
class TaskweConnection:
    """The taskwe of the same family or team, a task manager on the same server whose users chat with agents of this app."""

    url: str  # its address with no path, such as http://127.0.0.1:3000; its MCP server is at `/mcp` there
    token: str  # shared by the two apps: every request of taskwe to this app carries it
