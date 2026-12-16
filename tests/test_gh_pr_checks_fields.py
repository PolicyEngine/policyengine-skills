"""Keep documented gh pr checks commands compatible with the CLI."""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FIELDS = {
    "bucket", "completedAt", "description", "event", "link",
    "name", "startedAt", "state", "workflow",
}
CHECKS = re.compile(
    r"\bgh\s+pr\s+checks\b[^\n;|&`]*?\s--json(?:=|\s+)['\"]?"
    r"([\w.-]+(?:,\s*[\w.-]+)*)"
)


def test_gh_pr_checks_fields():
    errors = []
    for directory in ("skills", "targets"):
        for path in (ROOT / directory).rglob("*"):
            if path.is_file():
                text = path.read_text(errors="replace").replace("\\\n", "")
                for fields in CHECKS.findall(text):
                    invalid = set(re.split(r",\s*", fields)) - FIELDS
                    if invalid:
                        errors.append(f"{path.relative_to(ROOT)}: {sorted(invalid)}")
    assert not errors, "\n".join(errors)
