"""The run.py launcher: which command and arguments each command line selects."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

# pylint: disable=wrong-import-position
import run


@pytest.mark.parametrize("argv, command, extra", [
    ([], "gui", []),
    (["--skip-install"], "gui", []),
    (["analyse", "--matlab", "song.mp3"], "analyse", ["--matlab", "song.mp3"]),
    (["eval", "--detector", "librosa"], "evaluate", ["--detector", "librosa"]),
    (["tests", "-k", "meter"], "test", ["-k", "meter"]),
    (["pdf"], "thesis", []),
    (["all"], "all", []),
])
def test_command_line_selects_command(argv, command, extra):
    """Flags after the command go to the command; aliases map to their command."""
    args, rest = run.parse_args(argv)
    assert args.command == command
    assert rest == extra
    assert args.command in run.COMMANDS


def test_global_flags_before_the_command():
    """--recreate / --skip-install apply to any command, not only the GUI."""
    args, _ = run.parse_args(["--recreate", "--skip-install", "test"])
    assert args.recreate and args.skip_install and args.command == "test"


def test_unknown_command_is_rejected():
    """A typo fails loudly instead of silently opening the GUI."""
    with pytest.raises(SystemExit):
        run.parse_args(["evaulate"])
