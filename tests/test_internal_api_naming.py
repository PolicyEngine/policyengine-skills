"""The catalog calls api.policyengine.org's service "the internal API", never "the Public API".

Only PolicyEngine's own servers may call ``policyengine-api`` (api.policyengine.org), so
"Public API" misdescribes it. Text and code here name it "the internal API"; "API v1"
and "API v2" name its two sets of routes where text contrasts them.

Names that exist outside this repository keep their spelling: policyengine-app-v2's
``packages/public-api-forwarding/``, ``app/src/libs/publicApiRoute/`` and its cache
namespace ``"policyengine-public-api"``, policyengine-api's ``PUBLIC_API_SERVER_CLIENT_IDS``
setting, and ``NEXT_PUBLIC_*`` variable names. The browser-guidance test's pattern keeps a
``PUBLIC_API`` alternative, because it looks for variables named that way in user code. The
prose plural "public APIs" (any library's public interface) is a different meaning.
"""

from __future__ import annotations

import importlib.util
import re
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
THIS_FILE = Path(__file__).resolve()
TEMPLATES_DIR = REPO_ROOT / "skills" / "policyengine-api-access" / "templates"

# Spellings of "public API" as a name: prose, kebab-case, snake_case, PascalCase and
# camelCase. The name starts where no letter comes before it, at a capital "P" after a
# lowercase letter ("callPublicApi"), or at "Public" after a capital ("HTTPPublicApi").
# The letters match in any case; the end is case-sensitive, so "PublicApiToken" ends at its
# capital. In code a plural is still a name ("public_apis", "PublicAPIs"). In prose any run
# of whitespace may separate the words, since Markdown and docstrings wrap "Public" and "API"
# onto separate lines, and singular "public API" is rejected on purpose, even for a library's
# public interface; only the plural "public APIs" is allowed, and its possessive ("Public
# APIs' maintainers") is not.
PUBLIC_API_NAME = re.compile(
    r"(?:(?<![A-Za-z])[Pp]|(?<=[a-z])P|(?<=[A-Z])P(?=ublic))(?i:ublic)"
    r"(?:(?i:[-_]?api)s?(?![a-z])|(?i:\s+api)(?:(?![a-z])|s(?=[\w'\u2019])))"
)
EXTERNAL_LITERALS = (
    "packages/public-api-forwarding",
    "publicApiRoute",
    '"policyengine-public-api"',
    "PUBLIC_API_SERVER_CLIENT_IDS",
    # The browser-guidance test's pattern for variable names in user code.
    "|PUBLIC_API|",
)
NEXT_PUBLIC_VARIABLE = re.compile(r"NEXT_PUBLIC_API\w*")


def tracked_text_files() -> list[Path]:
    listing = subprocess.run(
        ["git", "ls-files"], cwd=REPO_ROOT, check=True, capture_output=True, text=True
    ).stdout.splitlines()
    files = []
    for relative_path in listing:
        path = REPO_ROOT / relative_path
        if path.resolve() == THIS_FILE or not path.is_file():
            continue
        try:
            path.read_text()
        except UnicodeDecodeError:
            continue
        files.append(path)
    return files


def public_api_names(text: str) -> list[str]:
    for literal in EXTERNAL_LITERALS:
        text = text.replace(literal, "")
    text = NEXT_PUBLIC_VARIABLE.sub("", text)
    return [match.group(0) for match in PUBLIC_API_NAME.finditer(text)]


def test_naming_check_finds_each_spelling_and_allows_external_literals() -> None:
    for offending in (
        "the Public API",
        "public API",
        "public-api-token",
        "public_api_token.py",
        "PublicApiTokenProvider",
        "call_public_api",
        "test_weekly_check_counts_the_public_apis_release",
        "call the Public\nAPI too",
        "the Public\n   API",
        "the Public  API",
        "the Public APIs' maintainers",
        "callPublicApi(",
        "usePublicApiToken",
        "getPublicAPI",
        "public_apis",
        "callPublicApis()",
        "publicApis",
        "PublicAPIs",
        "HTTPPublicApi",
    ):
        assert public_api_names(offending), offending
    for allowed in (
        "type hints on public APIs",
        "`packages/public-api-forwarding/src/accessToken.ts`",
        "`app/src/libs/publicApiRoute/allowList.ts`",
        'getCache({ namespace: "policyengine-public-api" })',
        "PUBLIC_API_SERVER_CLIENT_IDS",
        "NEXT_PUBLIC_API_URL",
        "the internal API",
    ):
        assert not public_api_names(allowed), allowed


def test_no_tracked_file_calls_the_service_the_public_api() -> None:
    offenders = {
        str(path.relative_to(REPO_ROOT)): names
        for path in tracked_text_files()
        if (names := public_api_names(path.read_text()))
    }
    assert not offenders, offenders


def test_no_tracked_file_is_named_for_the_public_api() -> None:
    listing = subprocess.run(
        ["git", "ls-files"], cwd=REPO_ROOT, check=True, capture_output=True, text=True
    ).stdout.splitlines()
    assert not [name for name in listing if public_api_names(name)]


def test_no_tracked_file_says_the_internal_apis_model() -> None:
    # API v2's `/v2/` routes are part of the internal API and run a model release of their
    # own, so the release the economy comparison uses is API v1's.
    offenders = [
        str(path.relative_to(REPO_ROOT))
        for path in tracked_text_files()
        if re.search(
            r"(?i)internal\s+API's\s+(?:model|standard\s+economy|economy\s+result)", path.read_text()
        )
    ]
    assert not offenders, offenders


def test_model_version_check_names_api_v1s_release() -> None:
    # API v2's simulation service sets its model release separately, so the bundle the
    # check compares against is the one API v1 runs.
    tools = " ".join((REPO_ROOT / "skills/policyengine-tools/SKILL.md").read_text().split())
    assert "API v1 runs the bundle its `policyengine` pin names" in tools
    assert "- API v1 keeps up: the release the dashboard API's metadata reports" in tools
    assert "the internal API runs the bundle" not in tools
    assert "the internal API keeps up" not in tools


def test_contributed_reforms_wait_for_both_api_v1_and_api_v2s_models() -> None:
    # The dashboard API's economy comparison runs on API v1 and its household calculations on
    # API v2, whose model release is set separately, so Pattern B needs the reform in both.
    tools = " ".join((REPO_ROOT / "skills/policyengine-tools/SKILL.md").read_text().split())
    assert "The dashboard then uses B once both API v1's and API v2's models include it." in tools
    planner = (REPO_ROOT / "targets/claude/agents/dashboard/dashboard-planner.md").read_text()
    assert "the plan uses `policyengine-api` once both API v1's and API v2's models include it" in planner
    assert "once API v1's model includes it" not in tools + planner


def test_routes_contrasted_with_api_v2_are_named_api_v1s() -> None:
    builder = (REPO_ROOT / "targets/claude/agents/dashboard/backend-builder.md").read_text()
    assert "forwards the other operations to API v1's routes, and household calculations to API v2" in builder
    access = (REPO_ROOT / "skills/policyengine-api-access/SKILL.md").read_text()
    assert "- policyengine-api — the internal API's API v1 endpoints, and API v2's household calculations" in access


def test_token_template_is_named_for_the_internal_api() -> None:
    template = TEMPLATES_DIR / "internal_api_token.py"
    assert template.is_file()
    assert not (TEMPLATES_DIR / "public_api_token.py").exists()
    spec = importlib.util.spec_from_file_location("internal_api_token", template)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules["internal_api_token"] = module
    try:
        spec.loader.exec_module(module)
    finally:
        del sys.modules["internal_api_token"]
    for name in (
        "InternalApiSettings",
        "InternalApiSettingsError",
        "InternalApiTokenProvider",
        "InternalApiTokenError",
        "call_internal_api",
    ):
        assert hasattr(module, name), name
    template_text = template.read_text()
    assert '"internal-api-token"' in template_text
    assert 'add_local_python_source("internal_api_token")' in template_text
