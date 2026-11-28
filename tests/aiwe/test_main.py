from importlib.metadata import version

import pytest

from aiwe.__main__ import main


class TestMain:
    """The `aiwe` command line."""

    def test_version(self, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
        """`--version` prints the command name and the package version, then exits with 0."""
        monkeypatch.setattr("sys.argv", ["aiwe", "--version"])
        with pytest.raises(SystemExit) as exit_info:
            main()
        assert exit_info.value.code == 0
        assert capsys.readouterr().out == f"aiwe {version('aiwe')}\n"
