"""Claude command files must not contain a literal first-argument placeholder.

Claude Code replaces "$0" in a command file with the command's first argument.
When a user ran /audit-state-tax ks 2026, an awk "tolower($0)" became
"tolower(ks)", which matched nothing without an error, and a "$0.30" tolerance
became "ks.30". Write awk's whole-record field as "$ 0" (awk accepts the space)
and write amounts that would start with "$0" in words, such as "30 cents".
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
COMMANDS = sorted((REPO_ROOT / "targets" / "claude" / "commands").glob("*.md"))
FIRST_ARGUMENT = re.compile(r"\$0(?![0-9])")


def test_commands_found():
    assert COMMANDS


@pytest.mark.parametrize("path", COMMANDS, ids=lambda path: path.name)
def test_no_literal_first_argument_placeholder(path: Path):
    hits = [
        f"{path.name}:{number}: {line.strip()}"
        for number, line in enumerate(path.read_text().splitlines(), start=1)
        if FIRST_ARGUMENT.search(line)
    ]
    assert not hits, (
        "Claude Code replaces $0 with the command's first argument:\n"
        + "\n".join(hits)
    )
