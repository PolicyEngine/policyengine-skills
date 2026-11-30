import json
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from scripts import presets  # noqa: E402

PRESET_FILES = sorted(
    path
    for folder in ("reforms", "baselines")
    for path in (ROOT / "presets" / folder).glob("*.yaml")
)


def test_list_includes_every_committed_preset():
    assert PRESET_FILES
    assert sorted(p["_source_file"] for p in presets.list_presets()) == [
        path.relative_to(ROOT).as_posix() for path in PRESET_FILES
    ]


@pytest.mark.parametrize("path", PRESET_FILES, ids=lambda path: path.stem)
def test_load_committed_preset(path):
    preset = presets.load_preset(path.stem)
    assert preset["name"] == path.stem
    assert preset["category"] == preset["_category_from_dir"] == path.parent.name[:-1]
    assert preset["_source_file"] == path.relative_to(ROOT).as_posix()
    assert isinstance(preset["reform_dict"], dict)


def test_load_missing_preset():
    with pytest.raises(FileNotFoundError, match="nonexistent-test-preset"):
        presets.load_preset("nonexistent-test-preset")


@pytest.fixture
def preset_library(tmp_path, monkeypatch):
    base = tmp_path / "presets"
    for name, category, country, family in [
        ("us-salt-reform", "reform", "us", "salt"),
        ("us-ctc-reform", "reform", "us", "ctc"),
        ("us-salt-baseline", "baseline", "us", "salt"),
        ("uk-salt-reform", "reform", "uk", "salt"),
    ]:
        path = base / f"{category}s" / f"{name}.yaml"
        path.parent.mkdir(parents=True, exist_ok=True)
        data = {
            "name": name,
            "category": category,
            "country": country,
            "parameter_families": [family],
        }
        path.write_text(yaml.safe_dump(data), encoding="utf-8")
    monkeypatch.setattr(presets, "ROOT", tmp_path)
    monkeypatch.setattr(presets, "PRESETS_DIR", base)


@pytest.mark.parametrize(
    "filters, expected",
    [
        ({"category": "baseline"}, {"us-salt-baseline"}),
        ({"country": "uk"}, {"uk-salt-reform"}),
        ({"parameter_family": "salt"}, {"uk-salt-reform", "us-salt-reform", "us-salt-baseline"}),
        (
            {"category": "reform", "country": "us", "parameter_family": "salt"},
            {"us-salt-reform"},
        ),
        ({"country": "ca"}, set()),
    ],
)
def test_list_filters(preset_library, filters, expected):
    assert {p["name"] for p in presets.list_presets(**filters)} == expected


def test_list_missing_preset_folders(tmp_path, monkeypatch):
    monkeypatch.setattr(presets, "PRESETS_DIR", tmp_path)
    assert presets.list_presets() == []


def test_cli_list(preset_library, capsys):
    assert presets.main(["list", "--category", "reform", "--country", "us", "--family", "salt"]) == 0
    out, err = capsys.readouterr()
    assert not err
    assert out.splitlines()[0].split() == ["NAME", "CATEGORY", "COUNTRY", "FAMILIES"]
    assert [line.split() for line in out.splitlines()[2:]] == [
        ["us-salt-reform", "reform", "us", "salt"]
    ]

    assert presets.main(["list", "--country", "ca"]) == 1
    assert capsys.readouterr() == ("", "No presets match the filter.\n")


@pytest.mark.parametrize("path", PRESET_FILES, ids=lambda path: path.stem)
def test_cli_show_prints_json(path):
    result = subprocess.run(
        [sys.executable, "scripts/presets.py", "show", path.stem],
        cwd=ROOT, capture_output=True, text=True,
    )
    assert result.returncode == 0, result.stderr
    assert not result.stderr
    preset = json.loads(result.stdout)
    assert preset == json.loads(json.dumps(presets.load_preset(path.stem), default=str))
