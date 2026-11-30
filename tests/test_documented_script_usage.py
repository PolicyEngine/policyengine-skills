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
COMMAND = re.compile(
    r"(?P<runner>(?:uv\s+run\s+)?python3?\s+)?(?P<path>\S+)(?P<args>.*)"
)
SHELL_WORD = re.compile(r"""(?:[^\s'"\\]|\\.|'[^']*'|"(?:[^"\\]|\\.)*")+""")
IMPORT = re.compile(r"(?:from scripts\.\w+\s+import\b|import scripts\.\w+\b)")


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


def is_script_path(word):
    path = Path(word.strip("'\""))
    return (len(path.parts) > 1 and path.parts[0] == "scripts") or (
        bool(path.suffix) and path.stem in SCRIPTS
    )


def command_parts(snippet):
    command = snippet.removeprefix("$ ")
    for word in SHELL_WORD.finditer(command):
        # A shell comment starts only at the beginning of an unquoted word.
        if word[0].startswith("#"):
            command = command[:word.start()]
            break
    match = COMMAND.fullmatch(command)
    if not match:
        return None
    runner = match["runner"]
    if match["path"].startswith("-"):  # Python options such as -m are not script paths.
        return None
    if not (runner or is_script_path(match["path"])):
        if any(is_script_path(word[0]) for word in SHELL_WORD.finditer(match["args"])):
            raise ValueError(f"Unrecognized script runner in {snippet!r}")
        return None
    path, *args = shlex.split(match["path"] + match["args"])
    if runner or args:  # A bare script path is a reference.
        return Path(path), args
    return None


def documented_usage(snippets):
    commands, imports, other_scripts = [], [], []
    for location, snippet in snippets:
        command = command_parts(snippet)
        if command:
            path, args = command
            script = path.stem
            if path != Path("scripts") / f"{script}.py" or script not in SCRIPTS:
                other_scripts.append(pytest.param(path, id=location))
                continue
            for argv in argument_lists(script, args):
                commands.append(pytest.param(
                    script, argv,
                    id=f"{location} {' '.join(argv)}",
                ))
        if IMPORT.match(snippet):
            imports.append(pytest.param(snippet, id=location))
    return commands, imports, other_scripts


COMMANDS, IMPORTS, OTHER_SCRIPTS = documented_usage(examples())


def test_documented_usage_was_found():
    assert {case.values[0] for case in COMMANDS} == set(SCRIPTS)
    assert {case.id.split(":", 1)[0] for case in [*COMMANDS, *IMPORTS]} == set(DOCS)


@pytest.mark.parametrize("script_name, argv", COMMANDS)
def test_documented_command_parses(script_name, argv, monkeypatch):
    script = SCRIPTS[script_name]
    # Run the real parser without executing the commands.
    for name in vars(script):
        if name.startswith("_cli_"):
            monkeypatch.setattr(script, name, lambda args: 0)
    if script is presets:
        monkeypatch.setattr(script, "_cli_show", check_documented_preset)
    assert script.main(argv) == 0


def check_documented_preset(args):
    if not re.fullmatch(r"<[^>]+>", args.name):
        presets.load_preset(args.name)
    return 0


@pytest.mark.parametrize("path", OTHER_SCRIPTS)
def test_other_documented_script_exists(path):
    # A typo in a documented command should fail even if the parser is out of scope.
    assert (ROOT / path).is_file(), f"Documented script does not exist: {path}"


@pytest.mark.parametrize("runner", ["", "python3 "])
@pytest.mark.parametrize("path", ["script/analyses_kb.py", "scripts/analyses_kb.pyy"])
def test_misspelled_script_path_is_collected(runner, path):
    _, _, other_scripts = documented_usage([("example.md:1", f"{runner}{path} search")])
    assert [case.values[0] for case in other_scripts] == [Path(path)]


def test_misspelled_python_runner_fails():
    with pytest.raises(ValueError, match="Unrecognized script runner"):
        command_parts("pyhton3 scripts/analyses_kb.py search")


@pytest.mark.parametrize(
    "suffix, args",
    [
        ("search # match title", ["search"]),
        ("search#typo --country us", ["search#typo", "--country", "us"]),
        ("search --contains '#tax'", ["search", "--contains", "#tax"]),
        (r"search --contains \#tax", ["search", "--contains", "#tax"]),
    ],
)
def test_documented_shell_comments(suffix, args):
    assert command_parts(f"python3 scripts/analyses_kb.py {suffix}") == (
        Path("scripts/analyses_kb.py"), args,
    )


@pytest.mark.parametrize("statement", IMPORTS)
def test_documented_import_from_repo_root(statement):
    nodes = ast.parse(statement).body
    assert len(nodes) == 1 and isinstance(nodes[0], (ast.Import, ast.ImportFrom))
    result = subprocess.run(
        [sys.executable, "-E", "-c", statement],
        cwd=ROOT, capture_output=True, text=True,
    )
    assert result.returncode == 0, result.stderr
