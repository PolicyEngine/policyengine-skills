---
description: Create a draft PR, wait for CI within a budget, and mark it ready after checks pass and GitHub reports it mergeable
---

# Create a PR with CI verification

## Workflow

1. Create a draft PR in the selected PolicyEngine repository.
2. Wait for the base branch's required checks and CI results within the wait budget.
3. Mark the PR ready when CI passes for the current head and the PR is mergeable.
4. Hand failed checks to the installed `fix-pr` skill with the PR URL and failed job
   evidence. Include actionable CI diagnoses even without review findings. Follow its
   posting and fix plan approvals. If a fix is pushed, rerun Step 5.

## Step 1: Determine the repository and branch

Use the PolicyEngine repository selected for this work. Inspect the repository GitHub
CLI resolves from this checkout. If it resolves to a fork, select the intended
PolicyEngine base repository explicitly.

```bash
repo_info=$(gh repo view --json nameWithOwner,defaultBranchRef \
  --jq '[.nameWithOwner, .defaultBranchRef.name] | @tsv') || exit $?
IFS=$'\t' read -r BASE_REPO BASE_BRANCH <<< "$repo_info"
CURRENT_BRANCH=$(git branch --show-current)
if [[ -z $CURRENT_BRANCH || $CURRENT_BRANCH == "$BASE_BRANCH" ||
      $CURRENT_BRANCH == main || $CURRENT_BRANCH == master ]]; then
  echo "Check out a feature branch before creating a PR."
  exit 1
fi
git remote -v
```

If you select the base repository explicitly, pass its `OWNER/REPO` to `gh repo view`
and use the returned repository and default branch. Set `BASE_REMOTE` to the Git remote
whose fetch and push URLs point to `BASE_REPO`. Use a feature branch in that repository.

```bash
git fetch "$BASE_REMOTE" "$BASE_BRANCH" || exit $?
BASE_SHA=$(git rev-parse FETCH_HEAD) || exit $?
```

## Step 2: Gather PR context

Run in parallel to gather information:

```bash
git status
git diff "${BASE_SHA}...HEAD"
git log "${BASE_SHA}..HEAD" --oneline
```

Look up existing PRs by head and base branch, then verify the repository and branches
on each match.

```bash
existing_prs=$(gh api --method GET --paginate "repos/$BASE_REPO/pulls" \
  -f "head=${BASE_REPO%%/*}:$CURRENT_BRANCH" -f "base=$BASE_BRANCH" -f state=all) || exit $?
matching_prs=$(jq -r --arg repo "$BASE_REPO" --arg head "$CURRENT_BRANCH" \
  --arg base "$BASE_BRANCH" '
  .[] | select(.head.repo.full_name == $repo and .head.ref == $head and .base.ref == $base)
  | [.html_url, (if .merged_at then "merged"
                elif .state == "open" and .draft then "draft"
                else .state end)] | @tsv
' <<< "$existing_prs") || exit $?
if [[ -n $matching_prs ]]; then
  printf '%s\n' "$matching_prs"
  exit 0
fi
```

Continue to Step 3 only when the lookup succeeds and finds no match. Use the installed
`review-program` or `fix-pr` skill if the user requests a review or fixes on an existing PR.

## Step 3: Create the PR title and body

Based on the changes (read from git diff and commit history):

**Title:** Concise summary of changes (50 chars max)

**Body format:**
```markdown
## Summary
- Bullet point 1
- Bullet point 2

## Changes
- Specific change 1
- Specific change 2

## Testing
- Test approach
- Verification steps

## Checklist
- [ ] Tests pass locally
- [ ] Code formatted (make format)
- [ ] Changelog entry created (if applicable)

---

🤖 Generated with [Claude Code](https://claude.com/claude-code)

Co-Authored-By: Claude <noreply@anthropic.com>
```

## Step 4: Create the draft PR

Push the branch to the selected repository and capture the URL printed by `gh pr create`.

```bash
git push -u "$BASE_REMOTE" "HEAD:refs/heads/$CURRENT_BRANCH" || exit $?
PR_URL=$(gh pr create --repo "$BASE_REPO" --base "$BASE_BRANCH" --head "$CURRENT_BRANCH" \
  --title "PR Title Here" \
  --body "$(cat <<'EOF'
PR body here
EOF
)" \
  --draft) || exit $?
printf 'Created draft PR: %s\n' "$PR_URL"
```

## Step 5: Wait for CI checks and verify readiness

Load the `policyengine-standards` skill and run its complete step 2 CI wait snippet
in a separate Bash tool call with `PR_URL` set to the draft's full URL. Keep the
snippet's explicit Bash invocation so it runs under Bash even in a zsh session.

Set Bash `run_in_background: true` and set `timeout` above `CI_WAIT_BUDGET` with room
for the final diagnostic read. For the default 90-minute budget, set `timeout: 5520000`.
Follow the job through exit in this session and read its output.
[Claude Code background command limits](https://code.claude.com/docs/en/tools-reference#time-limit-for-background-commands)

The shared wait requires results for the base branch's required checks, at least one
passing check, only passing or skipped checks, and `MERGEABLE` on the verified base and
head. It names any requirement it cannot verify and keeps the draft.
Report the wait's result and the listed checks or requirements.

## Step 6: Fix failed checks

Hand failed checks to the installed `fix-pr` skill with the PR URL and failed job
evidence. Pass the PR number as the skill's argument and supply the full URL, failing
head SHA, check snapshot, and relevant job logs as context. Scope its GitHub commands to
the base repository from the URL (set `GH_REPO` to that `OWNER/REPO`). Include
actionable CI diagnoses in the fix plan even when there are no review findings.
Follow its posting and fix plan approvals. If a fix is pushed, rerun Step 5.

## Usage examples

**Basic:**
```bash
# Make changes, commit
git add .
git commit -m "Add feature"

# Create PR (command waits for CI)
/create-pr
```

**With custom title:**
```bash
# Command can accept optional arguments
/create-pr "Add California EITC implementation"
```

**Existing PR:** Run `/create-pr` to report the existing PR and exit. After pushing a
fix to an existing draft, run the shared wait from Step 5 with that PR's URL.

## Integration with other commands

After `/encode-policy-v2`, use `/create-pr` if the branch has no PR yet.

## CI duration expectations

**By repository (based on actual data):**
- **policyengine-app:** 3-6 minutes (fast)
- **policyengine-uk:** 9-12 minutes (medium)
- **policyengine-api:** ~30 minutes (slow)
- **policyengine-us:** 60-75 minutes (very slow - population simulations)

The shared wait defaults to 90 minutes from the start of the wait.
