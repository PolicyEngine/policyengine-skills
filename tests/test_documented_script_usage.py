import ast
import itertools
import re
import shlex
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from scripts import analyses_kb, presets, scorekeepers  # noqa: E402

DOCS = (
    "targets/claude/agents/prior-scores-finder.md",
    "targets/claude/commands/prior-analysis.md",
    "targets/claude/commands/prior-scores.md",
    "skills/policyengine-prior-scores/SKILL.md",
    "docs/when-to-use.md",
    "presets/README.md",
)
SCRIPTS = {script.__name__.split(".")[-1]: script for script in (analyses_kb, presets, scorekeepers)}
SCRIPT_NAMES = "|".join(SCRIPTS)
COMMAND = re.compile(
    rf"(?P<runner>(?:uv run )?python3?\s+)?(?:\./)?scripts/(?P<script>{SCRIPT_NAMES})\.py"
    r"(?=$|\s)(?P<args>.*)"
)
IMPORT = re.compile(rf"(?:from scripts\.(?:{SCRIPT_NAMES}) import |import scripts\.(?:{SCRIPT_NAMES})\b)")


def examples():
    for path in DOCS:
        in_fence = False
        for number, line in enumerate((ROOT / path).read_text(encoding="utf-8").splitlines(), 1):
            if line.lstrip().startswith("```"):
                in_fence = not in_fence
                continue
            snippets = [line] if in_fence else re.findall(r"`([^`]+)`", line)
            for snippet in snippets:
                yield f"{path}:{number}", snippet.strip()


def argument_lists(script, args):
    # The /prior-analysis wrapper describes three alternatives with a parsed
    # filter. Its --similar-to <archive-file> supplies the similar command's file.
    if script == "analyses_kb" and args == ["search|similar|duplicates"]:
        yield ["search"]
        yield ["similar", "--file", "analyses/example.md"]
        yield ["duplicates"]
        return

    # Expand documented templates before testing their argument choices.
    choices = []
    for arg in args:
        if arg.startswith("{") and arg.endswith("}"):
            choices.append(arg[1:-1].split("|"))
        elif arg == "<candidate-archive-path>":
            choices.append(["analyses/example.md"])
        else:
            choices.append([arg])
    for argv in itertools.product(*choices):
        yield list(argv)


def documented_usage():
    commands, imports = [], []
    for location, snippet in examples():
        match = COMMAND.fullmatch(snippet.removeprefix("$ "))
        if match:
            args = shlex.split(match["args"], comments=True)
            if args or match["runner"]:  # A bare script path is a reference.
                for argv in argument_lists(match["script"], args):
                    commands.append(pytest.param(
                        match["script"], argv,
                        id=f"{location} {' '.join(argv)}",
                    ))
        if IMPORT.match(snippet):
            imports.append(pytest.param(snippet, id=location))
    return commands, imports


COMMANDS, IMPORTS = documented_usage()


def test_documented_usage_was_found():
    assert {case.values[0] for case in COMMANDS} == set(SCRIPTS)
    assert {case.id.split(":", 1)[0] for case in [*COMMANDS, *IMPORTS]} == set(DOCS)


@pytest.mark.parametrize("script_name, argv", COMMANDS)
def test_documented_command_parses(script_name, argv, monkeypatch):
    script = SCRIPTS[script_name]
    # Run the real parser and replace the handlers so only the syntax is tested.
    for name in vars(script):
        if name.startswith("_cli_"):
            monkeypatch.setattr(script, name, lambda args: 0)
    assert script.main(argv) == 0


@pytest.mark.parametrize("statement", IMPORTS)
def test_documented_import_from_repo_root(statement):
    nodes = ast.parse(statement).body
    assert len(nodes) == 1 and isinstance(nodes[0], (ast.Import, ast.ImportFrom))
    result = subprocess.run(
        [sys.executable, "-E", "-c", statement],
        cwd=ROOT, capture_output=True, text=True,
    )
    assert result.returncode == 0, result.stderr
