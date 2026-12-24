"""The policyengine-api-access skill: where it is listed, what it teaches, and its token template.

The skill tells dashboard developers and agents how to reach the Public API
(api.policyengine.org) once it serves only PolicyEngine's servers: pages use
www.policyengine.org's dashboard API through ``@policyengine/api-client``, and
servers send their own Auth0 client-credentials token. The operation paths,
header names, tenants and refusal bodies below are copied from merged code in
PolicyEngine/policyengine-app-v2 (``website/src/app/api/``,
``website/src/lib/dashboardApi/``, ``packages/public-api-forwarding/`` and
``packages/api-client/``) and PolicyEngine/policyengine-api
(``policyengine_api/request_caller.py``,
``policyengine_api/libs/server_credentials.py``), so an edit to the skill
cannot drift from them unnoticed.

``templates/public_api_token.py`` is the token cache servers copy. Its tests
use a fake opener and a dict as the shared store, so they never call Auth0 or
the Public API.

The economy comparison's start (``POST /api/economy/compare``), its read by
report and run, and ``@policyengine/api-client`` 0.3.0 are the exception: they
follow task E8 · 8 of the API v2 migration, read from its design and its branch
before it merged.
"""

from __future__ import annotations

import http.server
import importlib.util
import json
import re
import subprocess
import sys
import threading
import urllib.error
from pathlib import Path
from types import ModuleType

import pytest
import yaml

REPO_ROOT = Path(__file__).resolve().parent.parent
SKILL_NAME = "policyengine-api-access"
SKILL_DIR = REPO_ROOT / "skills" / SKILL_NAME
SKILL_FILE = SKILL_DIR / "SKILL.md"
TOKEN_TEMPLATE = SKILL_DIR / "templates" / "public_api_token.py"

# Bundles whose users build dashboards or tools, or call the Public API.
# analysis-tools is the bundle the create-dashboard workflow installs.
BUNDLES_WITH_SKILL = (
    "analysis-tools",
    "api-development",
    "app-development",
    "complete",
    "dashboard-builder",
)

DASHBOARD_API_OPERATIONS = (
    "POST /api/household/calculate",
    "POST /api/economy/compare",
    "GET /api/economy/compare",
    "GET /api/metadata/{country}",
    "GET /api/metadata/v2/{path}",
)
# The client exports the skill names. Each must be in @policyengine/api-client
# 0.3.0, which E8 · 8 publishes without createPolicy and getEconomyComparison;
# E8 · 3 added the five catalog reads in 0.2.0. These tests read the skill, not
# the package.
API_CLIENT_METHODS = (
    "createPolicyEngineApiClient",
    "calculateHousehold",
    "compareEconomy",
    "getMetadata",
    "getVariables",
    "getParameterChildren",
    "getParameters",
    "getDynamicParameters",
    "getParameterSearchFile",
    "PolicyEngineApiError",
    "EconomyComparisonTimeoutError",
)
SERVER_CONTRACT_FACTS = (
    "Authorization: Bearer",
    "PolicyEngine-User-Authorization",
    "PolicyEngine-Unauthenticated-User",
    "policyengine-api.uk.auth0.com",
    "policyengine-api-staging.uk.auth0.com",
    "https://api.policyengine.org/",
    "https://staging-api.policyengine.org/",
    "internal_api:access",
    "POLICYENGINE_API_URL",
    "POLICYENGINE_API_AUTH0_DOMAIN",
    "POLICYENGINE_API_AUTH0_AUDIENCE",
    "POLICYENGINE_API_AUTH0_CLIENT_ID",
    "POLICYENGINE_API_AUTH0_CLIENT_SECRET",
    "vercel env pull",
    '{"status":"error","message":"Authentication is required"}',
    '{"status":"error","message":"Authentication is unavailable"}',
    "Pages on this origin may not call the dashboard API.",
    "appZoneRoutes.ts",
    "*-policy-engine.vercel.app",
)
HANDLED_STATUSES = ("401", "403", "429", "503")


def skill_text() -> str:
    assert SKILL_FILE.is_file(), f"{SKILL_FILE.relative_to(REPO_ROOT)} is missing"
    return SKILL_FILE.read_text()


def skill_frontmatter() -> dict:
    text = skill_text()
    match = re.match(r"\A---\n(.*?)\n---\n", text, re.DOTALL)
    assert match, "SKILL.md has no YAML frontmatter"
    return yaml.safe_load(match.group(1))


def test_frontmatter_names_the_skill_and_its_category() -> None:
    frontmatter = skill_frontmatter()
    assert frontmatter["name"] == SKILL_NAME
    assert frontmatter["metadata"]["category"] == "apps"
    description = frontmatter["description"]
    assert len(description) <= 1024
    for trigger in ("api.policyengine.org", "dashboard", "@policyengine/api-client"):
        assert trigger in description, f"description lacks the trigger {trigger!r}"


@pytest.mark.parametrize("bundle_name", BUNDLES_WITH_SKILL)
def test_bundle_ships_the_skill(bundle_name: str) -> None:
    bundle = json.loads((REPO_ROOT / "bundles" / f"{bundle_name}.json").read_text())
    assert f"./skills/{SKILL_NAME}" in bundle["skills"]


def test_catalog_lists_the_skill() -> None:
    catalog = (REPO_ROOT / "skills" / "README.md").read_text()
    assert f"| **{SKILL_NAME}** |" in catalog


def test_wrapper_build_ships_the_skill_and_template(tmp_path: Path) -> None:
    output_dir = tmp_path / "policyengine-claude"
    subprocess.run(
        [
            sys.executable,
            str(REPO_ROOT / "scripts" / "build_claude_wrapper.py"),
            "--source-root",
            str(REPO_ROOT),
            "--output-root",
            str(output_dir),
        ],
        check=True,
    )
    assert (output_dir / "skills" / SKILL_NAME / "SKILL.md").is_file()
    assert (output_dir / "skills" / SKILL_NAME / "templates" / "public_api_token.py").is_file()
    manifest = json.loads((output_dir / ".claude-plugin" / "marketplace.json").read_text())
    plugins_with_skill = {
        plugin["name"]
        for plugin in manifest["plugins"]
        if f"./skills/{SKILL_NAME}" in plugin.get("skills", [])
    }
    assert plugins_with_skill == set(BUNDLES_WITH_SKILL)


@pytest.mark.parametrize("operation", DASHBOARD_API_OPERATIONS)
def test_skill_names_each_dashboard_api_operation(operation: str) -> None:
    assert operation in skill_text()


@pytest.mark.parametrize("name", API_CLIENT_METHODS)
def test_skill_names_the_browser_client_exports(name: str) -> None:
    assert name in skill_text()


@pytest.mark.parametrize("fact", SERVER_CONTRACT_FACTS)
def test_skill_states_the_server_contract(fact: str) -> None:
    assert fact in skill_text()


@pytest.mark.parametrize("status_code", HANDLED_STATUSES)
def test_skill_says_how_to_handle_each_refusal(status_code: str) -> None:
    error_section = skill_text().split("## Errors", 1)
    assert len(error_section) == 2, "SKILL.md has no '## Errors' section"
    assert re.search(rf"^\| {status_code} ", error_section[1], re.MULTILINE), (
        f"the errors table has no row for {status_code}"
    )


def test_skill_points_servers_at_the_token_template() -> None:
    assert "templates/public_api_token.py" in skill_text()


def test_getting_a_client_gives_access_through_the_auth0_grant() -> None:
    # api.policyengine.org accepts a server whose token holds internal_api:access, and its
    # team-report routes also need team_reports:write. The step that held back the server's
    # deployment is gone, and a token issued before the grant changed is dropped or left to
    # expire.
    steps = single_spaced(section_text(SKILL_FILE, "### Getting a client"))
    assert "`internal_api:access`" in steps
    assert "`team_reports:write`" in steps
    assert "Only then deploy" not in steps
    assert "24 hours" in steps


# --- templates/public_api_token.py -----------------------------------------


def load_token_module() -> ModuleType:
    assert TOKEN_TEMPLATE.is_file(), f"{TOKEN_TEMPLATE.relative_to(REPO_ROOT)} is missing"
    spec = importlib.util.spec_from_file_location("public_api_token", TOKEN_TEMPLATE)
    module = importlib.util.module_from_spec(spec)
    # dataclasses resolves the module's annotations through sys.modules.
    sys.modules["public_api_token"] = module
    spec.loader.exec_module(module)
    return module


class FakeResponse:
    def __init__(self, status_code: int, body: dict) -> None:
        self.status = status_code
        self._body = json.dumps(body).encode()

    def read(self) -> bytes:
        return self._body

    def __enter__(self) -> FakeResponse:
        return self

    def __exit__(self, *exc_info: object) -> None:
        return None


class RecordingOpener:
    """Answers token requests with fresh tokens and Public API requests with 200."""

    def __init__(self, token_lifetime_seconds: int = 86_400) -> None:
        self.token_lifetime_seconds = token_lifetime_seconds
        self.token_requests: list[dict] = []
        self.api_requests: list[tuple[str, str, str | None]] = []
        self.refuse_next_api_requests = 0

    def open(self, request, timeout=None):  # noqa: ANN001 - urllib's opener signature
        if request.full_url.endswith("/oauth/token"):
            self.token_requests.append(json.loads(request.data))
            return FakeResponse(
                200,
                {
                    "access_token": f"token-{len(self.token_requests)}",
                    "expires_in": self.token_lifetime_seconds,
                    "token_type": "Bearer",
                },
            )
        self.api_requests.append(
            (request.get_method(), request.full_url, request.get_header("Authorization"))
        )
        if self.refuse_next_api_requests > 0:
            self.refuse_next_api_requests -= 1
            raise urllib.error.HTTPError(
                request.full_url,
                401,
                "Unauthorized",
                {"WWW-Authenticate": "Bearer"},
                None,
            )
        return FakeResponse(200, {"status": "ok", "message": None, "result": {}})


class Clock:
    def __init__(self, start: float = 1_000_000.0) -> None:
        self.now = start

    def __call__(self) -> float:
        return self.now


def make_settings(token_module: ModuleType, api_url: str = "https://api.example.test"):
    return token_module.PublicApiSettings.from_environment(
        {
            "POLICYENGINE_API_URL": api_url,
            "POLICYENGINE_API_AUTH0_DOMAIN": "tenant.example.test",
            "POLICYENGINE_API_AUTH0_AUDIENCE": "https://audience.example.test/",
            "POLICYENGINE_API_AUTH0_CLIENT_ID": "placeholder-client-id",
            "POLICYENGINE_API_AUTH0_CLIENT_SECRET": "placeholder-client-secret",
        }
    )


def test_template_requests_one_token_for_many_requests() -> None:
    token_module = load_token_module()
    opener = RecordingOpener()
    tokens = token_module.PublicApiTokenProvider(
        make_settings(token_module), shared_store={}, clock=Clock(), opener=opener
    )
    assert [tokens.access_token() for _ in range(5)] == ["token-1"] * 5
    assert len(opener.token_requests) == 1
    assert opener.token_requests[0] == {
        "grant_type": "client_credentials",
        "client_id": "placeholder-client-id",
        "client_secret": "placeholder-client-secret",
        "audience": "https://audience.example.test/",
    }


def test_template_shares_one_token_between_instances() -> None:
    token_module = load_token_module()
    shared_store: dict = {}
    opener = RecordingOpener()
    first_instance = token_module.PublicApiTokenProvider(
        make_settings(token_module), shared_store=shared_store, clock=Clock(), opener=opener
    )
    second_instance = token_module.PublicApiTokenProvider(
        make_settings(token_module), shared_store=shared_store, clock=Clock(), opener=opener
    )
    assert first_instance.access_token() == second_instance.access_token() == "token-1"
    assert len(opener.token_requests) == 1
    assert "placeholder-client-secret" not in json.dumps(shared_store)


def test_template_replaces_the_token_five_minutes_before_it_expires() -> None:
    token_module = load_token_module()
    clock = Clock()
    opener = RecordingOpener(token_lifetime_seconds=86_400)
    tokens = token_module.PublicApiTokenProvider(
        make_settings(token_module), shared_store={}, clock=clock, opener=opener
    )
    assert tokens.access_token() == "token-1"
    clock.now += 86_400 - 301
    assert tokens.access_token() == "token-1"
    clock.now += 2
    assert tokens.access_token() == "token-2"


def test_template_raises_a_refused_request_without_requesting_another_token() -> None:
    # A 401 means the client's grant lacks internal_api:access, or its tenant or
    # audience is wrong; a new token carries the same grant and would be refused too,
    # and each one counts against the tenant's monthly machine-to-machine allowance
    # (app-v2's forwarder never retries).
    token_module = load_token_module()
    opener = RecordingOpener()
    opener.refuse_next_api_requests = 3
    shared_store: dict = {}
    tokens = token_module.PublicApiTokenProvider(
        make_settings(token_module), shared_store=shared_store, clock=Clock(), opener=opener
    )
    for _ in range(3):
        with pytest.raises(urllib.error.HTTPError) as refusal:
            token_module.call_public_api(tokens, "POST", "/v2/household-calculations", {"household": {}})
        assert refusal.value.code == 401
    assert len(opener.token_requests) == 1
    assert [header for _, _, header in opener.api_requests] == ["Bearer token-1"] * 3
    assert tokens.access_token() == "token-1"


def test_template_turns_a_redirected_token_request_into_an_error() -> None:
    token_module = load_token_module()

    class RedirectingTokenEndpoint(RecordingOpener):
        def open(self, request, timeout=None):  # noqa: ANN001 - urllib's opener signature
            raise urllib.error.HTTPError(
                request.full_url, 307, "Temporary Redirect", {"Location": "https://elsewhere.test/"}, None
            )

    shared_store: dict = {}
    tokens = token_module.PublicApiTokenProvider(
        make_settings(token_module), shared_store=shared_store, clock=Clock(), opener=RedirectingTokenEndpoint()
    )
    with pytest.raises(token_module.PublicApiTokenError, match="307"):
        tokens.access_token()
    assert shared_store == {}
    # By default the provider uses the opener that refuses every redirect.
    assert token_module.PublicApiTokenProvider(make_settings(token_module)).opener is token_module.NO_REDIRECT_OPENER


def test_template_refuses_partial_settings() -> None:
    token_module = load_token_module()
    with pytest.raises(token_module.PublicApiSettingsError):
        token_module.PublicApiSettings.from_environment(
            {"POLICYENGINE_API_URL": "https://api.example.test"}
        )


class RedirectingHandler(http.server.BaseHTTPRequestHandler):
    requested_paths: list[str] = []

    def do_GET(self) -> None:  # noqa: N802 - http.server's method name
        RedirectingHandler.requested_paths.append(self.path)
        self.send_response(307)
        self.send_header("Location", "/elsewhere")
        self.end_headers()

    def log_message(self, *args: object) -> None:
        return None


def test_template_never_follows_a_redirect() -> None:
    token_module = load_token_module()
    RedirectingHandler.requested_paths = []
    server = http.server.HTTPServer(("127.0.0.1", 0), RedirectingHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        api_url = f"http://127.0.0.1:{server.server_address[1]}"
        tokens = token_module.PublicApiTokenProvider(
            make_settings(token_module, api_url=api_url),
            shared_store={},
            clock=Clock(),
            opener=RecordingOpener(),
        )
        tokens.access_token()
        with pytest.raises(urllib.error.HTTPError) as refusal:
            token_module.call_public_api(
                tokens, "GET", "/us/metadata", opener=token_module.NO_REDIRECT_OPENER
            )
        assert refusal.value.code == 307
        assert RedirectingHandler.requested_paths == ["/us/metadata"]
    finally:
        server.shutdown()
        server.server_close()


def test_skill_describes_the_dashboard_api_firewall_refusal() -> None:
    # Vercel's firewall rules on www.policyengine.org (tracker 2.3 · 6), observed in
    # production on 2026-11-10: over a limit it answers 429 itself, as text/plain
    # "Too Many Requests", with no Retry-After and no CORS headers.
    text = skill_text()
    for fact in (
        "fixed 60-second windows",
        "Too Many Requests",
        "no `Retry-After`",
        "no CORS headers",
        "`RATE_LIMIT_WAIT_MILLISECONDS`",
    ):
        assert fact in text, fact
    # The merged client (PolicyEngine/policyengine-app-v2#1543, in the first publish)
    # exports RATE_LIMIT_WAIT_MILLISECONDS and does not count 429s as gateway failures.
    assert "DEFAULT_RATE_LIMIT_WAIT_MILLISECONDS" not in text
    assert "count the 429" not in text
    error_rows = [row for row in text.split("## Errors", 1)[1].splitlines() if row.startswith("| 429 ")]
    assert len(error_rows) == 2, "the errors table needs a 429 row for the firewall and one for the load balancer"


def test_dashboard_manifest_lists_the_skill() -> None:
    # tests/pipeline/test_when_to_use_guide.py reads skill IDs from this committed
    # file, so a guide that names the skill fails until the manifest is rebuilt.
    manifest = json.loads((REPO_ROOT / "dashboard" / "src" / "data" / "manifest.json").read_text())
    matches = [entry for entry in manifest["artifacts"] if entry["kind"] == "skill" and entry["id"] == SKILL_NAME]
    assert len(matches) == 1, f"dashboard/src/data/manifest.json lists {SKILL_NAME} {len(matches)} times"
    artifact = matches[0]
    assert artifact["path"] == f"skills/{SKILL_NAME}/SKILL.md"
    assert sorted(artifact["bundles"]) == sorted(BUNDLES_WITH_SKILL)


def test_errors_table_tells_a_refused_server_token_from_a_refused_user_token() -> None:
    # API v1's user routes answer an invalid or expired forwarded
    # PolicyEngine-User-Authorization token with their own 401 and
    # WWW-Authenticate: Bearer error="invalid_token"; the server's own token is
    # refused with a plain "WWW-Authenticate: Bearer".
    errors = skill_text().split("## Errors", 1)[1]
    rows_401 = [row for row in errors.splitlines() if row.startswith("| 401 ")]
    assert len(rows_401) == 2, "the errors table needs a 401 row for each credential"
    assert any('error="invalid_token"' in row and "PolicyEngine-User-Authorization" in row for row in rows_401)
    assert not any("retry once with a new" in row for row in rows_401)


# --- Review round 2 ------------------------------------------------------------


def test_template_modal_wiring_adds_the_module_to_the_image() -> None:
    # Modal 1.0 stopped copying imported local modules into containers, so the
    # image must add the template's module, or the function fails at start.
    token_module = load_token_module()
    docstring = token_module.__doc__
    assert 'add_local_python_source("public_api_token")' in docstring
    assert "image=" in docstring


def test_template_settings_never_print_the_client_secret() -> None:
    token_module = load_token_module()
    settings = make_settings(token_module)
    assert "placeholder-client-secret" not in repr(settings)
    assert settings.client_secret == "placeholder-client-secret"


def test_template_keeps_working_when_the_shared_store_fails() -> None:
    token_module = load_token_module()

    class FailingStore:
        def get(self, key, default=None):  # noqa: ANN001, ANN201
            raise ConnectionError("store unavailable")

        def __setitem__(self, key, value):  # noqa: ANN001
            raise ConnectionError("store unavailable")

    opener = RecordingOpener()
    tokens = token_module.PublicApiTokenProvider(
        make_settings(token_module), shared_store=FailingStore(), clock=Clock(), opener=opener
    )
    assert [tokens.access_token() for _ in range(3)] == ["token-1"] * 3
    assert len(opener.token_requests) == 1


def test_template_replaces_a_short_token_halfway_through_its_life() -> None:
    token_module = load_token_module()
    clock = Clock()
    opener = RecordingOpener(token_lifetime_seconds=400)
    tokens = token_module.PublicApiTokenProvider(
        make_settings(token_module), shared_store={}, clock=clock, opener=opener
    )
    assert tokens.access_token() == "token-1"
    clock.now += 199
    assert tokens.access_token() == "token-1"
    clock.now += 2
    assert tokens.access_token() == "token-2"


def test_skill_says_the_calculation_returns_only_the_variables_asked_for() -> None:
    # The dashboard API's calculation is API v2's /v2/household-calculations
    # (PolicyEngine/policyengine-app-v2#1615), which adds no omitted variables
    # (add_missing_variables is false): outputs are asked for with null.
    text = single_spaced(skill_text())
    assert "`POST /api/household/calculate` calculates on API v2's `/v2/household-calculations`" in text
    assert "is the Public API's `/{country}/calculate`" not in text
    assert "with `null` for the year" in text


# --- Review round 3 ------------------------------------------------------------


def test_template_opener_protocol_takes_the_request_positionally_and_timeout_by_keyword() -> None:
    # urllib's OpenerDirector.open(fullurl, data=None, timeout=...) has data second,
    # so a Protocol with timeout second does not fit it under mypy.
    import inspect

    token_module = load_token_module()
    parameters = inspect.signature(token_module.Opener.open).parameters
    assert parameters["request"].kind is inspect.Parameter.POSITIONAL_ONLY
    assert parameters["timeout"].kind is inspect.Parameter.KEYWORD_ONLY


def test_template_says_how_to_drop_a_revoked_token() -> None:
    assert "revoked" in load_token_module().__doc__


def test_skill_household_example_asks_for_an_output() -> None:
    # The calculation adds no omitted variables, so an example that names no
    # output would get its inputs back unchanged.
    assert "household_net_income: { 2026: null }" in skill_text()


# --- Choosing how a dashboard gets its data ------------------------------------

TOOLS_SKILL_FILE = REPO_ROOT / "skills" / "policyengine-tools" / "SKILL.md"
PLANNER_FILE = REPO_ROOT / "targets" / "claude" / "agents" / "dashboard" / "dashboard-planner.md"
BACKEND_BUILDER_FILE = REPO_ROOT / "targets" / "claude" / "agents" / "dashboard" / "backend-builder.md"
NEW_TOOL_FILE = REPO_ROOT / "targets" / "claude" / "commands" / "new-tool.md"

# The four questions a dashboard builder asks, in order; each place that lists
# them names its outcome with these markers, so the places cannot drift apart.
DATA_PATTERN_ORDER = ("precomputed", "policyengine-api", "new dashboard operation", "custom-modal")
DATA_PATTERN_SECTIONS = (
    (TOOLS_SKILL_FILE, "## Data and backend patterns"),
    (PLANNER_FILE, "### Step 4: Determine Data Pattern"),
    (BACKEND_BUILDER_FILE, "## Backend Selection Priority"),
)
DATA_PATTERN_SECTION_IDS = ("policyengine-tools", "dashboard-planner", "backend-builder")

# www.policyengine.org's firewall limits per IP address a minute (tracker 2.3 · 6).
# Since E8 · 7 the comparison rule counts each start with the reads.
RATE_LIMITS_PER_MINUTE = {
    "household calculations": 30,
    "economy-comparison starts and reads": 120,
    "metadata reads": 300,
}


def single_spaced(text: str) -> str:
    """``text`` with every run of whitespace, line breaks included, as one space."""
    return " ".join(text.split())


def section_text(path: Path, heading: str) -> str:
    """The text under ``heading`` up to the next heading of any level."""
    text = path.read_text()
    assert heading in text, f"{path.relative_to(REPO_ROOT)} has no {heading!r} section"
    after_heading = text.split(heading, 1)[1]
    next_heading = re.search(r"\n#{1,6} ", after_heading)
    return after_heading[: next_heading.start()] if next_heading else after_heading


@pytest.mark.parametrize(("path", "heading"), DATA_PATTERN_SECTIONS, ids=DATA_PATTERN_SECTION_IDS)
def test_data_pattern_questions_come_in_the_same_order(path: Path, heading: str) -> None:
    questions = re.findall(r"^\d+\. (.+)$", section_text(path, heading), re.MULTILINE)
    assert len(questions) == len(DATA_PATTERN_ORDER), questions
    for question, marker in zip(questions, DATA_PATTERN_ORDER):
        assert marker in question, (marker, question)


@pytest.mark.parametrize(("path", "heading"), DATA_PATTERN_SECTIONS, ids=DATA_PATTERN_SECTION_IDS)
def test_rate_limits_are_no_reason_and_model_version_depends_on_weekly_bundles(path: Path, heading: str) -> None:
    # A rate limit is never a reason for an own backend. The Public API's model
    # version is one only until the policyengine package's model bundle is
    # updated weekly.
    section = single_spaced(section_text(path, heading))
    not_a_reason = section.split("**Not a reason for", 1)
    assert len(not_a_reason) == 2, "the section must say what is not a reason for an own backend"
    assert "rate limit" in not_a_reason[1].split("**", 2)[1]
    assert "updated weekly" in section


def test_new_tool_ties_model_version_to_weekly_bundle_updates() -> None:
    prefer_b = NEW_TOOL_FILE.read_text().split("**Prefer Pattern B**", 1)[1].split("\n\n", 1)[0]
    prefer_b = single_spaced(prefer_b.replace("\n> ", "\n"))
    assert "updated weekly" in prefer_b
    assert "rate limits are not" in prefer_b
    assert "Data and backend patterns" in prefer_b


def test_skill_keeps_pages_at_half_of_each_rate_limit() -> None:
    text = single_spaced(skill_text())
    for name, limit in RATE_LIMITS_PER_MINUTE.items():
        assert f"{limit} {name}" in text, f"the {name} limit is not stated"
        assert f"{limit // 2} {name}" in text, f"no budget of {limit // 2} {name} a minute"
    # compareEconomy reads every 5 seconds, so each running comparison is
    # 12 reads a minute, and its start counts with them: four at once send 52
    # requests in their first minute, within the 60-request budget; five
    # would send 65.
    assert "12 reads a minute" in text
    assert "at most four comparisons at once" in text
    assert "at most five comparisons at once" not in text


def test_new_operation_section_says_when_to_ask_and_suggests_no_client() -> None:
    text = single_spaced(section_text(SKILL_FILE, "## Asking for a new dashboard operation"))
    assert "used unchanged" in text
    assert "own backend" in text
    assert "with its own client" not in text


def test_route_table_has_new_dashboard_backends_run_policyengine_themselves() -> None:
    table = section_text(SKILL_FILE, "## Which route to use")
    rows = [row for row in table.splitlines() if row.startswith("| A dashboard's own backend")]
    assert len(rows) == 1, rows
    assert "`policyengine`" in rows[0] and "own process" in rows[0], rows[0]


def test_planner_household_page_calculates_custom_inputs_through_the_dashboard_api() -> None:
    planner = PLANNER_FILE.read_text()
    household_page = single_spaced(planner.split("**Household page**", 1)[1].split("**Standard chrome", 1)[0])
    assert "spawn-and-poll" not in household_page
    assert "@policyengine/api-client" in household_page
    assert "`axes`" in household_page


def test_data_pattern_rule_fixes_gaps_in_the_model_or_the_public_api_first() -> None:
    # A structural reform becomes a contributed reform in the country package,
    # switched on by a parameter, so the dashboard API can run it once the
    # Public API's model includes it; a general gap is a change to the Public API.
    patterns = single_spaced(section_text(TOOLS_SKILL_FILE, "## Data and backend patterns"))
    assert "contributed reform" in patterns
    assert "`gov.contrib" in patterns
    assert "a change to the Public API" in patterns


def test_a_server_for_other_work_keeps_calculations_on_the_dashboard_api() -> None:
    # ACA-Calc's LLM explanation or an emailed CSV needs a server, but not one
    # that runs PolicyEngine.
    patterns = single_spaced(section_text(TOOLS_SKILL_FILE, "## Data and backend patterns"))
    assert "other than PolicyEngine results" in patterns
    assert "doesn't move its PolicyEngine calculations off the dashboard API" in patterns


def test_a_feature_over_the_budget_is_precomputed_before_it_gets_a_backend() -> None:
    text = single_spaced(skill_text())
    over_budget = text.split("can't fit this budget", 1)
    assert len(over_budget) == 2, "the skill must say what to do with a feature over the budget"
    advice = over_budget[1].split(". ", 1)[0]
    assert "precompute" in advice and "own backend" in advice, advice
    assert advice.index("precompute") < advice.index("own backend"), advice


# Which hosts the dashboard API answers (tracker 3.4 · 1): a dashboard served
# through a rewrite in appZoneRoutes.ts is allowed with nothing else to do;
# any other host needs an exact entry in the allow list in app-v2's cors.ts.
DASHBOARD_API_ALLOW_LIST_FILE = "website/src/lib/dashboardApi/cors.ts"


def error_table_row(text: str, status: str, source: str) -> str:
    prefix = f"| {status} | {source} |"
    rows = [table_row for table_row in text.splitlines() if table_row.startswith(prefix)]
    assert len(rows) == 1, f"expected one {prefix} row, found {len(rows)}"
    return rows[0]


def test_skill_steers_new_dashboards_to_a_rewrite_and_names_the_exact_host_fallback() -> None:
    text = single_spaced(skill_text())
    # Untrue once the bill tracker's Modal host is allowed (app-v2#1552).
    assert "reaches the dashboard API only through its www.policyengine.org path" not in text
    assert "before, or with, the first release whose pages call the dashboard API" in text
    assert "gets 403, which the browser shows as a CORS error" in text
    assert f"`{DASHBOARD_API_ALLOW_LIST_FILE}`" in text
    assert "exact host" in text
    assert "never a pattern such as `*.vercel.app` or `*.modal.run`" in text


def test_dashboard_api_403_fix_names_the_rewrite_and_the_allow_list() -> None:
    row = error_table_row(skill_text(), "403", "Dashboard API")
    fix = row.rstrip(" |").rsplit(" | ", 1)[1]
    assert "`appZoneRoutes.ts`" in fix
    assert "exact host" in fix and "`cors.ts`" in fix
    assert "CORS error" in fix and "`status` `null`" in fix


def test_new_tool_says_a_host_outside_the_rewrites_needs_an_allow_list_entry() -> None:
    paragraphs = NEW_TOOL_FILE.read_text().split("\n\n")
    hosts = [paragraph for paragraph in paragraphs if paragraph.startswith("The dashboard API answers pages")]
    assert len(hosts) == 1
    paragraph = single_spaced(hosts[0])
    assert "exact" in paragraph and f"`{DASHBOARD_API_ALLOW_LIST_FILE}`" in paragraph


# Changes from the dashboard-builder review of 2026-11-12.
INTEGRATOR_FILE = REPO_ROOT / "targets" / "claude" / "agents" / "dashboard" / "dashboard-integrator.md"


def test_tools_skill_says_how_to_check_for_weekly_model_bundle_updates() -> None:
    patterns = single_spaced(section_text(TOOLS_SKILL_FILE, "## Data and backend patterns"))
    for detail in ("https://pypi.org/pypi/policyengine/", "`requires_dist`", "`models` extra", "four 7-day periods"):
        assert detail in patterns, detail
    assert "the model version is not a reason for C" in patterns
    assert "may use C" in patterns


def test_preset_scripts_use_the_dashboard_api() -> None:
    # Presets and the page's live calculations then come from the same model.
    text = skill_text()
    rows = [table_row for table_row in text.splitlines() if table_row.startswith("| A dashboard's precompute script")]
    assert len(rows) == 1 and "dashboard API" in rows[0], rows
    script = single_spaced(text.split("**From a dashboard's precompute script.**", 1)[1].split("\n## ", 1)[0])
    assert "https://www.policyengine.org/api/household/calculate" in script
    assert "time.sleep(60)" in script, "a 429 must wait for the next window"
    presets = single_spaced(PLANNER_FILE.read_text().split("**Precomputed presets, live custom inputs.**", 1)[1].split("\n\n", 1)[0])
    assert "/calculate call" not in presets
    assert "precompute script" in presets and "dashboard API" in presets


def test_developers_ask_in_a_new_issue_or_slack() -> None:
    client = single_spaced(section_text(SKILL_FILE, "### Getting a client"))
    assert "Ask the Public API's maintainers" not in client
    assert "new issue in `PolicyEngine/policyengine-api`" in client and "Slack" in client
    operation = single_spaced(section_text(SKILL_FILE, "## Asking for a new dashboard operation"))
    assert "new issue in `PolicyEngine/policyengine-app-v2`" in operation and "Slack" in operation


def test_integrator_retries_only_502_and_503() -> None:
    # A household calculation's 504 comes after a 10-minute wait
    # (app-v2#1560), so retrying it could hold one calculation for 25 minutes.
    integrator = INTEGRATOR_FILE.read_text()
    assert "retry: 1" not in integrator, "a fixed retry repeats a 429 inside the same minute"
    assert "[502, 503]" in integrator and "[502, 503, 504]" not in integrator
    assert "retry: retryServerErrors" in integrator


def test_team_vercel_hosts_work_before_the_rewrite() -> None:
    text = single_spaced(skill_text())
    assert "or a Vercel host not named in `appZoneRoutes.ts`)" not in text
    assert "`<project>-policy-engine.vercel.app`" in text
    assert "`/deploy-dashboard`" in text


def test_pages_load_only_the_parameters_they_show() -> None:
    # A page reads the parameters it shows through the catalog reads, one
    # folder at a time, not the whole metadata.
    text = single_spaced(skill_text())
    assert "- Read the metadata once per page load." not in skill_text()
    assert "75 MB" not in text
    assert "one folder of parameters at a time with `getParameterChildren`" in text
    assert "`getParameters`" in text and "only when a visitor searches" in text
    assert "at build time" in text


def test_skill_says_what_a_page_shows_after_a_429() -> None:
    text = single_spaced(skill_text())
    assert "keep the last answer on screen" in text
    assert "everyone on the same network" in text


def test_skill_says_what_a_dashboard_for_another_country_does() -> None:
    text = single_spaced(skill_text())
    assert "serves `us` and `uk` only" in text
    assert "`policyengine-canada`" in text


def test_504_row_gives_the_household_calculation_its_10_minute_wait() -> None:
    # PolicyEngine/policyengine-app-v2#1615: the household route reads API v2's
    # calculation for up to 10 minutes; the other routes keep their waits.
    row = error_table_row(skill_text(), "504", "Dashboard API")
    assert "10 minutes for a household calculation on API v2" in row
    assert "40 s for each request a comparison start or read sends to API v2" in row
    # E8 · 8: all of one start's or read's requests share 100 s.
    assert "100 s for all of them together" in row
    assert "60 s for metadata" in row
    assert "40 s for a policy" not in row
    # The household route's older 100 s wait is gone; the only 100 s left is
    # the comparison's shared limit.
    assert skill_text().count("100 s") == 1
    assert "750 s" not in skill_text()
    integrator = (REPO_ROOT / "targets/claude/agents/dashboard/dashboard-integrator.md").read_text()
    assert "750 s" not in integrator
    assert "has already waited 10 minutes" in integrator


# Changes from the dashboard-builder review's second round (2026-11-12).
CREATE_DASHBOARD_FILE = REPO_ROOT / "targets" / "claude" / "commands" / "create-dashboard.md"


def planner_presets_paragraph() -> str:
    text = PLANNER_FILE.read_text()
    return single_spaced(text.split("**Precomputed presets, live custom inputs.**", 1)[1].split("\n\n", 1)[0])


def precompute_script_section() -> str:
    return single_spaced(skill_text().split("**From a dashboard's precompute script.**", 1)[1].split("\n## ", 1)[0])


def test_presets_come_from_where_the_page_calculates_live() -> None:
    # On custom-modal, presets from the dashboard API would run an older model
    # than the backend's live calculations: two answers for one household.
    presets = planner_presets_paragraph()
    assert "On `custom-modal`" in presets and "the backend's pinned `policyengine` release" in presets
    rows = [table_row for table_row in skill_text().splitlines() if table_row.startswith("| A dashboard's precompute script")]
    assert len(rows) == 1
    assert "same place as the page's live calculations" in rows[0] and "pinned" in rows[0]


def test_weekly_check_counts_raised_pins_in_7_day_periods_and_the_public_apis_release() -> None:
    patterns = single_spaced(section_text(TOOLS_SKILL_FILE, "## Data and backend patterns"))
    assert "each of the four 7-day periods ending today" in patterns
    assert "above every earlier release's pin" in patterns
    assert "releases that lower it don't count" in patterns
    # "From seven days ago" could mean "as of" or "within"; upload dates settle it.
    assert "`result.version`" in patterns
    assert "highest pin among releases uploaded at least seven days ago" in patterns


def test_once_the_check_passes_c_moves_to_b_and_a_precomputed_script_goes_back() -> None:
    # A precomputed dashboard keeps its pattern; only its script changes.
    patterns = single_spaced(section_text(TOOLS_SKILL_FILE, "## Data and backend patterns"))
    assert "a dashboard on C moves to B" in patterns
    assert "a precomputed dashboard stays precomputed" in patterns
    planner = single_spaced(section_text(PLANNER_FILE, "### Step 4: Determine Data Pattern"))
    assert "a `custom-modal` dashboard moves to `policyengine-api`" in planner
    assert "a `precomputed` one keeps its pattern" in planner


def test_precomputed_dashboard_may_run_the_pinned_package_when_the_check_fails() -> None:
    patterns = single_spaced(section_text(TOOLS_SKILL_FILE, "## Data and backend patterns"))
    assert "a precomputed dashboard's script may run that release with the `policyengine` package" in patterns


def test_precompute_example_waits_longer_than_the_route() -> None:
    # The household route waits up to 10 minutes and may run for 800 s (app-v2#1615).
    timeouts = re.findall(r"timeout=(\d+)", precompute_script_section())
    assert timeouts and all(int(seconds) > 800 for seconds in timeouts), timeouts


def test_no_credential_path_is_only_for_a_dashboards_own_presets_and_grids() -> None:
    script = precompute_script_section()
    assert "only for a dashboard's own build-time presets and grids" in script
    assert "Any other script" in script and "its own client" in script


def test_integrator_keeps_the_last_answer_and_explains_a_429() -> None:
    integrator = INTEGRATOR_FILE.read_text()
    assert "placeholderData: keepPreviousData" in integrator
    assert "export function useLastAnswer" in integrator
    assert "export function isRateLimited" in integrator
    assert "shares this limit" in integrator


def test_create_dashboard_precomputes_comparisons_through_the_dashboard_api() -> None:
    # E8 · 8: one start, then reads of the report and run it names.
    command = single_spaced(CREATE_DASHBOARD_FILE.read_text())
    assert "`POST /us/policy`" not in command
    assert "/api/policies" not in command
    assert "`policy`, `baseline`" not in command
    assert "`POST https://www.policyengine.org/api/economy/compare`" in command
    assert "`GET https://www.policyengine.org/api/economy/compare?country=&report=&run=`" in command


def test_new_tool_menu_and_hosts_match_the_skill() -> None:
    text = NEW_TOOL_FILE.read_text()
    menu = [entry for entry in text.splitlines() if "**C) Custom Modal API**" in entry]
    assert len(menu) == 1 and "structural reforms," not in menu[0], menu
    hosts = [paragraph for paragraph in text.split("\n\n") if paragraph.startswith("The dashboard API answers pages")]
    assert len(hosts) == 1 and "-policy-engine.vercel.app" in hosts[0]


# Suggestions from the dashboard-builder review's third round (2026-11-13).


def integrator_function(name: str) -> str:
    """The source of the integrator's exported function ``name``, up to its closing brace."""
    text = INTEGRATOR_FILE.read_text()
    start = text.index(f"export function {name}")
    return text[start : text.index("\n}\n", start) + 2]


def integrator_jsx_block(opening: str) -> str:
    """The JSX block that starts with ``opening``, up to its closing ``)}``."""
    text = INTEGRATOR_FILE.read_text()
    start = text.index(opening)
    return text[start : text.index("\n)}", start) + 3]


def test_integrator_counts_a_null_status_as_a_429_only_off_www_policyengine_org() -> None:
    # A page served through its www.policyengine.org rewrite reads the 429, so
    # a null status there is a dropped connection, not the per-minute limit.
    rate_limited = integrator_function("isRateLimited")
    assert "error.status === 429 || error.status === null" not in rate_limited
    assert "error.status === null && !servedFromPolicyEngineOrg()" in rate_limited
    served = INTEGRATOR_FILE.read_text().split("function servedFromPolicyEngineOrg", 1)
    assert len(served) == 2, "the integrator must say how a page knows it is on www.policyengine.org"
    assert "window.location.origin === 'https://www.policyengine.org'" in served[1].split("\n}\n", 1)[0]


def test_use_last_answer_shows_a_new_answer_in_the_same_render() -> None:
    # useEffect runs after the paint, so returning lastAnswer alone shows the
    # previous answer for one render after a new one arrives.
    last_answer = integrator_function("useLastAnswer")
    assert "return answer !== undefined ? answer : lastAnswer;" in last_answer


def test_integrator_empty_state_reads_the_kept_answer() -> None:
    # After a refused calculation mutation.data is undefined, but the kept
    # answer is still on screen.
    text = INTEGRATOR_FILE.read_text()
    empty_state_div = text.index('<div className="empty-state">')
    empty_state = text[text.rindex("\n{", 0, empty_state_div) + 1 : text.index("\n)}", empty_state_div) + 3]
    assert "!mutation.data" not in empty_state
    assert "answer === undefined" in empty_state
    assert "mutation.isIdle" in empty_state


def test_integrator_says_the_kept_answer_is_for_the_previous_entries() -> None:
    notice = integrator_jsx_block("{mutation.isError && isRateLimited(mutation.error) && (")
    assert "The results below are for your previous entries." in notice
    assert "answer !== undefined" in notice


def test_precompute_section_gives_scripts_the_comparison_polling_rules() -> None:
    # A loop that only waits for status ok keeps reading a failed comparison
    # until the CI job's time limit (six hours by default on GitHub Actions).
    script = precompute_script_section()
    for rule in ("every 5 seconds", "give up after 30 minutes", "or 60 seconds when there is none", "stop at once"):
        assert rule in script, rule
    assert "reading every few seconds until the answer's `status` is `ok`" not in script
    command = single_spaced(CREATE_DASHBOARD_FILE.read_text())
    assert "every few seconds until its `status` is `ok`" not in command
    assert "failed or timed-out comparison" in command and '`"warnings"`' in command


def test_precompute_section_opens_with_the_patterns_it_covers() -> None:
    # On Pattern C the script runs the backend's pinned release instead.
    assert precompute_script_section().startswith("On Pattern B")


def test_planner_custom_modal_example_gives_a_reason_step_4_allows() -> None:
    # A parameter reform's economy-wide effect is the dashboard API's comparison.
    planner = PLANNER_FILE.read_text()
    reasons = [entry for entry in planner.splitlines() if entry.strip().startswith("reason:")]
    assert len(reasons) == 1, reasons
    assert "parameter" not in reasons[0], reasons[0]
    assert "model-version check" in reasons[0], reasons[0]


# D3 · 8 of the API v2 migration: household calculations move from API v1's
# /{country}/calculate to API v2's /v2/household-calculations.


def test_template_example_submits_and_polls_api_v2_household_calculations() -> None:
    # API v1's /{country}/calculate is being removed; servers submit an inline
    # household to API v2 and read the calculation until it finishes.
    template = TOKEN_TEMPLATE.read_text()
    assert '"/us/calculate"' not in template
    assert '"POST", "/v2/household-calculations"' in template
    assert '"GET", f"/v2/household-calculations/{' in template
    assert '"country_id": "us"' in template and '"year":' in template
    assert 'calculation["status"] == "succeeded"' in template
    assert 'calculation["status"] == "failed"' in template


def test_skill_says_which_households_the_dashboard_api_refuses() -> None:
    # PolicyEngine/policyengine-app-v2#1615: API v2 calculates one year, so the
    # route refuses a household whose values name several years or another period.
    text = single_spaced(skill_text())
    assert "values name several years" in text
    assert "calculated for the current calendar year" in text


# Review round 1 of D3 · 8.


def test_skill_documents_the_dashboard_household_shape_itself() -> None:
    # The policyengine-api skill now shows API v2's plain values; the dashboard
    # API takes values keyed by period, and a household naming no year is
    # calculated for the current calendar year, so the shape is given here.
    text = single_spaced(skill_text())
    assert "nest values by year; read variable and parameter names from the metadata). See the policyengine-api skill." not in text
    assert "keys each value by its year" in text
    tools = single_spaced(TOOLS_SKILL_FILE.read_text())
    assert "policyengine-api for the household shapes" not in tools


def test_skill_lists_the_periods_the_dashboard_household_calculation_refuses() -> None:
    # PolicyEngine/policyengine-app-v2#1613's helper takes a year, months of it
    # or the eternity period, and years 1900 to 2200 only.
    text = single_spaced(skill_text())
    assert "the eternity period" in text
    assert "a year outside 1900 to 2200" in text


def test_tools_skill_says_requests_run_on_api_v1s_py_version() -> None:
    # Since PolicyEngine/policyengine-api#4455, API v1 names its installed .py
    # version on every request to API v2, so household calculations and
    # economy comparisons both run on the release the metadata reports.
    patterns = single_spaced(section_text(TOOLS_SKILL_FILE, "## Data and backend patterns"))
    assert "whose model release is set separately and may differ" not in patterns
    assert "household calculations and economy comparisons run on API v2, on the .py version API v1 is deployed with" in patterns
    assert "the `policyengine` package release API v1 pins" in patterns
    assert "`result.version`" in patterns


def test_backend_builder_says_household_calculations_go_to_api_v2() -> None:
    builder = (REPO_ROOT / "targets/claude/agents/dashboard/backend-builder.md").read_text()
    assert "forwards each operation to the Public API" not in builder
    assert "household calculations to API v2" in builder


# E8 · 10 of the API v2 migration: economy comparisons move to API v2, and E8 · 11
# deletes the website's older policy and comparison requests.
INSTRUCTIONS_FOR_DASHBOARDS = (
    SKILL_FILE,
    TOOLS_SKILL_FILE,
    CREATE_DASHBOARD_FILE,
    BACKEND_BUILDER_FILE,
    PLANNER_FILE,
    NEW_TOOL_FILE,
)
DELETED_REQUEST_PATTERNS = (
    r"/api/policies",
    r"\bcreatePolicy\b",
    r"getEconomyComparison",
    r"current_law_id",
    r"retry_after_seconds",
    r"four (dashboard )?operations",
    r"those four",
    r"the four can",
    r"storing a reform",
    r"stored parameter reform",
    r"stores a parameter reform",
)


def instruction_file_id(path: Path) -> str:
    """A skill by its folder's name, any other file by its own."""
    return path.parent.name if path.name == "SKILL.md" else path.name


@pytest.mark.parametrize("path", INSTRUCTIONS_FOR_DASHBOARDS, ids=instruction_file_id)
def test_instructions_name_no_request_the_website_deletes(path: Path) -> None:
    matches = [
        f"{line_number}: {line}"
        for line_number, line in enumerate(path.read_text().splitlines(), start=1)
        for pattern in DELETED_REQUEST_PATTERNS
        if re.search(pattern, line)
    ]
    assert matches == [], matches


def test_skill_describes_the_economy_comparison_request() -> None:
    text = single_spaced(skill_text())
    assert "`{country, region, year, reform, baseline?}`" in text
    assert "201 `{report, run}`" in text
    assert "Query `country`, `report`, `run`" in text
    assert "an infinite value is sent as the text \"Infinity\" or \"-Infinity\"" in text
    assert "policy IDs" not in text
    # The failed-comparison 502 is gone, so no other 502 is "another".
    assert "after another 502" not in precompute_script_section()
    polling = single_spaced(skill_text().split("**Polling.**", 1)[1].split("\n\n", 1)[0])
    assert "HTTP 200 with `status: \"error\"`" in polling
    assert "is thrown at once as a `PolicyEngineApiError` with `status` 200" in polling
    # compareEconomy takes the reform from 0.3.0 on; 0.1 and 0.2 take policy IDs.
    assert "`@policyengine/api-client` 0.3.0" in text
    # E8 · 8 refuses a comparison of more than 500 parameters.
    assert "at most 500 parameters" in text
    # A start can take about 110 s, so a script's request waits longer.
    assert "about 110 seconds" in precompute_script_section()
    # A reform from /analyze-policy may hold API v1's ".inf".
    command = single_spaced(CREATE_DASHBOARD_FILE.read_text())
    assert 'as the text "Infinity" or "-Infinity"' in command
    assert "502 with" not in polling
    # The 502 row of a failed comparison goes: the new route never answers that way.
    rows = [table_row for table_row in skill_text().splitlines() if table_row.startswith("| 502 |")]
    assert len(rows) == 1 and "refused to read a household calculation it had accepted" in rows[0], rows


def test_skill_lists_the_five_catalog_reads() -> None:
    text = skill_text()
    for catalog_path in (
        "model-catalog/variables",
        "parameters/children",
        "model-catalog/parameters",
        "model-catalog/dynamic-parameters",
        "parameters/search-file",
    ):
        assert f"`{catalog_path}`" in text, catalog_path
    row = error_table_row(text, "404", "Dashboard API")
    assert "/api/metadata/v2/" in row


def test_dashboard_agents_compare_a_reform_without_storing_it() -> None:
    builder = single_spaced(BACKEND_BUILDER_FILE.read_text())
    assert "sends economy comparisons, catalog reads and household calculations to API v2" in builder
    assert "pass the reform to `compareEconomy` as `reform`" in builder
    # After E8 · 11 the metadata request gives only the versions; the variables
    # and parameters come from the catalog reads.
    assert "reads country metadata" not in builder
    assert "from the country's metadata" not in builder
    assert "the catalog reads of variables and parameters" in builder
    assert "outside the dashboard API's operations" in builder
    # A variable's entity is the singular key; the household uses the plural.
    assert "names the group it belongs to in the singular" in builder
    # One list names one result: the comparison now runs on API v2.
    for path in (BACKEND_BUILDER_FILE, PLANNER_FILE, TOOLS_SKILL_FILE):
        assert "the Public API's economy result" not in path.read_text(), path.name
    planner = single_spaced(PLANNER_FILE.read_text())
    assert "the country's variables, parameters and parameter values" in planner
    tools = single_spaced(TOOLS_SKILL_FILE.read_text())
    assert "plus comparing a reform" in tools
    assert "sends economy comparisons, catalog reads and household calculations to API v2" in tools
    assert "the catalog reads of variables and parameters" in tools


def test_new_tool_names_no_policy_operation() -> None:
    # E8 · 11 deletes POST /api/policies; the access skill no longer has it.
    command = single_spaced(NEW_TOOL_FILE.read_text())
    assert "(policies," not in command
    assert "The policyengine-api-access skill has the other operations (economy comparisons with polling" in command


def test_errors_table_says_api_v2_refusals_are_passed_on() -> None:
    # The comparison and catalog routes pass API v2's refusals on unchanged,
    # such as 404 for a run that isn't the report's.
    rows = [table_row for table_row in skill_text().splitlines() if "| API v2, passed on |" in table_row]
    assert len(rows) == 1, rows
    assert "a `run` that isn't the `report`'s" in rows[0] and "`Retry-After`" in rows[0], rows[0]
    # A passed-on 429 needs a wait, not a corrected request; a passed-on 401 or
    # 403 is the website's own credential, which a page can't correct.
    assert "A 429: wait for `Retry-After`" in rows[0], rows[0]
    assert "A 401 or 403:" in rows[0], rows[0]


def test_skill_says_what_each_catalog_function_resolves_with() -> None:
    # getVariables, getParameters and getDynamicParameters resolve with an
    # object whose list is one of its fields, and take no type argument.
    text = skill_text()
    assert "const { variables } = await policyengine.getVariables(" in text
    assert "const variables = await" not in text
    for function_name, result_type in (
        ("getVariables", "CatalogVariables"),
        ("getParameterChildren", "CatalogParameterChild"),
        ("getParameters", "CatalogParameters"),
        ("getDynamicParameters", "CatalogDynamicParameters"),
        ("getParameterSearchFile", "ParameterSearchFile"),
    ):
        rows = [table_row for table_row in text.splitlines() if table_row.startswith("| `") and f"`{function_name}(" in table_row]
        assert len(rows) == 1 and f"`{result_type}`" in rows[0], (function_name, rows)
    assert "the five catalog functions have types of their own" in single_spaced(text)


def test_no_skill_describes_the_retired_v2_alpha() -> None:
    for relative in (
        "skills/policyengine-api-access/SKILL.md",
        "skills/policyengine-api/SKILL.md",
        "skills/policyengine-app/SKILL.md",
        "skills/README.md",
        "docs/when-to-use.md",
        "targets/claude/agents/dashboard/dashboard-planner.md",
        "targets/codex/agents/policyengine-app-v2/AGENTS.md",
        "targets/codex/agents/policyengine-api-v2/AGENTS.md",
        "targets/claude/agents/dashboard/dashboard-scaffold.md",
        "scripts/functional_tags.json",
    ):
        text = (REPO_ROOT / relative).read_text().lower()
        for retired in ("v2 alpha", "api-v2 alpha", "v2 adapter", "remain on v1", "v2 service architecture"):
            assert retired not in text, (relative, retired)


def test_template_example_stops_polling_after_a_deadline() -> None:
    template = TOKEN_TEMPLATE.read_text()
    assert "time.monotonic()" in template
    assert "raise TimeoutError" in template


# Review round 2 of D3 · 8.


def test_template_example_gives_modal_a_timeout_past_its_deadline() -> None:
    # Modal stops a function after 300 s by default, before a 600 s deadline.
    template = TOKEN_TEMPLATE.read_text()
    assert "timeout=900" in template


def test_app_skill_names_the_api_v2_clients_in_app_src_api() -> None:
    app_skill = (REPO_ROOT / "skills/policyengine-app/SKILL.md").read_text()
    assert "v2UserClient.ts" in app_skill
    assert "| `app/src/api/` | API v1 fetchers |" not in app_skill


def test_skill_says_a_plain_null_comes_back_uncalculated() -> None:
    # PolicyEngine/policyengine-app-v2#1613 gives back a plain value as sent.
    text = single_spaced(skill_text())
    assert "a plain `null` comes back uncalculated" in text
    assert "an empty period object" in text and "an axis `period` that isn't a year" in text


# Review round 3 of D3 · 8.


def test_app_skill_names_every_kind_of_api_v2_client() -> None:
    app_skill = (REPO_ROOT / "skills/policyengine-app/SKILL.md").read_text()
    for client_files in ("`v2*.ts`", "`flagship*Store.ts`", "`reformStore.ts`"):
        assert app_skill.count(client_files) == 2, client_files


def test_scaffold_structure_applies_to_every_data_pattern() -> None:
    scaffold = (REPO_ROOT / "targets/claude/agents/dashboard/dashboard-scaffold.md").read_text()
    assert "#### For patterns with an API client" not in scaffold
    assert "# API stub client" not in scaffold
