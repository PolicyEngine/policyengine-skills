"""Exercise US presets through the model using synthetic households."""

import pytest

pytest.importorskip("policyengine_us")

from policyengine_core.reforms import Reform
from policyengine_us import Simulation

from scripts.presets import load_preset


def test_arpa_ctc_includes_age_17_and_excludes_age_18():
    year = 2026
    situation = {
        "people": {
            "parent": {"age": {year: 40}},
            "age_17": {"age": {year: 17}},
            "age_18": {"age": {year: 18}},
        },
        "tax_units": {
            "unit": {
                "members": ["parent", "age_17", "age_18"],
                "filing_status": {year: "HEAD_OF_HOUSEHOLD"},
            },
        },
    }
    reform = Reform.from_dict(load_preset("arpa-ctc-restoration")["reform_dict"])
    simulation = Simulation(situation=situation, reform=reform)

    assert simulation.calculate("ctc_qualifying_child", year).tolist() == [
        False,
        True,
        False,
    ]
    assert simulation.calculate("refundable_ctc", year).item() == 3_000


@pytest.fixture(scope="module")
def separate_salt_reform():
    # Start with different policy so a missing override cannot inherit the
    # expected answer from the installed model's current-law parameters.
    salt = "gov.irs.deductions.itemized.salt_and_real_estate"
    period = "2026-01-01.2030-12-31"
    baseline = Reform.from_dict(
        {
            f"{salt}.cap.SEPARATE": {period: 25_000},
            f"{salt}.phase_out.in_effect": {
                "2026-01-01.2029-12-31": False,
                "2030-01-01.2030-12-31": True,
            },
            f"{salt}.phase_out.rate": {period: 0.40},
            f"{salt}.phase_out.threshold.SEPARATE": {period: 300_000},
            f"{salt}.phase_out.separate_fraction": {period: 1.0},
            f"{salt}.phase_out.floor.applies": {period: False},
            f"{salt}.phase_out.floor.amount.SEPARATE": {period: 8_000},
        }
    )
    preset = Reform.from_dict(load_preset("obbba-salt-bump")["reform_dict"])
    return baseline, preset


@pytest.mark.parametrize(
    ("year", "income", "expected_cap"),
    [
        # 2026 reduces the $20,200 cap by half of 30% of ($320,000 - $252,500).
        pytest.param(2026, 320_000, 10_075, id="separate-phase-down"),
        pytest.param(2026, 360_000, 5_000, id="separate-floor"),
        pytest.param(2030, 360_000, 5_000, id="separate-cap-reset"),
    ],
)
def test_obbba_salt_cap(separate_salt_reform, year, income, expected_cap):
    situation = {
        "people": {
            "filer": {"age": {year: 40}, "employment_income": {year: income}},
        },
        "tax_units": {
            "unit": {
                "members": ["filer"],
                "filing_status": {year: "SEPARATE"},
            },
        },
    }
    simulation = Simulation(situation=situation, reform=separate_salt_reform)

    assert simulation.calculate("salt_cap", year).item() == pytest.approx(expected_cap)
