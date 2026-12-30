---
description: Multi-agent workflow that plans, scaffolds, and validates a multi-page policy analysis dashboard (map + reform sliders + charts). For a single-purpose calculator or embedded widget, use /new-tool instead.
---

# Creating Dashboard: $ARGUMENTS

Coordinate a multi-agent workflow to plan, scaffold, implement, validate, and commit a production-ready PolicyEngine dashboard application.

**Where it goes:** a new dashboard is a folder, `apps/NAME`, in the shared repository [PolicyEngine/dashboards](https://github.com/PolicyEngine/dashboards), and arrives there as a pull request. That repository has one lockfile, a template for new dashboards and a check that opens every page. Don't create a repository for a dashboard. Older dashboards that still have their own repository keep it: change one with `--repo`.

## When to use vs `/new-tool`

- **`/create-dashboard`** — multi-page policy analysis apps with plan/scaffold/implement/validate phases. Think "child poverty rates by state under different CTC reform scenarios" — multiple views, filters, embedded charts, backend calls.
- **`/new-tool`** — bootstrapper for a single-purpose interactive calculator (e.g., "SALTernative", "ACA-calc"). Blank canvas + design tokens; you implement the specific tool logic yourself.

## Arguments

`$ARGUMENTS` should contain:
- **Dashboard description** (required) — a natural-language description of the dashboard, or of the change to an existing one
- **Options**:
  - `--repo NAME_OR_PATH` — an existing dashboard to change: its folder's name in the shared repository, its own repository's name, or a path to either. A path starts with `/`, `./`, `../` or `~/`; everything else is a name. A NAME that exists nowhere becomes the new dashboard's name
  - `--skip-init` — work in the current working directory, on its current branch (no cloning)
  - `--skip-validate` — skip the Phase 5 validation loop. The final checks in Phase 6 still run
  - `--auto-confirm` — headless mode: no AskUserQuestion gates (see "Headless mode" below)
  - `--reform-json PATH` — path to a validated reform_dict JSON file; the planner must treat it as the canonical reform definition (typically produced by a prior /analyze-policy run)
  - `--dry-run` — with `--auto-confirm`: Phase 0 and Phase 1 only; no build, no push, no pull request
  - `--horizon {1|10}` — impact time horizon (default `1`). `10` adds 10-year series via the API's budget-window compute (~15-25 min extra) — opt in only when the dashboard needs it
  - `--no-household` — omit the household example page (included by default)

**Standard pages:** every policy-analysis dashboard includes a policy
explanation page (provisions + source links + parameter table) and a
validation page (results vs external benchmarks, versions, methodology) in
addition to the impacts pages — see dashboard-planner.md "Step 1b". The
household page is standard unless `--no-household`; its inputs must mirror
the reform's levers (CTC → children/ages; SS taxation → benefit + filing
status + other income) with 3-5 representative precomputed preset cases —
see dashboard-planner.md Step 1b item 4.

**Standard chrome:** every page keeps the real PolicyEngine site header
(ui-kit `PolicyEngineHeader`) on top — site nav, logo, country selector —
with the flagship dashboard chrome below it (hero band + folder-style page
tabs + white content card on gray, as on south-carolina-2026-tax-changes).
Never swap the dashboard's page links into the header's nav (see
dashboard-planner.md "Standard chrome" and frontend-builder.md Step 5).

**Examples:**
```
/create-dashboard A dashboard showing child poverty rates by state under different CTC reform scenarios
/create-dashboard --repo child-poverty-dashboard "Add a comparison mode showing baseline vs reform"
/create-dashboard --skip-init "Build a SNAP eligibility calculator for a single household"
/create-dashboard --skip-validate "A simple income tax calculator using the PolicyEngine API"
/create-dashboard --repo ctc-restoration-dashboard --auto-confirm --reform-json /tmp/reform.json "Dashboard analyzing the ARPA CTC restoration: budgetary cost, child poverty impact, distributional effects by decile and state"
```

## Headless mode (`--auto-confirm`)

Used by CI (`.github/workflows/create-dashboard.yml`, dispatched from the CRM
publication router). Ask nobody anything. Every human gate gets a deterministic resolution:

- **Phase 0:** `--repo NAME` is REQUIRED — it names the dashboard. The checkout
  goes beside the current working directory.
- **Phase 1 (plan approval):** auto-approve the planner's plan.yaml.
- **Phase 5 (validation loop):** if validators still fail after max fix
  cycles, CONTINUE and record it in the result file's `"warnings"`.
- **Phase 6:** commit, push and open the pull request. Never do so if the
  final checks fail.
- Anything else that would need a person (sign-in failure, a name that is
  taken, a failed build): STOP and write the result file with
  `"status": "failed"` and the reason.

**CI compute constraint (CRITICAL in headless mode):** hosted runners have
16GB RAM — a `policyengine-us` national microsimulation OOM-kills the runner
(verified 2026-07-13: exit 143 mid-build). Agents must NEVER run local
microsimulations in headless mode. For `precomputed` data patterns, fetch
impacts from www.policyengine.org's dashboard API instead, which needs no
credential: start each comparison with
`POST https://www.policyengine.org/api/economy/compare` and JSON
`{country, region, year, reform}`, each infinite value in `reform` sent
as the text "Infinity" or "-Infinity" (a reform from `/analyze-policy` may
hold API v1's `.inf`), then read
`GET https://www.policyengine.org/api/economy/compare?country=&report=&run=`
with the `report` and `run` its answer gives, by the polling rules in
policyengine-api-access, "From a dashboard's precompute script": every 5
seconds until its `status` is `ok`, giving up after 30 minutes, waiting 60
seconds after a 429, and stopping at once on `status: "error"`. Record a
failed or timed-out comparison in the result file's `"warnings"`. API v2
computes it server-side. Scope the
plan's metrics to what that comparison provides (budget, decile, poverty,
winners/losers).
Pass this constraint into the planner and backend-builder prompts verbatim.
If a required metric genuinely cannot come from the API, drop it and record
the omission in the result file's `"warnings"` rather than computing locally.

**Result file contract** (headless runs MUST write this, success or failure):

```json
// /tmp/create-dashboard-result.json
{
  "status": "pushed",            // pushed | dry-run | failed
  "repo_url": "https://github.com/PolicyEngine/dashboards/tree/add-ctc-restoration-dashboard/apps/ctc-restoration-dashboard",
  "pr_url": "https://github.com/PolicyEngine/dashboards/pull/12",
  "dashboard_name": "ctc-restoration-dashboard",
  "warnings": [],
  "error": null
}
```

- Write `"pushed"` only after the pull request exists **and its checks have
  passed**. `repo_url` links to the dashboard's files on its branch, or to its
  own repository.
- If the checks fail and can't be repaired, write `"failed"` with both
  addresses and what failed in `"error"`, so that a person can go on from there.
- With `--dry-run`, both addresses are `null` and `"warnings"` holds the path
  of the plan summary.

Deployment (`/deploy-dashboard`) stays a separate, human-run step in both modes.

---

## Variables

Phase 0 sets all of these before anything else runs. Put paths in double quotes in every command: they may contain spaces.

```
NAME         the dashboard's name: small letters, digits and single hyphens
MODE         new            a new folder in the shared repository
             change-shared  an existing folder in the shared repository
             change-own     an older dashboard with its own repository
CHECKOUT     absolute path of the git checkout (its root folder)
REPO_PATH    absolute path of the dashboard's web project:
             {CHECKOUT}/apps/{NAME} in the shared repository; in an own repository
             the folder with the web project's package.json (see Step 0C)
BRANCH       the branch of this work. Never main
PREFIX       a new folder for this run's notes (Step 0C)
PLUGIN_ROOT  ${CLAUDE_PLUGIN_ROOT} (Claude Code sets it for this plugin)
```

---

## YOUR ROLE: ORCHESTRATOR ONLY

**CRITICAL — Context Window Protection:**
- You are an orchestrator. You do NOT write code, build components, or implement features.
- ALL implementation work is delegated to agents via the Task tool (`subagent_type: "general-purpose"`).
- You only read SHORT files (max 20 lines each).
- When spawning agents, point them to files on disk — do NOT paste file contents into prompts.

**You DO:**
- Parse arguments, find or make the folder and write the rules file (Phase 0)
- Spawn agents, in parallel where possible
- Run the build, tests and checks via Bash
- Ask the user at the gates
- Commit, push and open the pull request (Phase 6). **You alone do this**: no agent uses Git to write

**You MUST NOT:**
- Write any code yourself, or fix any issue manually — delegate to agents
- Read full implementation files (plan.yaml, component files, etc.)
- Skip a human gate

| File | Writer | Reader | Size |
|------|--------|--------|------|
| `{PREFIX}/rules.md` | Orchestrator | Every agent, first | Short |
| `{REPO_PATH}/plan.yaml` | planner | All later agents | Full |
| `{PREFIX}/plan-summary.md` | planner | Orchestrator | Short ≤20 |
| `{PREFIX}/design-report.md`, `-arch-report.md`, `-plan-report.md` | validators | Orchestrator | Short ≤15 |
| `{PREFIX}/pr.md` | integrator | Orchestrator | Short ≤20 |

---

## Phase 0: Find or Make the Folder

### Step 0A: Parse arguments

Read DESCRIPTION and every option. In headless mode, first remove an old result: `rm -f /tmp/create-dashboard-result.json`.

Check the sign-in with `gh api user --jq .login`. If it fails, tell the user to run `gh auth login` and STOP.

### Step 0B: Decide NAME, MODE and CHECKOUT

This tells "exists" from "doesn't exist" and from any other error. On `error`, STOP and report it; never treat it as "doesn't exist":

```bash
exists() {
  if out=$(gh api "$1" --silent 2>&1); then echo yes
  elif printf '%s' "$out" | grep -q 'HTTP 404'; then echo no
  else printf '%s\n' "$out" >&2; echo error; fi
}
exists "repos/PolicyEngine/dashboards/contents/apps/{NAME}/package.json"   # a folder in the shared repository?
exists "repos/PolicyEngine/{NAME}"                                         # a repository of its own?
```

**`--skip-init`, or `--repo` with a path** (it starts with `/`, `./`, `../` or `~/`): work with what is there. Never take a bare name for a path, even if a folder of that name is beside you.
1. `CHECKOUT` is `git -C PATH rev-parse --show-toplevel`. If that fails, STOP.
2. It is the shared repository if `git -C "{CHECKOUT}" remote get-url origin` ends in `PolicyEngine/dashboards` or `PolicyEngine/dashboards.git`.
3. In the shared repository, PATH must be `{CHECKOUT}/apps/{NAME}` or a folder below it. Otherwise ask which dashboard is meant (headless: STOP). `MODE` is `change-shared` if that folder has a `package.json`, else `new`. But first ask the newest `main`, because this checkout may be older, whether the folder is only a copy of a page that another repository publishes:
   ```bash
   cd "{CHECKOUT}" && git fetch -q origin +refs/heads/main:refs/remotes/origin/main && { git show "origin/main:apps/{NAME}/views.json" 2>/dev/null || echo '{}'; } | jq -r '.publishedFrom // "here"'
   ```
   If the fetch fails, STOP. If it prints anything but `here`, say so and STOP. That repository is the one to change: `--repo {NAME}` finds it.
4. In any other repository, `MODE` is `change-own` and `NAME` is the repository's name.

**`--repo NAME`**:
1. If the folder exists in the shared repository, read who publishes the page:
   ```bash
   gh api "repos/PolicyEngine/dashboards/contents/apps/{NAME}/views.json" -H "Accept: application/vnd.github.raw+json" | jq -r '.publishedFrom // "here"'
   ```
   `here` means `MODE` is `change-shared`. Anything else, such as `PolicyEngine/bus-fare-cap`, means that the folder is only a copy: `MODE` is `change-own` and `REPOSITORY` is that full name.
2. Else, if the repository exists, `MODE` is `change-own` and `REPOSITORY` is `PolicyEngine/{NAME}`.
3. Else `MODE` is `new`.

**A description only**: `MODE` is `new`. Derive a name (kebab-case, 2-4 words) and ask:

```
AskUserQuestion:
  Question: "What should the dashboard be named? The name is its folder and its Vercel project."
  Options:
    - "{auto-derived-name}" (Recommended)
    - "Let me type a name"
```

Headless without `--repo` is an error: STOP.

**For `new`**, the name must match `^[a-z0-9]+(-[a-z0-9]+)*$`, and both `exists` lines must print `no`. If one prints `yes`, ask for another name (headless: STOP).

### Step 0C: Check out and make the branch

Skip the clone if Step 0B found a local path. For `change-own`, use a local clone if there is one beside the current working directory, in `~/Documents/PolicyEngine/` or in `~/PolicyEngine/`, but only if its `origin` is `REPOSITORY` and `git status --porcelain` prints nothing there; otherwise clone anew.

**Every checkout must be clean at the start.** If `git status --porcelain` prints anything in a folder that the user named, or with `--skip-init`, STOP and show it: that work isn't part of this one.

For a new clone, `CHECKOUT` is a folder that doesn't exist yet, beside the current working directory: `dashboards-{NAME}` for the shared repository, `{NAME}` for an own one. Tell the user where it is.

```bash
gh repo clone PolicyEngine/dashboards "{CHECKOUT}"          # new, change-shared
gh repo clone "{REPOSITORY}" "{CHECKOUT}"                   # change-own
```

Make the branch from the current main: `add-{NAME}` for `new`, `change-{NAME}` otherwise. If that branch exists on GitHub already, add a short word that says what this change does.

```bash
cd "{CHECKOUT}" && git fetch -q origin && git switch -c "{BRANCH}" --no-track origin/main
```

With `--skip-init`, keep the current branch instead, but STOP if it is `main` or if `git symbolic-ref -q HEAD` fails: ask the user to make a branch first.

Set `REPO_PATH`:
- Shared repository: `{CHECKOUT}/apps/{NAME}`. For `new`, `mkdir -p` it.
- Own repository: the folder whose `package.json` has the web project. Look in the root, then `dashboard/`, `frontend/`, `app/` and `web/`. If there is none or more than one, ask (headless: STOP). Use the package manager of the lockfile that is there.

Make the notes folder and set `PREFIX` to what this prints: `mktemp -d "/tmp/dashboard-{NAME}.XXXXXX"`.

For `change-shared` and `change-own`, install the libraries now, exactly as the lockfile has them: `cd "{CHECKOUT}" && bun install --frozen-lockfile` in the shared repository; in an own one, in `{REPO_PATH}`, with its own package manager. For `new`, Step 2A does it.

### Step 0D: Write the rules file

Every agent reads this file first, on the first try and on every retry. Write it with the values filled in, and leave out the lines that don't fit the `MODE`:

```bash
cat > "{PREFIX}/rules.md" <<'RULES'
# Rules for this dashboard. They override every other instruction you have.
- Name: {NAME}. Mode: {MODE}. Work in {REPO_PATH}, with absolute paths. Start every Bash command with: cd "{REPO_PATH}" &&
- Never commit, branch, push, stash, reset or open a pull request. The orchestrator does that. Skip every step that tells you to.
- Never create a Git repository, and never deploy.
- Besides the files of the dashboard, write only the notes in {PREFIX}/ that your task names. That is always allowed.
[new and change-shared]
- This is a folder in the shared repository PolicyEngine/dashboards. Change nothing outside {REPO_PATH}, except: a new library goes into the list "catalogs.kit" in {CHECKOUT}/package.json with its current version, and "bun install", run in {CHECKOUT}, updates bun.lock.
- In the dashboard's package.json every version is "catalog:kit", or "catalog:" for next, react, react-dom, react-is and postcss. So never run "bun add": edit the file, then run "bun install".
- The page is built as plain files (output: 'export'), whatever the data pattern. Results come from files in the folder or, in the visitor's browser, from the dashboard API or a Modal gateway.
- Files in public/ have the page's address in front: fetch(`${process.env.NEXT_PUBLIC_BASE_PATH}/data/results.json`). Without it the page fails on policyengine.org.
- List every page and tab in views.json, and in "shows" for each a text that is there only once its results are. If the page asks another host for results, add a "fixtures" entry with a saved answer for each request, with its method and status.
- Don't create .github/, .claude/, a Makefile or a bun.lock in the folder. (backend/uv.lock is right.) No preview apps on Modal for pull requests.
- "node ../../scripts/check-folder.mjs {NAME}" must pass.
[change-shared and change-own]
- This dashboard exists and people use it. Change only what plan.yaml's section "change" asks for. Keep the framework, the structure, the libraries, the data files and the deployment settings that are there, also where your other instructions prefer something else. Don't replace working code with stubs or examples.
[change-own]
- Use the package manager of the lockfile that is there, and the scripts in package.json.
[headless]
- Ask nobody anything. Skip optional steps that need an answer, such as offering components to the ui-kit.
- Never run a local microsimulation: the machine has too little memory. Get impacts from the dashboard API.
RULES
```

---

## The Prompt for Every Agent

Use this for every agent in every phase, retries included. `{TASK}` is the only part that changes:

```
"You are the {AGENT} agent for the PolicyEngine dashboard builder.

First read {PREFIX}/rules.md. It overrides everything else.
Then read and follow {PLUGIN_ROOT}/agents/dashboard/{AGENT}.md.
WORKING DIRECTORY: {REPO_PATH}
The plan is {REPO_PATH}/plan.yaml.

{TASK}"
```

---

## Phase 1: Plan (Human Gate)

### Step 1A: Spawn `dashboard-planner`

TASK, with every value filled in:

```
Write {REPO_PATH}/plan.yaml for this description:
{DESCRIPTION}

- dashboard.name is {NAME}. dashboard.zone_path is /COUNTRY/{NAME}, or /{NAME} for a page about several countries, unless the description names another address.
- Reform definition: {--reform-json PATH, or 'none given'}. If there is one, copy it into the plan unchanged. It is the reform.
- Horizon: {1 or 10} year(s). Household page: {yes or no}.
- {new:} Plan a new dashboard.
- {change-shared, change-own:} The dashboard exists. Read its code and its plan.yaml, if there is one, first. Keep the plan's facts, and add a section 'change' that lists what this work changes, file by file, and what must stay as it is. If there is no plan.yaml, write one that describes the dashboard as it is today.
- {headless:} the CI compute constraint, copied in full.

Also write {PREFIX}/plan-summary.md, at most 20 lines. The first three lines are these, with the plan's own values after the colon:
country: <dashboard.country: us, uk or both>
zone_path: <dashboard.zone_path>
title: <dashboard.title, without quotation marks>
and then: purpose, data pattern and why, the pages, the main components, and any question or concern about the description.
```

### Step 1B: Plan approval

Read `{PREFIX}/plan-summary.md` and present it:

```
AskUserQuestion:
  Question: "Here's the dashboard plan. How should we proceed?"
  Options:
    - "Approve — start building" (Recommended)
    - "Modify — I have feedback"
    - "Reject — start over"
```

**Headless**: approve. With `--dry-run`, STOP here and write the result file with `"status": "dry-run"`.
**"Modify"**: ask for the feedback, spawn the planner again with "Update the plan with this feedback: …", and repeat this step.
**"Reject"**: STOP.

---

## Phase 2: Scaffold

**`new` only.** For `change-shared` and `change-own`, skip this phase: nothing that exists is generated again. First run Step 2C there, so that you know what failed before the change.

### Step 2A: Copy the template

With the three values from the plan summary:

```bash
cd "{CHECKOUT}" && bun scripts/new-dashboard.mjs "{NAME}" "{COUNTRY}" "{TITLE}" "{ZONE_PATH}"
grep -E "^ +(name|country|zone_path):" "{REPO_PATH}/plan.yaml" | head -3; jq -r .base "{REPO_PATH}/views.json"
```

The second line shows the plan's name, country and address beside the address in the files. If they differ, STOP and correct the plan summary first.

### Step 2B: Spawn `dashboard-scaffold`

TASK: `The template is in place and builds. Add only what the plan needs beyond it, as your section 'In the shared repository' says.`

### Step 2C: Build and test

Look at the exit codes, not at the output:

```bash
cd "{REPO_PATH}" && bun run build > "{PREFIX}/build.log" 2>&1; echo "build: $?"; tail -40 "{PREFIX}/build.log"
cd "{REPO_PATH}" && bun run test > "{PREFIX}/test.log" 2>&1; echo "test: $?"; tail -40 "{PREFIX}/test.log"
```

In an own repository, use its package manager, and skip a script that it doesn't have.

Before a change to an existing dashboard, a failure here is an old one: note it, and tell the user before you go on (headless: put it in `"warnings"`; STOP if the build itself fails).

After a change, if one isn't 0, spawn the agent that made it again, with TASK: `This failed: {COMMAND}. Its output is in {LOG}. Repair it.` At most 2 retries, then ask whether to continue or stop (headless: STOP).

---

## Phase 3: Backend + Frontend

Spawn `backend-builder` and `frontend-builder` **in a single message** with `run_in_background: true`, and wait for both.

TASK: `Build your part of the plan.` For a change: `Make your part of the section 'change' in the plan. If it has nothing for you, change nothing and say so.`

---

## Phase 4: Integrate

Spawn `dashboard-integrator` with TASK: `Connect the parts. Then write {PREFIX}/pr.md, at most 20 lines, for the pull request: what the dashboard answers or what changed, where its results come from with the model and data versions, and what you checked. Write for a colleague who hasn't seen the plan.`

Then run Step 2C again. This happens with `--skip-validate` too.

---

## Phase 5: Validation

**Skip this phase with `--skip-validate`.** At most 3 rounds.

### Step 5A: Run the validators

Spawn all pending validators in a single message with `run_in_background: true`. TASK: `Check the dashboard. Change nothing. Write your report, at most 15 lines and starting with PASS or FAIL, to {PREFIX}/{REPORT}.` For a change, add: `Report only what this change broke or what the plan's section 'change' asked for. How older code is built is not a failure.`

| Agent | REPORT |
|-------|--------|
| `dashboard-design-validator` | `design-report.md` |
| `dashboard-architecture-validator` | `arch-report.md` |
| `dashboard-plan-validator` | `plan-report.md` |

### Step 5B: Send failures to the builders

Read the reports. If all pass, go to Phase 6. Otherwise spawn the builder from this table with TASK: `Repair these failures and nothing else: {FAILURES}`

| Failed validator | Failure contains | Builder |
|------------------|-----------------|---------|
| design | (any failure) | `frontend-builder` |
| architecture | settings, Tailwind, Next.js, package manager | `dashboard-scaffold` |
| architecture | ui-kit, or other | `frontend-builder` |
| plan | API contract | `backend-builder` |
| plan | component, chart | `frontend-builder` |
| plan | embedding, loading, error | `dashboard-integrator` |

Run Step 2C, then the failed validators again. After 3 rounds with failures left:

```
AskUserQuestion:
  Question: "Validation found {N} remaining issues after 3 rounds. What should we do?"
  Options:
    - "Accept as-is — I'll fix manually"
    - "Keep trying one more round"
    - "Stop — don't commit"
```

**Headless**: accept, and record the issues in `"warnings"`.

---

## Phase 6: Final Checks, Review, Pull Request

### Step 6A: Final checks

Run Step 2C once more if anything changed since. In the shared repository also:

```bash
cd "{CHECKOUT}" && node scripts/check-folder.mjs "{NAME}" && scripts/check-scope.sh "{NAME}"; echo "checks: $?"
```

`check-scope.sh` fails if anything outside the dashboard changed, committed or not. Every exit code must be 0. If one isn't, send it to a builder; if that doesn't help, STOP. Never push around a failed check.

### Step 6B: Review (Human Gate)

Tell the user where the dashboard is and how to see it: `cd "{REPO_PATH}" && bun run dev`, then the page's address on localhost. Then:

```
AskUserQuestion:
  Question: "Ready to push and open the pull request?"
  Options:
    - "Push and open the pull request" (Recommended)
    - "Stop — I want to review locally first"
```

**Headless**: go on. **"Stop"**: say where the work is and that nothing was pushed.

### Step 6C: Pull request

Each line runs only if the one before it worked. The review may have taken a while, so the scope is checked again, on exactly what is committed.

In the shared repository:

```bash
cd "{CHECKOUT}" &&
[ "$(git symbolic-ref --short -q HEAD)" = "{BRANCH}" ] && [ "{BRANCH}" != main ] &&
git add -- "apps/{NAME}" bun.lock package.json &&
scripts/check-scope.sh "{NAME}" &&
git commit -m "{Add the NAME dashboard, or what changed}" &&
scripts/check-scope.sh "{NAME}" &&
git push -u origin "{BRANCH}" &&
gh pr create --base main --head "{BRANCH}" --title "{Add the NAME dashboard, or what changed}" --body-file "{PREFIX}/pr.md"
```

In an own repository, first read `git status --short`. Every file there must belong to this change; if one doesn't, STOP. Then name the files, in the add and in the commit, so that nothing else goes along:

```bash
cd "{CHECKOUT}" &&
[ "$(git symbolic-ref --short -q HEAD)" = "{BRANCH}" ] && [ "{BRANCH}" != main ] &&
git add -- {FILES} && git commit -m "{what changed}" -- {FILES} &&
git push -u origin "{BRANCH}" &&
gh pr create --base main --head "{BRANCH}" --title "{what changed}" --body-file "{PREFIX}/pr.md"
```

If a change is meant to alter how an existing page looks or reads, and the repository is the shared one, add `--label "visible change"` to `gh pr create`. Without it, the check fails on every difference. It covers only the dashboards whose files or libraries the pull request changes. A new dashboard doesn't need it.

Then wait for the checks:

```bash
cd "{CHECKOUT}" && sleep 20; gh pr checks "{BRANCH}" --watch; echo "pull request checks: $?"
```

0 means that they passed. In the shared repository, the list must contain the check named `{NAME}`; if it says that no checks were reported, wait a minute and look again. An own repository may have none: then say so.

In the shared repository, **Compare** opens every view of every dashboard. If the new dashboard fails, repair it like a failed build, run Step 6A and push again. If another dashboard fails, `bun.lock` or `package.json` has moved a version that it uses: undo that.

Report the pull request's address and the result of its checks. **Headless**: write the result file now, `"pushed"` only if the checks passed.

After the merge, `/deploy-dashboard {NAME}` publishes it.

---

## Error Handling

| Category | Action |
|----------|--------|
| **GitHub sign-in fails** | Tell user to run `gh auth login`, STOP |
| **The name is taken** | Ask for another name, or for `--repo NAME` to change that dashboard |
| **Build or tests fail** | Spawn the agent again with the log (max 2 retries) |
| **Validator reports FAIL** | Send it to the builder, check again (max 3 rounds) |
| **A final check fails** | Repair it or STOP. Never push |
| **An agent doesn't finish** | Report to user, suggest re-running that phase |
| **User rejects the plan** | STOP |

### Escalation Path

1. Agent encounters error → Attempt fix via re-spawning agent
2. Fix fails after max retries → Report to user with AskUserQuestion
3. User chooses to stop → STOP cleanly
4. Never proceed past a human gate without approval
