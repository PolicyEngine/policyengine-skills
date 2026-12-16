"""The parameter-locator agent must name bracket parameters as the model does.

PolicyEngine names a bracket of a scale parameter by writing the index straight
after the scale's own name: ``gov.irs.credits.ctc.amount.arpa[0].amount``. The
model has no ``brackets`` step in that name, so
``gov.irs.credits.ctc.amount.arpa.brackets[0].amount`` names nothing. The one
exception is a scale that is itself called ``brackets``, such as
``gov.irs.income.amt.brackets``, whose first bracket's rate is
``gov.irs.income.amt.brackets[0].rate``.

The agent copies the names its instructions show, and ``/analyze-policy`` and
``/text-to-reform`` pass them on, so the instructions must show only names the
model has.

A parameter name here is text that starts with ``gov.``, or with ``brackets[``
where no dot comes before it, up to the first character that can't be in a
name. A placeholder in braces, such as ``{state}`` or ``{filing}``, stands for
any one part of a name.
"""

from __future__ import annotations

import re
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
PARAMETER_LOCATOR = REPO_ROOT / "targets" / "claude" / "agents" / "parameter-locator.md"

# The policyengine-us scales that are themselves called ``brackets``: the same
# 8 in policyengine-us 2.2.3 and 2.224.32. The repository installs no country
# model, so the test lists them instead of reading them from policyengine-us.
SCALES_CALLED_BRACKETS = (
    "gov.irs.income.amt",
    "gov.contrib.aca.ptc_700_fpl_cliff",
    "gov.contrib.aca.ptc_additional_bracket",
    "gov.contrib.aca.ptc_simplified_bracket",
    "gov.contrib.states.ky.hb13",
    "gov.contrib.states.ky.hb152",
    "gov.contrib.states.ri.high_earner_tax",
    "gov.contrib.states.va.hb979",
)

PLACEHOLDER = re.compile(r"\{[^{}\n]*\}")
NAME_PART = r"(?:[A-Za-z0-9_.\[\]]|\{[^{}\n]*\})"
PARAMETER_NAME = re.compile(
    rf"(?<![A-Za-z0-9_])gov\.{NAME_PART}*"
    rf"|(?<![A-Za-z0-9_.])brackets\[{NAME_PART}*"
)
# A ``brackets[`` step: at the start of a name, or straight after a dot.
BRACKETS_STEP = re.compile(r"(?:^|\.)brackets\[")


def parameter_names(text: str) -> list[tuple[int, str]]:
    """Return each parameter name in ``text`` with its text row number."""
    return [
        (row_number, match.group(0).rstrip("."))
        for row_number, row in enumerate(text.splitlines(), start=1)
        for match in PARAMETER_NAME.finditer(row)
    ]


def scale_pattern(scale_name: str) -> re.Pattern[str]:
    """Match the model's scale names that ``scale_name`` can stand for.

    Each placeholder in braces stands for any one part of a name.
    """
    pieces = PLACEHOLDER.split(scale_name)
    return re.compile(r"[^.\[\]]+".join(re.escape(piece) for piece in pieces))


def is_scale_called_brackets(scale_name: str) -> bool:
    pattern = scale_pattern(scale_name)
    return any(pattern.fullmatch(scale) for scale in SCALES_CALLED_BRACKETS)


def names_brackets_unlike_the_model(name: str) -> bool:
    """True when a ``brackets[`` step in ``name`` follows no scale called ``brackets``."""
    for step in BRACKETS_STEP.finditer(name):
        if not is_scale_called_brackets(name[: step.start()]):
            return True
    return False


def test_parameter_locator_names_brackets_as_the_model_does():
    names = parameter_names(PARAMETER_LOCATOR.read_text())
    assert names, f"no parameter names found in {PARAMETER_LOCATOR.name}"

    wrong_names = [
        f"{PARAMETER_LOCATOR.name}:{row_number}: {name}"
        for row_number, name in names
        if names_brackets_unlike_the_model(name)
    ]
    assert not wrong_names, (
        "Write the bracket index straight after the scale's name, as in "
        "scale[N].rate; write .brackets[N] only after a scale that is itself "
        "called brackets, such as gov.irs.income.amt.brackets[0].rate:\n"
        + "\n".join(wrong_names)
    )
