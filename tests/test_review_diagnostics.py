"""Exercise review diagnostics with model stand-ins and no country package."""

import importlib.util
import json
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace

import pytest
from hypothesis import example, given
from hypothesis import strategies as st

SCRIPT = (
    Path(__file__).resolve().parents[1]
    / "skills/review-program/scripts/review_diagnostics.py"
)
SPEC = importlib.util.spec_from_file_location("review_diagnostics", SCRIPT)
assert SPEC and SPEC.loader
diagnostics = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(diagnostics)

YEARS = st.integers(1, 9999).map("{:04d}".format)
MONTHS = st.integers(1, 12).map("{:02d}".format)
AMOUNTS = st.integers() | st.floats(allow_nan=False, allow_infinity=False)
SCALARS = st.none() | st.booleans() | st.text() | AMOUNTS
OPERATORS = st.sampled_from(["annual_total", "monthly_value"])


def variable(unit, value_type=float, entity=None):
    return SimpleNamespace(
        definition_period=unit, value_type=value_type, entity=entity
    )


@given(year=YEARS, month=MONTHS, value=SCALARS)
def test_keys_match_the_variable_period(year, month, value):
    month_key = f"{year}-{month}"
    assert diagnostics.normalize_inputs(
        {month_key: value}, variable("month"), year
    ) == {month_key: value}
    assert diagnostics.normalize_inputs(value, variable("year"), year) == {year: value}
    eternity = variable("eternity")
    assert diagnostics.normalize_inputs(value, eternity, year) == {"ETERNITY": value}
    assert diagnostics.normalize_inputs({"eternity": value}, eternity, year) == {
        "ETERNITY": value
    }


@given(year=YEARS, total=AMOUNTS, value=SCALARS)
def test_annual_operators_expand_to_exactly_twelve_months(year, total, value):
    keys = [f"{year}-{month:02d}" for month in range(1, 13)]
    assert diagnostics.normalize_inputs(
        {year: {"annual_total": total}}, variable("month"), year
    ) == dict.fromkeys(keys, total / 12)
    assert diagnostics.normalize_inputs(
        {year: {"monthly_value": value}}, variable("month", type(value)), year
    ) == dict.fromkeys(keys, value)


@given(year=YEARS, total=AMOUNTS, value_type=st.sampled_from([int, bool, str]))
def test_annual_total_requires_float_variable(year, total, value_type):
    with pytest.raises(ValueError, match="annual_total"):
        diagnostics.normalize_inputs(
            {year: {"annual_total": total}}, variable("month", value_type), year
        )


@given(year=YEARS, total=st.booleans() | st.none() | st.text() | st.lists(SCALARS))
def test_annual_total_requires_numeric_non_boolean_value(year, total):
    with pytest.raises(ValueError, match="annual_total"):
        diagnostics.normalize_inputs(
            {year: {"annual_total": total}}, variable("month"), year
        )


@pytest.mark.parametrize("suffix", ["", "-01"])
@given(year=YEARS, value=SCALARS)
def test_monthly_variables_require_explicit_keys_for_scalars(suffix, year, value):
    with pytest.raises(ValueError):
        diagnostics.normalize_inputs(value, variable("month"), year + suffix)


@given(year=YEARS, month=MONTHS, value=SCALARS)
def test_explicit_periods_cannot_guess_units(year, month, value):
    with pytest.raises(ValueError):
        diagnostics.normalize_inputs({year: value}, variable("month"), year)
    with pytest.raises(ValueError):
        diagnostics.normalize_inputs({f"{year}-{month}": value}, variable("year"), year)


@pytest.mark.parametrize(
    ("unit", "period"),
    [("month", "2026-01"), ("year", "2026"), ("eternity", "ETERNITY")],
)
@given(operator=OPERATORS, value=SCALARS)
def test_operators_are_rejected_on_matching_periods(unit, period, operator, value):
    with pytest.raises(ValueError, match="Expansion operators"):
        diagnostics.normalize_inputs({period: {operator: value}}, variable(unit), "2026")


@pytest.mark.parametrize(
    ("unit", "period"),
    [
        ("year", "0000"),
        ("year", "200٠"),
        ("month", "0000-01"),
        ("month", "200٠-01"),
        ("month", "2026-1"),
        ("month", "2026-00"),
        ("month", "2026-13"),
        ("month", "2026-01-01"),
        ("month", "2026-W01"),
        ("year", ""),
        ("year", " 2026"),
    ],
)
@given(value=st.integers())
def test_malformed_periods_are_rejected(unit, period, value):
    with pytest.raises(ValueError, match="Unsupported input period"):
        diagnostics.normalize_inputs({period: value}, variable(unit), "2026")


@pytest.mark.parametrize("unicode_year", [False, True])
@given(year=YEARS, month=MONTHS, operator=OPERATORS)
def test_expanded_and_explicit_months_are_rejected_in_either_order(
    unicode_year, year, month, operator
):
    explicit_year = year
    message = "Overlapping input periods"
    if unicode_year:
        arabic_digit = chr(ord("٠") + int(year[-1]))
        explicit_year = year[:-1] + arabic_digit
        message = "Unsupported input period"
    entries = [(year, {operator: 0}), (f"{explicit_year}-{month}", 1)]
    for order in (entries, entries[::-1]):
        with pytest.raises(ValueError, match=message):
            diagnostics.normalize_inputs(dict(order), variable("month"), year)


def tax_benefit_system():
    person = SimpleNamespace(plural="people")
    household = SimpleNamespace(
        plural="households", roles=[SimpleNamespace(key="member", plural="members")]
    )
    return SimpleNamespace(
        entities=[person, household],
        variables={"benefit": variable("month", entity=person)},
    )


@given(year=YEARS, name=st.text(min_size=1), value=SCALARS)
def test_situation_preserves_input_and_role_keys(year, name, value):
    situation = {
        "people": {name: {"benefit": {year: {"monthly_value": value}}}},
        "households": {"h": {"member": name, "members": [name]}},
    }
    before = deepcopy(situation)
    normalized = diagnostics.normalize_situation(situation, tax_benefit_system(), year)
    assert normalized["people"][name]["benefit"] == {
        f"{year}-{month:02d}": value for month in range(1, 13)
    }
    assert normalized["households"] == before["households"]
    normalized["households"]["h"]["members"].clear()
    assert situation == before


@pytest.mark.parametrize(
    ("situation", "message"),
    [
        ({"unknown_group": {}}, "Unknown entity group: unknown_group"),
        ({"people": {"p": {"unknown_variable": 0}}}, "Unknown variable: unknown_variable"),
        (
            {"households": {"h": {"benefit": 0}}},
            "benefit belongs to people, not households",
        ),
    ],
)
@given(year=YEARS)
def test_situation_errors_name_the_entity_or_variable(situation, message, year):
    with pytest.raises(ValueError, match=message):
        diagnostics.normalize_situation(situation, tax_benefit_system(), year)


@pytest.mark.parametrize(
    ("guard", "message"),
    [
        ("import", "Model imported outside snapshot"),
        ("output", "outside the snapshot"),
        ("duplicate", "Diagnostic names must be unique"),
        ("control", "'current' is reserved"),
    ],
)
@given(name=st.text(min_size=1))
def test_run_cases_refuses_invalid_batch(guard, message, name):
    with TemporaryDirectory() as directory:
        root = Path(directory)
        snapshot = root / "snapshot"
        snapshot.mkdir()
        imported = (root if guard == "import" else snapshot) / "model.py"
        output = (snapshot if guard == "output" else root) / "output.json"
        cases = [{"name": name}] * (2 if guard == "duplicate" else 1)
        controls = {"current": object()} if guard == "control" else {}
        with pytest.raises(ValueError, match=message):
            diagnostics.run_cases(
                SimpleNamespace(__file__=imported),
                cases,
                snapshot=snapshot,
                output=output,
                controls=controls,
            )
        assert not output.exists()


class Simulation:
    default_tax_benefit_system_instance = tax_benefit_system()

    def __init__(self, *, situation):
        assert situation == {}

    def calculate(self, name, period):
        if name == "fail":
            raise RuntimeError("calculation failed")
        return SimpleNamespace(tolist=lambda: [int(period)])


@given(failures=st.lists(st.sampled_from([None, "calculate", "situation"]), max_size=5))
@example(failures=["situation"])
@example(failures=["calculate", "calculate"])
def test_run_cases_records_each_failure_and_continues(failures):
    failures = [*failures, None]
    cases = []
    for index, failure in enumerate(failures):
        case = {
            "name": f"case-{index}",
            "period": "2026",
            "outputs": {"fail" if failure == "calculate" else "result": "2026"},
        }
        if failure != "situation":
            case["situation"] = {}
        cases.append(case)

    with TemporaryDirectory() as directory:
        snapshot = Path(directory) / "snapshot"
        snapshot.mkdir()
        model = SimpleNamespace(__file__=snapshot / "model.py", Simulation=Simulation)
        output = Path(directory) / "output.json"
        result = diagnostics.run_cases(model, cases, snapshot=snapshot, output=output)
        assert json.loads(output.read_text()) == result

    records = result["cases"]
    assert [record["name"] for record in records] == [case["name"] for case in cases]
    assert [record["status"] for record in records] == [
        "ERROR" if failure else "CALCULATED" for failure in failures
    ]
    assert result["errors"] == sum(failure is not None for failure in failures)
    for record, failure in zip(records, failures):
        if failure == "situation":
            assert record["raw_inputs"] is None
            assert "KeyError: 'situation'" in record["error"]
        elif failure == "calculate":
            assert "RuntimeError: calculation failed" in record["error"]
    assert records[-1]["outputs"] == {"result": {"period": "2026", "value": [2026]}}


class RecordingSimulation:
    """Record constructor arguments; an SPM output needs a national selection."""

    default_tax_benefit_system_instance = tax_benefit_system()
    calls: list[dict] = []

    def __init__(self, **kwargs):
        self.calls.append(kwargs)
        self.spm = kwargs.get("spm") or {}

    def calculate(self, name, period):
        if name == "spm_threshold" and self.spm.get("geography_kind") != "national":
            raise ValueError("County selection has no county FIPS input")
        return SimpleNamespace(tolist=lambda: [int(period)])


def run_spm_case(tmp_path, *, output="result", controls=None, **settings):
    """Run one case with no county; return its record and the Simulation arguments."""
    snapshot = tmp_path / "snapshot"
    snapshot.mkdir()
    simulation = type("Simulation", (RecordingSimulation,), {"calls": []})
    model = SimpleNamespace(__file__=snapshot / "model.py", Simulation=simulation)
    situation = {"people": {"p": {}}, "households": {"h": {"members": ["p"]}}}
    case = {
        "name": "case",
        "period": "2026",
        "situation": situation,
        "outputs": {output: "2026"},
        **settings,
    }
    path = tmp_path / "output.json"
    result = diagnostics.run_cases(
        model, [case], snapshot=snapshot, output=path, controls=controls
    )
    assert json.loads(path.read_text()) == result
    [record] = result["cases"]
    [arguments] = simulation.calls
    assert arguments.pop("situation") == situation
    return record, arguments


def test_spm_setting_reaches_the_simulation_and_the_record(tmp_path):
    spm = {"geography_kind": "national"}
    record, arguments = run_spm_case(tmp_path, spm=spm)
    assert arguments == {"spm": spm}
    assert record["spm"] == spm


def test_case_without_an_spm_setting_passes_none(tmp_path):
    record, arguments = run_spm_case(tmp_path)
    assert arguments == {}
    assert "spm" not in record


def test_control_and_spm_setting_are_both_passed(tmp_path):
    reform = object()
    spm = {"geography_kind": "national"}
    record, arguments = run_spm_case(
        tmp_path, controls={"prior_limit": reform}, control="prior_limit", spm=spm
    )
    assert arguments == {"reform": reform, "spm": spm}
    assert record["control"] == "prior_limit"
    assert record["spm"] == spm


@pytest.mark.parametrize(
    ("settings", "status"),
    [({}, "ERROR"), ({"spm": {"geography_kind": "national"}}, "CALCULATED")],
)
def test_spm_output_without_a_county_needs_national_geography(
    tmp_path, settings, status
):
    record, _ = run_spm_case(tmp_path, output="spm_threshold", **settings)
    assert record["status"] == status
