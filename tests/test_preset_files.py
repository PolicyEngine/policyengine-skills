"""Check the on-disk preset contract without importing a country model."""

import re
from datetime import date
from itertools import pairwise
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
PRESETS = [
    path
    for category in ("reform", "baseline")
    for path in sorted((ROOT / "presets" / f"{category}s").glob("*.yaml"))
]
DATE_RANGE = re.compile(r"([0-9]{4}-[0-9]{2}-[0-9]{2})\.([0-9]{4}-[0-9]{2}-[0-9]{2})")
NOTE_REFERENCE = re.compile(
    r"[a-zA-Z][a-zA-Z0-9+.-]*://[^\s`<>)]+"
    r"|\]\((?P<link_path>[\w./-]+)(?:#[^)]*)?\)"
    r"|(?<![\w./@:-])(?P<plain_path>(?:\./)?(?:[\w.-]+/)*[\w.-]+\.[a-zA-Z][\w-]*)"
)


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
    for parameter, values in preset["reform_dict"].items():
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


def test_preset_note_files_exist(preset_file):
    _, preset = preset_file
    for note in preset.get("notes", []):
        for match in NOTE_REFERENCE.finditer(note):
            if reference := match.group("link_path") or match.group("plain_path"):
                path = (ROOT / reference).resolve()
                assert path.is_relative_to(ROOT) and path.is_file(), reference
