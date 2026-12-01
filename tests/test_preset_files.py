"""Check the on-disk preset contract without importing a country model."""

import re
from datetime import date
from itertools import pairwise
from pathlib import Path
from urllib.parse import unquote, urlsplit

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
PRESETS = [
    path
    for category in ("reform", "baseline")
    for path in sorted((ROOT / "presets" / f"{category}s").glob("*"))
    if path.is_file() and path.suffix.lower() in {".yaml", ".yml"}
]
DATE_RANGE = re.compile(r"([0-9]{4}-[0-9]{2}-[0-9]{2})\.([0-9]{4}-[0-9]{2}-[0-9]{2})")
NOTE_REFERENCE = re.compile(
    r"""\[[^\]\n]*\]\([ \t]*(?:<(?P<angle_target>[^<>\n]+)>"""
    r"""|(?P<target>(?:[^\s<>()]|\([^\s<>()]*\))+))"""
    r"""(?:[ \t]+(?:"[^"\n]*"|'[^'\n]*'|\([^()\n]*\)))?[ \t]*\)"""
    r"|[a-zA-Z][a-zA-Z0-9+.-]*://[^\s`<>)]+"
    r"|(?<![\w./@:-])(?P<plain_path>(?:\./)?(?:[\w.-]+/)*[\w.-]+\.[a-zA-Z][\w-]*)"
)
DOTTED_INITIALS = re.compile(r"(?:[a-zA-Z]{1,2}\.)+[a-zA-Z]")


class PresetLoader(yaml.SafeLoader):
    def construct_mapping(self, node, deep=False):
        # PyYAML normally discards duplicate keys, including duplicate periods.
        mapping = super().construct_mapping(node, deep=deep)
        assert len(mapping) == len(node.value), f"Duplicate key at {node.start_mark}"
        return mapping


@pytest.fixture(params=PRESETS, ids=lambda path: path.stem)
def preset_file(request):
    path = request.param
    return path, yaml.load(path.read_text(encoding="utf-8"), Loader=PresetLoader)


def test_presets_are_discovered():
    assert PRESETS


def test_preset_name_and_category(preset_file):
    path, preset = preset_file
    assert path.name == f"{preset['name']}.yaml"
    assert path.parent.name == f"{preset['category']}s"


def test_preset_periods(preset_file):
    _, preset = preset_file
    reform_dict = preset["reform_dict"]
    assert isinstance(reform_dict, dict) and reform_dict, (
        "reform_dict must be a nonempty parameter-to-period mapping"
    )
    for parameter, values in reform_dict.items():
        assert isinstance(values, dict) and values, (
            f"{parameter}: expected a nonempty period-to-value mapping"
        )
        periods = []
        for key in values:
            match = DATE_RANGE.fullmatch(key) if isinstance(key, str) else None
            assert match, f"{parameter}: expected YYYY-MM-DD.YYYY-MM-DD, got {key!r}"
            start, end = map(date.fromisoformat, match.groups())
            assert start <= end, f"{parameter}: reversed period {key}"
            periods.append((start, end))
        periods.sort()
        for (_, previous_end), (start, _) in pairwise(periods):
            assert previous_end < start, f"{parameter}: periods overlap at {start}"


def note_file_references(note):
    for match in NOTE_REFERENCE.finditer(note):
        if target := match["angle_target"] or match["target"]:
            url = urlsplit(target)
            if not url.scheme and not url.netloc and url.path:
                yield unquote(url.path)
        elif path := match["plain_path"]:
            abbreviation = note.startswith(".", match.end()) and DOTTED_INITIALS.fullmatch(path)
            if not abbreviation:
                yield path


@pytest.mark.parametrize(
    ("note", "references"),
    [
        ("See U.S. law, e.g. P.L. 119-21, and the Ph.D. research.", []),
        ("See docs/report.md, README.md, and `a.c`.", ["docs/report.md", "README.md", "a.c"]),
        ('[report](docs/missing-file "Report")', ["docs/missing-file"]),
        ('[report](docs/report(draft) "Report")', ["docs/report(draft)"]),
        ("[report](<docs/report draft.md#intro>)", ["docs/report draft.md"]),
        ("[file](https://example.org/report.md) and [intro](#intro)", []),
    ],
)
def test_note_file_references(note, references):
    assert list(note_file_references(note)) == references


def test_preset_note_files_exist(preset_file):
    _, preset = preset_file
    for note in preset.get("notes", []):
        for reference in note_file_references(note):
            path = (ROOT / reference).resolve()
            assert path.is_relative_to(ROOT) and path.is_file(), reference
