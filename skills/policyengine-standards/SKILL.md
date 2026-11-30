---
name: policyengine-standards
description: |
  PolicyEngine coding standards, environment setup, formatters, changelog, and CI requirements
  across every repo — what makes a PR pass and merge cleanly. Covers uv + .venv, ruff, bun,
  towncrier changelog fragments, the "wait for CI" PR pattern, and the repo-rename checklist.
  Triggers: "CI failing", "linting", "formatting", "before committing", "PR standards",
  "code style", "ruff", "prettier", "changelog", "towncrier", "create a PR", "wait for CI",
  "rename a repo", "set up the venv", "which Python version".
metadata:
  category: process
---

# PolicyEngine development standards

Load this before committing to, reviewing, or setting up any PolicyEngine repository.
Applies to PolicyEngine country models, policyengine-core, and application repositories.
For prose style (blog posts, PR bodies, docs) see the policyengine-writing skill.

## Environment: uv + a local .venv

All PolicyEngine Python work uses [`uv`](https://docs.astral.sh/uv/) with a `.venv` at the
repository root. Never use bare `pip`, and never run bare `python`/`pytest`.

```bash
uv venv                       # creates ./.venv (uv picks the interpreter from pyproject.toml)
uv pip install -e ".[dev]"    # editable install with dev extras
uv run pytest                 # run anything through uv so it uses ./.venv
```

- **Python version is per-repo — check `pyproject.toml`** (`requires-python`). The org spans
  the 3.13/3.14 era; there is no single global version. Do not downgrade a repo to satisfy a
  stale assumption, and do not hardcode a version across repos.
- `uv run <cmd>` guarantees the command runs in the repo's `.venv` with its locked deps. Bare
  `python script.py` / `pytest` is the most common cause of "works locally, fails in CI".
- Verifying "latest": if asked for the latest version of a package, read PyPI
  (`https://pypi.org/pypi/<pkg>/json` → `info.version`) immediately before pinning. Never
  infer "latest" from a lockfile, a local install, or search snippets.

## Documentation builds

Python docs use **Jupyter Book 2.0 (MyST-NB)** — build with `myst build docs`, never `jb build`
(that is Jupyter Book 1.x). Use MyST markdown syntax.

## Before committing — checklist

1. Write the test first (TDD, below).
2. Format: `make format` (or `uv run ruff format .` for Python, `bun run lint -- --fix && bunx prettier --write .` for JS).
3. Run tests: `make test` (or `uv run pytest`).
4. Add a changelog fragment (towncrier, below).
5. Reference the issue in the PR: "Fixes #123".

## Creating pull requests

### The CI waiting problem

**Common failure pattern:**
```
User: "Create a PR and mark it ready when CI passes"
Claude: "I've created the PR as draft. CI will take a while, I'll check back later..."
[Chat ends - Claude never checks back]
Result: PR stays in draft, user has to manually check CI and mark ready
```

### Solution: use the /create-pr command

When creating PRs, use the `/create-pr` command. It creates a draft and uses the same
background CI wait and readiness checks as the steps below.

### If /create-pr is not available

Create the draft from a branch pushed to the selected PolicyEngine repository. Capture
the full PR URL printed by the create command.

```bash
# 1. Set BASE_REPO to the selected owner/repo before creating the draft.
PR_URL=$(gh pr create --repo "$BASE_REPO" --head "$(git branch --show-current)" \
  --draft --title "Title" --body "Body") || exit $?
printf 'Created draft PR: %s\n' "$PR_URL"
```

Run step 2 as a separate background shell call with `PR_URL` set to the full URL from
step 1. Paste the full Bash heredoc even when the calling shell is zsh. The URL scopes
every PR call and supplies the repository for branch policy lookups.

- **Claude Code:** Set Bash `run_in_background: true` and a `timeout` in milliseconds
  at least 20 seconds above `CI_WAIT_BUDGET` to allow for final diagnostics. Use
  `timeout: 5520000` for the default 90-minute wait. Choose a budget that fits within
  the two-hour unattended Bash limit. Follow the task through exit and read its output.
  [Claude Code background command limits](https://code.claude.com/docs/en/tools-reference#time-limit-for-background-commands)
- **Codex:** Use the interactive `exec_command` tool with a short `yield_time_ms`.
  If it returns a session ID, poll with `write_stdin` and empty `chars` until exit.

Use `jq`, a `gh` version that supports `gh pr checks --json` and `gh api --slurp`, and
GNU `timeout` (or `gtimeout`). The budget includes policy lookups, check polling,
verification, and the readiness call. If it expires, a final snapshot gets up to 10 seconds.
Required checks come from [branch protection](https://docs.github.com/en/rest/branches/branches#get-a-branch)
and [active branch rules](https://docs.github.com/en/rest/repos/rules#get-rules-for-a-branch).
App-specific requirements use [check runs for the head](https://docs.github.com/en/rest/checks/runs#list-check-runs-for-a-git-reference).

```bash
# 2. Wait for CI and verify readiness.
bash -s -- "${PR_URL:-}" "${CI_WAIT_BUDGET-90m}" <<'CI_WAIT'
PR_URL=$1
CI_WAIT_BUDGET=$2
if [[ ! $PR_URL =~ ^https://github\.com/[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+/pull/[1-9][0-9]*$ ]]; then
  echo "Set PR_URL to the full GitHub pull request URL." >&2
  exit 2
fi

if [[ ! $CI_WAIT_BUDGET =~ ^([0-9]+([.][0-9]*)?|[.][0-9]+)[smhd]?$ || ! $CI_WAIT_BUDGET =~ [1-9] ]]; then
  echo "Set CI_WAIT_BUDGET to a positive duration, such as 90m." >&2
  exit 2
fi

timeout_cmd=
for candidate in timeout gtimeout; do
  if [[ $("$candidate" --version 2>/dev/null) == *"GNU coreutils"* ]]; then
    timeout_cmd=$candidate
    break
  fi
done
if [[ -z $timeout_cmd ]]; then
  echo "Tool error: GNU timeout or gtimeout is required." >&2
  exit 127
fi
for tool in gh jq; do
  if ! command -v "$tool" >/dev/null; then
    printf 'Tool error: %s is required.\n' "$tool" >&2
    exit 127
  fi
done

# Use the same Bash body for the wait and its final diagnostics.
IFS= read -r -d '' ci_script <<'CI_SCRIPT' || :
pr_url=$1
mode=$2
repo=${pr_url#https://github.com/}
repo=${repo%/pull/*}

tool_error() {
  printf 'Tool error: %s (exit %s).\n' "$1" "$2" >&2
  if [[ -n ${3:-} ]]; then
    printf '%s\n' "$3" >&2
  fi
  exit "$2"
}

read_policy() {
  local endpoint=$1 empty=$2 result status=0
  shift 2
  result=$(gh api --hostname github.com "$@" "$endpoint" 2>&1) || status=$?
  if [[ $status == 0 ]]; then
    printf '%s\n' "$result"
  elif [[ $result == *'Branch not protected (HTTP 404)'* ]]; then
    printf '%s\n' "$empty"
  else
    tool_error "gh api $endpoint" "$status" "$result"
  fi
}

read_requirements() {
  local branch protection rules
  branch=$(jq -rn --arg branch "$1" '$branch | @uri') || tool_error "jq (base branch)" "$?"
  protection=$(read_policy "repos/$repo/branches/$branch" '{}') || exit "$?"
  rules=$(read_policy "repos/$repo/rules/branches/$branch?per_page=100" '[]' --paginate --slurp) || exit "$?"
  printf '%s\n' "$protection" "$rules" | jq -ces '
    if length != 2 or (.[0] | type) != "object" or (.[1] | type) != "array"
      or any(.[1][]; type != "array") then error("Expected a branch object and rule pages") else . end
    | (.[0].protection.required_status_checks // {}) as $classic
    | [($classic.checks // [])[] | {name: .context, app: .app_id}] as $classic_checks
    | $classic_checks
      + [($classic.contexts // [])[] as $name
         | select(all($classic_checks[]; .name != $name)) | {name: $name}]
      + [.[1][][] | select(.type == "required_status_checks")
         | .parameters.required_status_checks[] | {name: .context, app: .integration_id}]
    | map(.app |= if type == "number" and . > 0 then . else null end)
    | if any(.[]; (.name | type) != "string" or .name == "")
      then error("Expected a required check name") else unique end
  '
}

view_pr() {
  local view
  view=$(gh pr view "$pr_url" --json baseRefName,headRefOid,mergeable \
    --jq '[.baseRefName, .headRefOid, .mergeable] | @tsv' 2>&1) ||
    tool_error "gh pr view (base, head SHA and mergeability)" "$?" "$view"
  printf '%s\n' "$view"
}

read_checks() {
  local checks status
  if checks=$(gh pr checks "$pr_url" --json name,bucket,state,link 2>&1); then
    printf '%s\n' "$checks"
  else
    status=$?
    if [[ $status == 1 && $checks == *'no checks reported on the '* ]]; then
      echo '[]'
    else
      tool_error "gh pr checks" "$status" "$checks"
    fi
  fi
}

read_app_runs() {
  local runs
  runs=$(gh api --hostname github.com --paginate --slurp \
    "repos/$repo/commits/$1/check-runs?filter=latest&per_page=100" 2>&1) ||
    tool_error "gh api (check runs for $1)" "$?" "$runs"
  printf '%s\n' "$runs"
}

report_checks() {
  jq -ers --argjson required "$1" '
    def bucket:
      if .status != "completed" then "pending"
      elif .conclusion == "success" then "pass"
      elif .conclusion == "neutral" or .conclusion == "skipped" then "skipping"
      else "fail" end;
    if length != 2 or any(.[]; type != "array") then error("Expected check lists") else . end
    | .[0] as $checks
    | [.[1][].check_runs[] | . as $run
       | select(any($required[]; .app != null and .app == $run.app.id and .name == $run.name))
       | {name, app: .app.id, bucket: bucket, state: .conclusion, link: .html_url}] as $pinned
    | [$required[] as $check
       | if $check.app == null then select(all($checks[]; .name != $check.name))
         else select(all($pinned[]; .name != $check.name or .app != $check.app)) end
       | "Missing required check: " + $check.name
         + (if $check.app == null then "" else " (GitHub App \($check.app))" end)] as $missing
    | ($checks + $pinned) as $results
    | if any($results[]; .bucket == "fail" or .bucket == "cancel") then "failed or cancelled"
      elif ($checks | length) == 0 then "absent"
      elif ($missing | length) > 0 or any($results[]; .bucket == "pending") then "pending"
      elif any($checks[]; .bucket == "pass") and all($results[]; .bucket == "pass" or .bucket == "skipping")
        then "passed"
      else "without a passing result" end,
      ([$results[] | select(.bucket == "fail" or .bucket == "cancel") | [.name, .state, .link] | @tsv] | unique[]),
      ([$results[] | select(.bucket == "pending") | "Running or queued: " + .name] | unique[]),
      $missing[]
  '
}

while true; do
  view=$(view_pr) || exit "$?"
  IFS=$'\t' read -r base head mergeable <<< "$view"
  [[ -n $base && -n $head ]] || tool_error "missing PR base or head SHA" 1
  required=$(read_requirements "$base") || exit "$?"
  if [[ $required == '[]' && ${no_requirements_base:-} != "$base" ]]; then
    printf 'No required checks on %s. Waiting for the reported checks.\n' "$base"
    no_requirements_base=$base
  fi
  checks=$(read_checks) || exit "$?"
  app_runs='[]'
  if [[ $checks != '[]' ]] && jq -e 'any(.[]; .app != null)' <<< "$required" >/dev/null; then
    app_runs=$(read_app_runs "$head") || exit "$?"
  fi
  report=$(printf '%s\n' "$checks" "$app_runs" | report_checks "$required") ||
    tool_error "jq (check verification)" "$?"
  state=${report%%$'\n'*}
  if [[ $mode == diagnostics ]]; then
    if [[ $state == absent ]]; then
      echo "No checks were present in the final CI snapshot. Review the draft manually."
      if [[ $report == *$'\n'* ]]; then printf '%s\n' "${report#*$'\n'}"; fi
    else
      printf 'Final CI snapshot: %s\n' "$report"
    fi
    exit 0
  fi

  case $state in
    pending|absent) sleep 10; continue ;;
  esac
  final_view=$(view_pr) || {
    view_status=$?
    printf 'Last CI snapshot: %s\n' "$report"
    exit "$view_status"
  }
  IFS=$'\t' read -r current_base current_head mergeable <<< "$final_view"
  [[ -n $current_base && -n $current_head ]] || tool_error "missing PR base or head SHA" 1
  if [[ $head != "$current_head" || $base != "$current_base" ]]; then
    printf 'PR base or head changed (%s@%s to %s@%s). Checking again.\n' \
      "$base" "$head" "$current_base" "$current_head"
    continue
  fi
  if [[ $state != passed ]]; then
    printf 'CI result for %s: %s. PR remains draft.\n' "$head" "$state"
    if [[ $report == *$'\n'* ]]; then
      printf '%s\n' "${report#*$'\n'}"
    fi
    exit 1
  fi
  if [[ $mergeable != MERGEABLE ]]; then
    printf 'CI passed. Mergeability: %s. PR remains draft.\n' "${mergeable:-unavailable}"
    exit 1
  fi
  gh pr ready "$pr_url" || tool_error "gh pr ready" "$?"
  exit 0
done
CI_SCRIPT

echo "Waiting for GitHub to report checks."
wait_status=0
"$timeout_cmd" --kill-after=2s "$CI_WAIT_BUDGET" bash -c "$ci_script" bash "$PR_URL" wait || wait_status=$?
if [[ $wait_status == 124 || $wait_status == 137 ]]; then
  printf 'CI wait reached %s. Readiness was not confirmed.\n' "$CI_WAIT_BUDGET"
  diagnostic_status=0
  "$timeout_cmd" --kill-after=2s 10s bash -c "$ci_script" bash "$PR_URL" diagnostics ||
    diagnostic_status=$?
  if [[ $diagnostic_status == 124 || $diagnostic_status == 137 ]]; then
    printf 'Tool error: CI timeout diagnostics (exit %s).\n' "$diagnostic_status" >&2
  fi
fi
exit "$wait_status"
CI_WAIT
```

**Never say "I'll check back later"** — the chat session ends. Default to draft PRs; mark ready
only when the user asks or CI is already verified green. Merge only after every check passes
and the PR is `MERGEABLE`.

## Test-driven development

PolicyEngine follows TDD: write the test (RED), implement (GREEN), refactor. In multi-agent
encoding workflows, test authoring and rule implementation proceed independently from the same
regulations so the test is not shaped to the implementation.

**Country models test with YAML integration cases**, not hand-built Python situations. A case
declares inputs and expected outputs against named variables; the runner builds the simulation:

```yaml
# policyengine_us/tests/.../ctc.yaml
- name: CTC for a married couple with two children
  period: 2026
  input:
    people:
      parent1: {age: 40, employment_income: 75_000}
      parent2: {age: 40, employment_income: 50_000}
      child1: {age: 5, is_tax_unit_dependent: true}
      child2: {age: 8, is_tax_unit_dependent: true}
    tax_units:
      tax_unit:
        members: [parent1, parent2, child1, child2]
        filing_status: JOINT
  output:
    ctc: 4_400   # $2,200 per child under post-OBBBA law in 2026
```

Run country-model YAML tests through the core test runner (this is what `make test` wraps):

```bash
uv run policyengine-core test policyengine_us/tests/policy/ -c policyengine_us
```

For non-model Python packages, write `pytest` tests under `tests/` mirroring the source layout;
run with `uv run pytest tests/ -v`. Test behavior, not implementation; give tests clear names
and docstrings citing the regulation. Do not assert magic numbers without a comment explaining
the source. For analysis-side calculations, drive them through the `policyengine` package (see
that skill) rather than reaching into a country package directly.

## Python standards

- **Formatter**: ruff, default settings — **88-character line length** (PolicyEngine does not
  set a custom width; do not reformat to 79). There is **no `black`** in the toolchain.
  - Format: `uv run ruff format .`
  - CI-style check: `uv run ruff format --check .`
- Imports grouped (stdlib, third-party, local) and alphabetized within groups.
- `snake_case` for functions/variables, `CamelCase` for classes.
- Type hints on public APIs; docstrings on public functions/classes; catch specific exceptions.
- One variable per file in country models (`variables/gov/...`), with statutory citations in
  comments. See the policyengine-model-development skill.

## JavaScript / React standards

New standalone tools and app-v2 use **bun** (`bun install`, `bun run`, `bunx`) — not npm/npx.

- Format: `bun run lint -- --fix && bunx prettier --write .`
- CI-style check: `bun run lint -- --max-warnings=0` (CI treats warnings as errors)
- Functional components with hooks only (no class components).
- PascalCase for component files, camelCase for utilities; keep components small and extract
  complex logic into hooks. See the policyengine-app skill for app-v2 specifics (ui-kit tokens,
  Vite `app/` + Next.js `website/`).

## Changelog: match the repo's mechanism

**Never edit `CHANGELOG.md` by hand.** Two live conventions:

- **Python repos (country models, core, policyengine.py, microcosm): towncrier.** Add a
  fragment under `changelog.d/`, commit it with your code; CI compiles fragments and bumps
  the version on merge. In these repos the old single-file format
  <!-- stale-ok -->
  (`changelog_entry.yaml`) is deprecated — do not recreate it.

  ```bash
  echo "Describe the change." > changelog.d/<branch-name>.<type>.md
  ```

  Fragment types: `added` (minor), `changed` (patch), `fixed` (patch), `removed` (minor),
  `breaking` (major). Do not run `make changelog` during PR creation, and do not commit
  `CHANGELOG.md` in your PR.

- **policyengine-app-v2** still appends user-facing lines to the rolling
  <!-- stale-ok -->
  `changelog_entry.yaml` at its root — that is the live convention there; follow it.

When in doubt, check which of `changelog.d/` or the yaml file exists at the repo root and
has recent commits.

## Git workflow

See the parent `PolicyEngine/CLAUDE.md` for the full workflow. Key points:

- **Branch on the PolicyEngine repo, not a fork** — fork PRs fail CI because they cannot access
  repository secrets (data/API tokens).
- Run `make format` (or the language formatter) before every commit.
- Never create versioned copies of files (`app_v2.py`, `Component_new.jsx`) — edit in place.
- Include "Fixes #123" in the PR description.

## Repo rename checklist

When renaming a PolicyEngine repository, references to the old name are hardcoded across the
org. Follow this to avoid broken links, builds, and embeds.

### 1. Search the org for all references

```bash
gh api "/search/code?q=org:PolicyEngine+OLD_REPO_NAME" --paginate | jq '.items[] | {repo: .repository.full_name, path: .path}'
```

Review every result — some are docs/changelogs (safe to update later), others break builds if
not updated before the rename.

### 2. Common places where repo names are hardcoded

| Location | What to look for | Example |
|----------|-----------------|---------|
| **GitHub Actions workflows** | `PUBLIC_URL`, checkout paths, artifact names | `PUBLIC_URL: https://policyengine.github.io/OLD_NAME` |
| **Iframe embeds in policyengine-app-v2** | `src` URLs in page components | components referencing `OLD_NAME.github.io` |
| **README badges and links** | Shield.io badges, repo links | `![CI](https://github.com/PolicyEngine/OLD_NAME/actions/...)` |
| **package.json / pyproject.toml** | `name`, `repository`, `homepage` fields | `"name": "old-name"` |
| **GitHub Pages URLs** | Any URL containing `policyengine.github.io/OLD_NAME` | Links in docs, blog posts, other READMEs |
| **CLAUDE.md** | Repo-specific instructions referencing the old name | Paths, URLs, skill references |
| **Import paths (Python)** | Package name derived from repo name | `from old_name import ...` |
| **Vercel / deployment configs** | Project names, domain aliases | `vercel.json`, Vercel dashboard settings |
| **policyengine-skills source** | Skill files referencing the repo | Links in `SKILL.md` files |

### 3. Cross-repo coordination

If the renamed repo is embedded in another site (iframe or GitHub Pages), **both repos need
updates**:

1. **In the renamed repo**: update `PUBLIC_URL` and self-referencing URLs in workflows, configs, docs.
2. **In the embedding repo**: update iframe `src` URLs, links, and any CI that depends on the old name.
3. **Deploy order**: push the renamed repo first (so the new URL is live), then the embedding repo.

### 4. After renaming

- GitHub redirects the old repo URL, but **GitHub Pages URLs do not redirect** —
  `policyengine.github.io/old-name` will 404.
- Verify GitHub Pages is re-enabled under the new repo settings if it was active.
- Re-run the org-wide search to catch anything missed:
  ```bash
  gh api "/search/code?q=org:PolicyEngine+OLD_REPO_NAME" --paginate | jq '.total_count'
  ```
- Update external references (policyengine.org posts, Notion, other READMEs) that link to the
  old GitHub Pages URL.

## Related skills

- **policyengine-writing** — prose style for PR bodies, blog posts, and docs.
- **policyengine-model-development** — country-model variable/parameter/test conventions.
- **policyengine-app** — app-v2 (ui-kit tokens, bun, Vite/Next layout) standards.
- **policyengine-plugin-maintenance** — standards for this skills repo and the Claude wrapper.
