"""Exercise US presets through the model using synthetic households."""

import pytest

pytest.importorskip("policyengine_us")

from policyengine_core.reforms import Reform
from policyengine_us import Simulation

from scripts.presets import load_preset


@pytest.fixture(scope="module")
def arpa_ctc_reform():
    return Reform.from_dict(load_preset("arpa-ctc-restoration")["reform_dict"])


def test_arpa_ctc_includes_age_17_and_excludes_age_18(arpa_ctc_reform):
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
    simulation = Simulation(situation=situation, reform=arpa_ctc_reform)

    assert simulation.calculate("ctc_qualifying_child", year).tolist() == [
        False,
        True,
        False,
    ]
    assert simulation.calculate("refundable_ctc", year).item() == 3_000


@pytest.mark.parametrize(
    ("income", "child_ages", "expected_credit"),
    [
        # $3,600 for age 5 plus $3,000 for age 6 = $6,600 refundable at zero earnings.
        pytest.param(0, (5, 6), 6_600, id="zero-earnings-ages-5-and-6"),
        # $3,600 - $50 × (($120,500 - $112,500) / $1,000) = $3,200.
        pytest.param(120_500, (5,), 3_200, id="partial-arpa-phase-down"),
        # $150,000 exceeds $112,500 + ($1,400 / $50) × $1,000 = $140,500
        # and is below the $200,000 ordinary threshold. $3,600 - $1,400 = $2,200.
        pytest.param(150_000, (5,), 2_200, id="full-arpa-phase-down"),
    ],
)
def test_arpa_ctc_restoration_2026_head_of_household(
    arpa_ctc_reform, income, child_ages, expected_credit
):
    year = 2026
    children = {
        f"child_{index}": {"age": {year: age}} for index, age in enumerate(child_ages)
    }
    situation = {
        "people": {
            "parent": {"age": {year: 40}, "employment_income": {year: income}},
            **children,
        },
        "tax_units": {
            "unit": {
                "members": ["parent", *children],
                "filing_status": {year: "HEAD_OF_HOUSEHOLD"},
            },
        },
    }
    simulation = Simulation(situation=situation, reform=arpa_ctc_reform)

    assert simulation.calculate("refundable_ctc", year).item() == expected_credit


@pytest.fixture(scope="module")
def obbba_salt_reform():
    # Start with different policy so a missing override cannot inherit the
    # expected answer from the installed model's current-law parameters.
    salt = "gov.irs.deductions.itemized.salt_and_real_estate"
    period = "2026-01-01.2030-12-31"
    baseline = Reform.from_dict(
        {
            f"{salt}.cap.SEPARATE": {period: 25_000},
            f"{salt}.cap.SINGLE": {period: 50_000},
            f"{salt}.phase_out.in_effect": {
                "2026-01-01.2029-12-31": False,
                "2030-01-01.2030-12-31": True,
            },
            f"{salt}.phase_out.rate": {period: 0.40},
            f"{salt}.phase_out.threshold.SEPARATE": {period: 300_000},
            f"{salt}.phase_out.threshold.SINGLE": {period: 550_000},
            f"{salt}.phase_out.separate_fraction": {period: 1.0},
            f"{salt}.phase_out.floor.applies": {period: False},
            f"{salt}.phase_out.floor.amount.SEPARATE": {period: 8_000},
            f"{salt}.phase_out.floor.amount.SINGLE": {period: 12_000},
        }
    )
    preset = Reform.from_dict(load_preset("obbba-salt-bump")["reform_dict"])
    return baseline, preset


@pytest.mark.parametrize(
    ("filing_status", "year", "income", "expected_cap"),
    [
        # 2026 reduces the $20,200 cap by half of 30% of ($320,000 - $252,500).
        pytest.param(
            "SEPARATE", 2026, 320_000, pytest.approx(10_075), id="separate-phase-down"
        ),
        pytest.param("SEPARATE", 2026, 360_000, pytest.approx(5_000), id="separate-floor"),
        pytest.param(
            "SEPARATE", 2030, 360_000, pytest.approx(5_000), id="separate-cap-reset"
        ),
        # $40,400 - 30% × ($600,000 - $505,000) = $11,900.
        pytest.param(
            "SINGLE", 2026, 600_000, pytest.approx(11_900, abs=0.05), id="single-phase-down"
        ),
        # At $700,000, the reduction would take the cap below the $10,000 floor.
        pytest.param(
            "SINGLE", 2026, 700_000, pytest.approx(10_000, abs=0.05), id="single-floor"
        ),
        # $41,212.04 - 30% × ($600,000 - $515,150.50) = $15,757.19.
        pytest.param(
            "SINGLE", 2028, 600_000, pytest.approx(15_757.19, abs=0.05), id="single-2028-phase-down"
        ),
        # The $10,000 cap applies at every income in 2030.
        pytest.param(
            "SINGLE", 2030, 600_000, pytest.approx(10_000, abs=0.05), id="single-cap-reset"
        ),
    ],
)
def test_obbba_salt_cap(obbba_salt_reform, filing_status, year, income, expected_cap):
    situation = {
        "people": {
            "filer": {"age": {year: 40}, "employment_income": {year: income}},
        },
        "tax_units": {
            "unit": {
                "members": ["filer"],
                "filing_status": {year: filing_status},
            },
        },
    }
    simulation = Simulation(situation=situation, reform=obbba_salt_reform)

    assert simulation.calculate("salt_cap", year).item() == expected_cap
