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
step 1. Paste the Bash heredoc even when the calling shell is zsh.

- **Claude Code:** Set Bash `run_in_background: true`. Set the tool `timeout` in milliseconds
  above `CI_WAIT_BUDGET` to leave room for termination and `gh pr ready`. Use
  `timeout: 5520000` for the default 90-minute wait. Keep the tool timeout within
  the two-hour unattended Bash limit. Follow the task through exit and read its output.
  [Claude Code background command limits](https://code.claude.com/docs/en/tools-reference#time-limit-for-background-commands)
- **Codex:** Use interactive `exec_command` with a short `yield_time_ms`. If it returns
  a session ID, poll with `write_stdin` and empty `chars` until exit.

Use GNU `timeout` (or `gtimeout`), `jq`, and GitHub CLI 2.106.0 or later. Use
`gh pr checks --watch` for reported checks. Read the base branch's active rules
and classic protection when the branch is protected. Watch all checks only
when those reads confirm there are no required checks. If required checks
appear during that watch, switch to them once their configuration is verified.

Leave the PR in draft if any required result or configuration is unavailable.
If the test merge commit has a status or check run, leave the PR in draft and
report the commit that needs verification. GitHub can use its results in place
of the head's. [GitHub guidance on required status checks](https://docs.github.com/en/pull-requests/collaborating-with-pull-requests/collaborating-on-repositories-with-code-quality-features/troubleshooting-required-status-checks#conflicts-between-head-commit-and-test-merge-commit)

```bash
# 2. Wait for CI and verify readiness.
bash -s -- "${PR_URL:-}" "${CI_WAIT_BUDGET-90m}" <<'CI_WAIT'
url=$1 budget=$2
if [[ ! $url =~ ^https://github\.com/([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+)/pull/([1-9][0-9]*)$ ]]; then
  echo "Set PR_URL to the full GitHub pull request URL." >&2
  exit 2
fi
repo="repos/${BASH_REMATCH[1]}" pr="$repo/pulls/${BASH_REMATCH[2]}"
if [[ ! $budget =~ ^([0-9]+([.][0-9]*)?|[.][0-9]+)[smhd]?$ || ! $budget =~ [1-9] ]]; then
  echo "Set CI_WAIT_BUDGET to a positive duration, such as 90m." >&2
  exit 2
fi
for timer in timeout gtimeout; do
  [[ $("$timer" --version 2>/dev/null) == *"GNU coreutils"* ]] && break
done
if [[ $("$timer" --version 2>/dev/null) != *"GNU coreutils"* ]]; then
  echo "GNU timeout or gtimeout is required. PR remains draft." >&2
  exit 2
fi

scratch=$(mktemp -d) || exit 2
trap 'rm -rf -- "$scratch"' EXIT
github() { gh api --hostname github.com "$@"; }
candidate() {
  local pull base branch
  pull=$(github "$pr") || return
  base=$(jq -er '.base.ref | @uri' <<< "$pull") || return
  branch=$(github "$repo/branches/$base") || return
  jq -cer --argjson branch "$branch" '
    select(.state == "open" and .base.ref == $branch.name)
    | {head: .head.sha, base: $branch.name, tip: $branch.commit.sha,
       merge: .merge_commit_sha, mergeable, draft, protected: $branch.protected}
    | select(all([.head, .base, .tip][]; type == "string" and length > 0)
             and all([.draft, .protected][]; type == "boolean"))
  ' <<< "$pull"
}
identity() { jq -cr '[.head, .base, .tip]' <<< "$1"; }
export url repo pr timer scratch
export -f github candidate identity

status=0
"$timer" --kill-after=2s "$budget" bash -s <<'WATCH' || status=$?
blocked() {
  printf '%s PR remains draft.\n' "$1" >&2
  exit 1
}
requirements() {
  local rules classic='{}'
  rules=$(github "$repo/rules/branches/$base") || return
  if [[ $(jq -r .protected <<< "$start") == true ]]; then
    classic=$(github "$repo/branches/$base/protection") || {
      echo "Cannot read classic branch protection for $base." >&2
      return 1
    }
  fi
  jq -cer --argjson classic "$classic" '
    if type != "array" or ($classic | type) != "object"
       or any(.[]; (.type | type) != "string") then error("Invalid branch policy response") else . end
    | [.[] | .type | select(IN("workflows", "code_scanning", "required_deployments",
                                "merge_queue", "copilot_code_review"))] as $unsupported
    | if ($unsupported | length) > 0 then
        error("Cannot verify branch requirements: " + ($unsupported | unique | join(", ")))
      else . end
    | ([.[] | select(.type == "required_status_checks") | .parameters.required_status_checks[]]
       + ($classic.required_status_checks.checks // [])) as $checks
    | ($checks | map({name: .context, app: (.integration_id // .app_id // -1)}) | unique) as $sources
    | ($sources | group_by(.name) | map(select(length > 1) | .[0].name)) as $ambiguous
    | if ($ambiguous | length) > 0 then
        error("Cannot verify check sources for: " + ($ambiguous | join(", ")))
      else ($sources | map(.name)) + ($classic.required_status_checks.contexts // []) end
    | if all(.[]; type == "string" and length > 0) then unique else error("Invalid required check name") end
  ' <<< "$rules"
}
start=$(candidate) || blocked "Cannot read the PR head and live base."
if [[ $(jq -r .draft <<< "$start") != true ]]; then
  echo "Expected a draft PR. Readiness was not requested." >&2
  exit 1
fi
base=$(jq -r '.base | @uri' <<< "$start")
required=$(requirements) || blocked "Cannot verify required check configuration for $(jq -r .base <<< "$start")."
scope=(--required)
[[ $required == '[]' ]] && scope=()
fields=name,bucket,state,link
watch_status=124
while :; do
  if [[ ${#scope[@]} == 0 ]]; then
    probe_status=0
    gh pr checks "$url" --required --json "$fields" >/dev/null 2>"$scratch/errors" || probe_status=$?
    probe_error=$(< "$scratch/errors")
    [[ -z $probe_error ]] || printf '%s\n' "$probe_error" >&2
    if [[ $probe_status == 0 ]]; then
      required=$(requirements) || blocked "Required results appeared but their configuration is unavailable."
      [[ $required != '[]' ]] || blocked "Required results appeared but the branch policy lists none."
      echo "Required checks appeared. Switching to the required-check watch."
      scope=(--required)
    elif [[ $probe_status != 1 || $probe_error != *"no required checks reported on the "* &&
            $probe_error != *"no checks reported on the "* ]]; then
      blocked "Cannot determine whether required results have appeared."
    elif [[ $watch_status != 124 ]]; then
      break
    fi
  fi
  watch_status=0
  if [[ ${#scope[@]} == 0 ]]; then
    "$timer" --foreground --kill-after=2s 12s gh pr checks "$url" --watch --fail-fast --interval 10 \
      2>"$scratch/errors" || watch_status=$?
  else
    gh pr checks "$url" --required --watch --fail-fast --interval 10 \
      2>"$scratch/errors" || watch_status=$?
  fi
  watch_error=$(< "$scratch/errors")
  [[ -z $watch_error ]] || printf '%s\n' "$watch_error" >&2
  : >"$scratch/errors"
  if [[ $watch_status == 1 && $watch_error == *"no checks reported on the "* ]]; then
    echo "No checks reported yet. Waiting for CI."
    sleep 10
    watch_status=124
  elif [[ ${#scope[@]} != 0 ]]; then
    if [[ $watch_status == 1 && $watch_error == *"no required checks reported on the "* ]]; then
      blocked "Missing required results: $(jq -r 'join(", ")' <<< "$required")."
    fi
    break
  fi
done
[[ $watch_status == 0 ]] || blocked "CI watch exited $watch_status."

checks=$(gh pr checks "$url" "${scope[@]}" --json "$fields") || blocked "Cannot read final CI results."
printf 'CI results for the observed candidate:\n%s\n' "$checks"
if [[ ${#scope[@]} != 0 ]]; then
  missing=$(jq -cer --argjson required "$required" '$required - map(.name)' <<< "$checks") ||
    blocked "Invalid final CI results."
  [[ $missing == '[]' ]] || blocked "Missing required results: $(jq -r 'join(", ")' <<< "$missing")."
  jq -e --argjson required "$required" '
    all(.[]; .bucket == "pass" and (.name as $name | $required | index($name) != null))
  ' <<< "$checks" >/dev/null || blocked "Required results do not match the verified policy or are not all passing."
else
  jq -e 'any(.[]; .bucket == "pass") and all(.[]; .bucket == "pass" or .bucket == "skipping")' \
    <<< "$checks" >/dev/null || blocked "CI needs at least one pass and only passes or skips."
fi

checked=$(candidate) || blocked "Cannot read the candidate after checking CI."
if [[ $(jq -c 'del(.merge, .mergeable)' <<< "$checked") != $(jq -c 'del(.merge, .mergeable)' <<< "$start") ]]; then
  blocked "PR candidate changed from $start to $checked."
fi
final_required=$(requirements) || blocked "Cannot recheck the required check configuration."
[[ $final_required == "$required" ]] || blocked "Required checks changed to $final_required. Rerun the wait."
head=$(jq -r .head <<< "$checked")
tip=$(jq -r .tip <<< "$checked")
[[ $(jq -r .mergeable <<< "$checked") == true ]] || blocked "GitHub did not confirm that the PR is mergeable."
merge=$(jq -er '.merge | strings | select(length > 0)' <<< "$checked") ||
  blocked "The test merge commit is unavailable."
parents=$(github "$repo/git/commits/$merge" --jq '.parents | map(.sha) | join(" ")') ||
  blocked "Cannot verify the test merge commit parents."
[[ $parents == "$tip $head" ]] || blocked "Test merge commit $merge does not match live base $tip and head $head."
for endpoint in "status" "check-runs?filter=all&per_page=1"; do
  count=$(github "$repo/commits/$merge/$endpoint" --jq .total_count) ||
    blocked "Cannot read $endpoint for test merge commit $merge."
  [[ $count == 0 ]] || blocked "Test merge commit $merge has results or an unavailable count for $endpoint."
done
final=$(candidate) || blocked "Cannot recheck the PR head and live base."
[[ $final == "$checked" ]] || blocked "PR candidate changed from $checked to $final."
identity "$final" >"$scratch/verified"
WATCH

if [[ $status != 0 ]]; then
  [[ ! -s $scratch/errors ]] || printf '%s\n' "$(< "$scratch/errors")" >&2
  if [[ $status == 124 || $status == 137 ]]; then
    printf 'CI wait ran out of time (%s). PR remains draft.\n' "$budget" >&2
  fi
  "$timer" --kill-after=2s 10s bash -s <<'SNAPSHOT' || echo "Final CI snapshot unavailable." >&2
head=$(github "$pr" --jq .head.sha) && [[ -n $head && $head != null ]] || exit 1
checks=$(gh pr checks "$url" --json name,bucket,state,link) || exit 1
final_head=$(github "$pr" --jq .head.sha) || exit 1
if [[ $head != "$final_head" ]]; then
  printf 'Head moved from %s to %s during the final CI read.\n' "$head" "$final_head" >&2
  exit 1
fi
printf 'Final CI snapshot for %s (%s):\n%s\n' "$head" "$url" "$checks"
if jq -e 'any(.[]; .bucket == "fail" or .bucket == "cancel")' <<< "$checks" >/dev/null; then
  echo "The current head has failed or cancelled checks. Hand the snapshot to fix-pr."
fi
SNAPSHOT
  exit "$status"
fi

approved=$(< "$scratch/verified")
ready_status=0
"$timer" --kill-after=2s 10s gh pr ready "$url" || ready_status=$?
after=$("$timer" --kill-after=2s 10s bash -c candidate) || after=
if (( ready_status != 0 )); then
  printf 'Ready request exited %s. Checking the observed PR state.\n' "$ready_status" >&2
fi
if [[ -z $after || $(identity "$after") != "$approved" ]]; then
  printf 'Verified [head, base branch, base tip] %s. After the request: %s.\n' \
    "$approved" "${after:-unavailable}" >&2
  if [[ -z $after || $(jq -r .draft <<< "$after") != true ]]; then
    "$timer" --kill-after=2s 10s gh pr ready "$url" --undo ||
      echo "Convert-to-draft request failed or lost its response." >&2
  fi
  draft=$("$timer" --kill-after=2s 10s bash -c 'github "$pr" --jq .draft') || draft=
  if [[ $draft == true ]]; then
    echo "Confirmed PR is draft after the candidate changed or could not be verified."
  else
    echo "Could not confirm the PR is draft. Ask a maintainer to verify it on GitHub." >&2
  fi
  exit 1
fi
if [[ $(jq -r .draft <<< "$after") == true ]]; then
  echo "Observed PR still in draft after the ready request."
  (( ready_status != 0 )) && exit "$ready_status"
  exit 1
fi
printf 'Confirmed PR ready for verified [head, base branch, base tip] %s.\n' "$approved"
CI_WAIT
```

The CI budget covers the watch and final verification. A failed wait gets
up to 10 seconds for a final check snapshot. The ready request has its own
10-second limit. Read the PR after the request, even if it timed out or lost
its response. If the candidate moved, convert the PR back to draft and
confirm its state. GitHub cannot make the update conditional on a SHA.
[GitHub CLI ready manual](https://cli.github.com/manual/gh_pr_ready)

If the final snapshot confirms a failure or cancellation, pass the PR number
to the installed `fix-pr` skill. Include the full URL, failing head SHA, check
results, and available job logs. Scope its GitHub commands to the base
repository from the URL by setting `GH_REPO` to its `OWNER/REPO`. Follow the
skill's posting and fix-plan approvals. After a fix is pushed, rerun step 2
on the existing draft.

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
