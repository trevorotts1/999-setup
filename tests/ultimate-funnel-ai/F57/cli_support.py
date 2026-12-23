"""What the command line tests share: one command as the agent types it, and a yes as the person types it."""
from __future__ import annotations

import contextlib
import io
import json
import re
import shlex
from unittest import mock

import support as S
from standalone import cli
from standalone.wiring import compose
from test_a6_real_walk import _on_a_terminal


def typed(data, *words, prepared=None, host=None):
    """(exit code, what is said) of one `cli.py` command on the data folder `data`. `prepared` changes the engine first."""
    def composed(data_dir):
        engine = compose(data_dir, host=host)
        return prepared(engine) if prepared else engine
    out = io.StringIO()
    with mock.patch.object(cli, "compose", composed), contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
        code = cli.main([*words, "--data-dir", str(data)])
    return code, out.getvalue()


def do(data, action, inputs, *more, **how):
    return typed(data, "do", "--client-id", S.CLIENT, "--run-id", S.RUN, "--action", action, "--inputs", json.dumps(inputs), *more, **how)


def details(said):
    return json.loads(re.search(r"^Details: (.+)$", said, re.M).group(1))


def yes_line(said):
    """The one line the person is asked to paste, as its words."""
    [line] = [row for row in said.splitlines() if " yes --approval-id " in row]
    return shlex.split(line)


def person_types(said, home, answer=b"yes\n"):
    """The pasted line, in a program of its own on a real pseudo-terminal."""
    return _on_a_terminal(yes_line(said), home, {}, answer)
