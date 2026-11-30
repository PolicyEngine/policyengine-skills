import json
import sys
from pathlib import Path

import pytest
from hypothesis import given
from hypothesis import strategies as st

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from scripts import analyses_kb  # noqa: E402


def analysis(file, title, day, *, country="us", state="CA", verdict="PASS", tags=()):
    return {
        "file": f"{file}.md",
        "title": title,
        "date": f"2026-01-{day:02d}",
        "jurisdiction": {"country": country, "state": state},
        "verdict": verdict,
        "tags": list(tags),
    }


def write_manifest(path, analyses):
    path.write_text(json.dumps({"analyses": analyses}), encoding="utf-8")


@pytest.fixture
def archive(tmp_path, monkeypatch):
    entries = {
        "ca-ctc": analysis("ca-ctc", "Child Tax Credit", 2, tags=("ctc", "refundable")),
        "ny-ctc": analysis(
            "ny-ctc", "Child Tax Credit in New York", 4, state="NY",
            tags=("ctc", "refundable"),
        ),
        "ca-salt": analysis(
            "ca-salt", "SALT relief", 1, verdict="INVESTIGATE",
            tags=("salt", "credit", "refundable"),
        ),
        "uk-ctc": analysis(
            "uk-ctc", "UK Child Tax Credit", 5, country="uk", state=None,
            tags=("ctc", "refundable"),
        ),
        "ca-untagged": analysis("ca-untagged", "Credit context", 3),
    }
    path = tmp_path / "manifest.json"
    write_manifest(path, list(entries.values()))
    monkeypatch.setattr(analyses_kb, "MANIFEST_PATH", path)
    return entries


@pytest.mark.parametrize(
    "filters, expected",
    [
        ({}, ["uk-ctc", "ny-ctc", "ca-untagged", "ca-ctc", "ca-salt"]),
        ({"country": "us"}, ["ny-ctc", "ca-untagged", "ca-ctc", "ca-salt"]),
        ({"state": "CA"}, ["ca-untagged", "ca-ctc", "ca-salt"]),
        ({"parameter_families": ["ctc"]}, ["uk-ctc", "ny-ctc", "ca-ctc"]),
        ({"parameter_families": ["ctc", "salt"]}, ["uk-ctc", "ny-ctc", "ca-ctc", "ca-salt"]),
        ({"verdict": "INVESTIGATE"}, ["ca-salt"]),
        ({"contains": "cReDiT"}, ["uk-ctc", "ny-ctc", "ca-untagged", "ca-ctc"]),
        (
            {
                "country": "us", "state": "CA", "parameter_families": ["ctc"],
                "verdict": "PASS", "contains": "child TAX",
            },
            ["ca-ctc"],
        ),
    ],
)
def test_search_analyses(archive, filters, expected):
    assert analyses_kb.search_analyses(**filters) == [archive[name] for name in expected]


def test_search_missing_manifest(tmp_path, monkeypatch):
    monkeypatch.setattr(analyses_kb, "MANIFEST_PATH", tmp_path / "missing.json")
    assert analyses_kb.search_analyses() == []


def test_find_similar_weights(archive):
    hits = analyses_kb.find_similar(archive["ca-ctc"])
    assert [entry["file"] for entry, _ in hits] == [
        "ny-ctc.md", "ca-salt.md", "uk-ctc.md", "ca-untagged.md",
    ]
    assert [score for _, score in hits] == pytest.approx([0.95, 0.625, 0.55, 0.5])


def test_find_similar_matches_missing_states(tmp_path, monkeypatch):
    target = analysis("target", "Federal CTC", 1, state=None, tags=("ctc",))
    candidate = analysis("candidate", "Federal SALT", 2, state=None, tags=("salt",))
    path = tmp_path / "manifest.json"
    write_manifest(path, [target, candidate])
    monkeypatch.setattr(analyses_kb, "MANIFEST_PATH", path)

    assert analyses_kb.find_similar(target, threshold=0.5) == [(candidate, 0.5)]
    assert analyses_kb.find_similar(target, threshold=0.51) == []


@given(
    rows=st.lists(
        st.tuples(
            st.sampled_from(["us", "uk", "ca"]),
            st.sampled_from([None, "CA", "NY"]),
            st.sets(st.sampled_from(["ctc", "salt", "refundable"])),
        ),
        min_size=2,
        max_size=10,
    ),
    thresholds=st.tuples(st.floats(0, 1), st.floats(0, 1)),
)
def test_find_similar_properties(tmp_path_factory, rows, thresholds):
    entries = [
        analysis(str(i), "Example", i + 1, country=country, state=state, tags=sorted(tags))
        for i, (country, state, tags) in enumerate(rows)
    ]
    target, *candidates = entries
    path = tmp_path_factory.getbasetemp() / "similarity-manifest.json"
    write_manifest(path, entries)
    low, high = sorted(thresholds)
    with pytest.MonkeyPatch.context() as monkeypatch:
        monkeypatch.setattr(analyses_kb, "MANIFEST_PATH", path)
        all_hits = analyses_kb.find_similar(target, threshold=0)
        low_hits = analyses_kb.find_similar(target, threshold=low)
        high_hits = analyses_kb.find_similar(target, threshold=high)

    assert sorted(entry["file"] for entry, _ in all_hits) == sorted(
        entry["file"] for entry in candidates
    )
    scores = [score for _, score in all_hits]
    assert all(0 <= score <= 1 for score in scores)
    assert scores == sorted(scores, reverse=True)
    assert low_hits == [hit for hit in all_hits if hit[1] >= low]
    assert high_hits == [hit for hit in low_hits if hit[1] >= high]


def test_detect_duplicates(archive):
    # Even at a threshold of zero, cross-country and untagged pairs are excluded.
    pairs = analyses_kb.detect_duplicates(threshold=0)
    assert all(a["jurisdiction"]["country"] == b["jurisdiction"]["country"] for a, b, _ in pairs)
    assert all(a["tags"] and b["tags"] for a, b, _ in pairs)
    keys = [frozenset((a["file"], b["file"])) for a, b, _ in pairs]
    assert len(keys) == len(set(keys)) == 3
    assert set(keys) == {
        frozenset(("ca-ctc.md", "ny-ctc.md")),
        frozenset(("ca-ctc.md", "ca-salt.md")),
        frozenset(("ny-ctc.md", "ca-salt.md")),
    }
    assert [score for _, _, score in pairs] == [1.0, 0.25, 0.25]
    assert analyses_kb.detect_duplicates(threshold=0.25) == pairs
    assert analyses_kb.detect_duplicates(threshold=0.26) == pairs[:1]


@pytest.mark.parametrize(
    "argv, expected_lines",
    [
        (
            ["search", "--country", "us", "--state", "CA", "--family", "ctc,eitc",
             "--verdict", "PASS", "--contains", "Child"],
            ["1 matches:", "Child Tax Credit", "file=ca-ctc.md tags=ctc,refundable"],
        ),
        (
            ["similar", "--file", "analyses/ca-ctc.md", "--threshold", "0.9"],
            ["Analyses similar to ca-ctc.md (threshold=0.9):", "score=0.95", "file=ny-ctc.md"],
        ),
        (["duplicates"], ["jaccard=1.00", "file=ca-ctc.md", "file=ny-ctc.md"]),
    ],
)
def test_cli_hit(archive, capsys, argv, expected_lines):
    assert analyses_kb.main(argv) == 0
    out, err = capsys.readouterr()
    assert not err
    for line in expected_lines:
        assert line in out


@pytest.mark.parametrize(
    "argv, status, stdout, stderr",
    [
        (["search", "--country", "ca"], 1, "", "No matching analyses.\n"),
        (["similar", "--file", ""], 1, "", "--file <path> required\n"),
        (["similar", "--file", "missing.md"], 1, "", "No archived analysis with file=missing.md\n"),
        (["similar", "--file", "ca-ctc.md", "--threshold", "1"], 0,
         "No similar analyses above threshold.\n", ""),
    ],
)
def test_cli_no_match(archive, capsys, argv, status, stdout, stderr):
    assert analyses_kb.main(argv) == status
    assert capsys.readouterr() == (stdout, stderr)


def test_cli_no_duplicates(archive, capsys):
    write_manifest(analyses_kb.MANIFEST_PATH, [archive["ca-ctc"], archive["ca-salt"]])
    assert analyses_kb.main(["duplicates"]) == 0
    assert capsys.readouterr() == ("No duplicate candidates above threshold=0.8.\n", "")
