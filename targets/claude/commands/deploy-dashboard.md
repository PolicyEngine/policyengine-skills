---
description: Publishes a merged PolicyEngine dashboard on Vercel (and its backend on Modal) and connects it to policyengine.org
---

# Deploying dashboard: $ARGUMENTS

Publish a finished PolicyEngine dashboard. Run this AFTER its pull request is merged into `main`.

`$ARGUMENTS` names the dashboard. If it doesn't, and you aren't in a dashboard's folder, ask.

## Skills Used

- **policyengine-tools** — how dashboards connect to policyengine.org, and the Modal gateway pattern
- **policyengine-cloud-costs** — what may stay running after the deploy, and the declared exceptions to report (only with a Modal backend)

## Step 1: Find the Dashboard and Check That It Is Merged

New dashboards are folders, `apps/NAME`, in the shared repository [PolicyEngine/dashboards](https://github.com/PolicyEngine/dashboards). Older ones have their own repository. If `git remote get-url origin` ends in `PolicyEngine/dashboards` or `PolicyEngine/dashboards.git`, you are in the shared one. If the dashboard isn't in the current checkout, clone its repository.

In the shared repository, look at `apps/NAME/views.json`. If it has `publishedFrom`, the folder is only a copy: work in the repository that it names instead.

Set two paths and use them in every command below, in double quotes:
- `CHECKOUT`: `git rev-parse --show-toplevel`
- `WEB`: `{CHECKOUT}/apps/NAME` in the shared repository. In an own one, the folder whose `package.json` has the web project: the root, `dashboard/`, `frontend/`, `app/` or `web/`

```bash
cd "{CHECKOUT}" && git fetch -q origin &&
[ "$(git rev-parse HEAD)" = "$(git rev-parse origin/main)" ] && [ -z "$(git status --porcelain)" ] && echo "on the merged main"
```

If this doesn't print "on the merged main", STOP. Say what is missing: GitHub couldn't be reached, the pull request isn't merged yet, `main` is behind (`git switch main && git pull`), or there are changes that aren't committed. **Never merge or push to `main` here**, and don't suggest it: merging happens in the pull request, after its checks.

## Step 2: Read the Plan

From `{WEB}/plan.yaml`:
- `data_pattern` — only `custom-modal` has a backend (Step 3)
- `dashboard.zone_path` — the page's address on policyengine.org
- `embedding.register_in_apps_json` — whether it is listed on the research page (Step 5)

An older dashboard may have no plan. Then read the address from `basePath` in its Next.js settings, and look for a `backend/` folder.

## Step 3: Deploy the Backend (only `custom-modal`)

See the `policyengine-tools` skill (Pattern C: Modal gateway + worker + polling).

### 3a. Authentication check (human gate)

```bash
modal token info
modal profile list
```

Present the output to the user. Verify:
- Active profile is `policyengine`
- Workspace is `policyengine`

**If authentication fails or shows wrong workspace:** Stop and display instructions:

> **Modal authentication required.** Your CLI is not configured for the `policyengine` workspace.
>
> Please run:
> ```bash
> modal token new --profile policyengine
> modal profile activate policyengine
> ```
>
> If you don't have access, ask a PolicyEngine workspace owner for an invite.

**Do NOT proceed until `modal token info` shows `Workspace: policyengine`.**

**If authentication succeeds**, use `AskUserQuestion` to confirm before proceeding:

```
question: "Modal is authenticated to the policyengine workspace. Proceed with deployment?"
header: "Modal auth"
options:
  - label: "Proceed"
    description: "Continue to environment selection and deploy"
  - label: "Cancel"
    description: "Stop deployment"
```

### 3b. Environment selection (human gate)

Use `AskUserQuestion` to select the Modal environment:

```
question: "Which Modal environment should this deploy to?"
header: "Environment"
options:
  - label: "main (Recommended)"
    description: "Production — policyengine--app-func.modal.run"
  - label: "staging"
    description: "Pre-production testing, no public page — policyengine-staging--app-func.modal.run"
  - label: "testing"
    description: "Development/CI, no public page — policyengine-testing--app-func.modal.run"
```

### 3c. Deploy the workers, then the gateway

The gateway starts the workers by name, so the workers come first. Both go to the same environment:

```bash
cd "{WEB}" && unset MODAL_TOKEN_ID MODAL_TOKEN_SECRET &&
modal deploy backend/app.py --env SELECTED_ENV && modal deploy backend/modal_app.py --env SELECTED_ENV
```

An older dashboard may have other file names: use the ones in its README or Makefile. If a deploy fails, report the error and STOP.

### 3d. Check the gateway

The command prints the gateway's address. For `main` it is `https://policyengine--NAME-fastapi-app.modal.run`; other environments have `policyengine-ENV--NAME-…`. A gateway that works answers an unknown job name with 404 and its own message, without starting a worker:

```bash
curl -s -w '\n%{http_code}\n' -X POST "GATEWAY_URL/submit/no-such-endpoint" -H 'Content-Type: application/json' -d '{}'
# {"detail":"Unknown endpoint: no-such-endpoint"}
# 404
```

Then try one real calculation. Take the endpoint of the plan with the shortest `worker_timeout`, send its smallest valid request to `/submit/ENDPOINT`, and read `/status/JOB_ID` every 5 seconds until its `status` is `ok`. STOP on `error`, or when the endpoint's own timeout has passed.

**If the environment isn't `main`, STOP here** and report the gateway's address. The public page only ever uses the gateway in `main`. To try a page with another gateway, run it locally: `cd "{WEB}" && NEXT_PUBLIC_API_URL=GATEWAY_URL bun run dev`.

## Step 4: Publish the Page

### 4a. Shared repository

```bash
cd "{CHECKOUT}" && node scripts/publish.mjs NAME --dry-run
cd "{CHECKOUT}" && node scripts/publish.mjs NAME
```

Add `--api-url GATEWAY_URL` to both if Step 3 ran.

The first line shows what would happen. If it would make a new Vercel project, ask before you go on:

```
AskUserQuestion:
  Question: "Publish NAME? This makes a new Vercel project, and the page becomes public at its vercel.app address."
  Options:
    - "Publish" (Recommended)
    - "Cancel"
```

The script makes the project if there is none, publishes the merged version, waits until exactly that version is live, and opens every view and file of the page. It is safe to run twice. It can take 10 minutes: run it in the background and wait for it. After that, Vercel publishes every merge that touches the dashboard by itself. If it prints `STOPPED`, report the reason and STOP. Don't work around it, and don't run `vercel --prod` here: that uploads the folder without the shared lockfile.

### 4b. Own repository

First make sure which Vercel project it is, before you change anything there. `PROJECT` is the project that serves the page's `vercel.app` host:

```bash
vercel api "/v9/projects/PROJECT" --scope policy-engine --raw 2>/dev/null | jq '{id, repository: "\(.link.org)/\(.link.repo)"}'
jq -r .projectId "{WEB}/.vercel/project.json"
```

- `repository` must be `PolicyEngine/REPOSITORY`, or `null/null` if the project isn't connected to GitHub. Otherwise STOP.
- The second line must print the same `id`. If the file is missing or names another project, link the folder again: `cd "{WEB}" && vercel link --yes --team policy-engine --project PROJECT`. Then look at both again.

If the Vercel project is connected to GitHub, the merge publishes it. Wait until the merged commit is the live one, 10 minutes at most (run this in the background):

```bash
cd "{CHECKOUT}" && want="$(git rev-parse HEAD)"
for i in $(seq 40); do
  got="$(vercel api "/v9/projects/PROJECT" --scope policy-engine --raw 2>/dev/null | jq -r '"\(.link.org)/\(.link.repo) \(.targets.production.readyState) \(.targets.production.meta.githubCommitSha)"')"
  [ "$got" = "PolicyEngine/REPOSITORY READY $want" ] && echo "live: $want" && break
  sleep 15
done
```

If it never prints "live", STOP and report the last value of `$got`: the build failed, was skipped, or the project belongs to another repository. An older version that still answers is not a success.

If the project isn't connected to GitHub (`$got` starts with `null/null`), deploy from `{WEB}`. If it is connected, never do that:

```bash
cd "{WEB}" && vercel --prod --yes --scope policy-engine
```

**If Step 3 deployed a gateway at a new address**, the page needs it built in. Once the merged version is live, set the address and build the same version again:

```bash
cd "{WEB}" && vercel env add NEXT_PUBLIC_API_URL production --value "GATEWAY_URL" --force --yes --scope policy-engine &&
before="$(vercel api "/v9/projects/PROJECT" --scope policy-engine --raw 2>/dev/null | jq -r .targets.production.id)" &&
vercel redeploy "$before" --target production --scope policy-engine
vercel api "/v9/projects/PROJECT" --scope policy-engine --raw 2>/dev/null | jq '.targets.production | {id, readyState, commit: .meta.githubCommitSha}'
```

The live deployment must have a new `id`, be `READY` and, in a connected project, have the merged commit. Otherwise STOP.

Then check the page at its address on the `vercel.app` host, with the path if it has a `basePath`. `-f` makes `curl` fail on an error:

```bash
curl -fsS -o /dev/null -w '%{http_code}\n' "PAGE_URL" || echo "FAILED"
```

If it fails, STOP.

## Step 5: Connect It to policyengine.org

See which of the page's entries the website has already. In the shared repository, `publish.mjs` printed all that it needs, one for each subpage too. For an older dashboard they are the route and, if its `basePath` needs them, its files.

```bash
gh api repos/PolicyEngine/policyengine-app-v2/contents/website/src/data/appZoneRoutes.ts -H "Accept: application/vnd.github.raw+json" | grep -nE 'source: "(<zone_path>|/_zones/NAME)[/"]'
for b in wire-NAME-zone wire-NAME-pages; do gh pr list --repo PolicyEngine/policyengine-app-v2 --state open --head "$b" --json url,title,headRefName; done
```

The first command lists the `source` of every entry that is there; compare it with every one that the page needs. A page that works at its main address may still lack the entry of a new subpage.

- All are there: add nothing. If `https://www.policyengine.org<zone_path>` or a subpage doesn't open yet, the merged route waits for the website's next deployment: report that.
- Some are missing and there is an open pull request: report its address. If the entries of `publish.mjs` have changed since, update that branch. Don't open a second one.

Otherwise open one pull request in `PolicyEngine/policyengine-app-v2` with the missing entries. Its branch is `wire-NAME-zone`; if an earlier branch of that name still exists there, use `wire-NAME-pages` here and in every command below. Two parts:

1. **The route** — required. It makes the page reachable at `policyengine.org/<zone_path>`, and it lets the page call the dashboard API from its `vercel.app` host.
2. **The research listing** — only if `embedding.register_in_apps_json: true`. It doesn't affect the route.

### 5a. Make the branch

```bash
APP_V2="$(mktemp -d)/policyengine-app-v2"
gh repo clone PolicyEngine/policyengine-app-v2 "$APP_V2" -- --depth 1
cd "$APP_V2" && git switch -c "wire-NAME-zone"
```

### 5b. Add the route to `website/src/data/appZoneRoutes.ts`

`next.config.ts` and the dashboard API's list of allowed pages both read this file. Don't add rewrites to `next.config.ts` itself.

In the shared repository, `scripts/publish.mjs` printed every entry and its place: copy them all. The lines for subpages matter: the website takes the slash off an address and the page's host puts it back, so without its own line a subpage goes round in circles.

For an older dashboard, look at an existing entry like it:

```ts
// in appZoneRoutes. The file adds the deeper paths by itself
{
  source: "<zone_path>",
  destination: "https://VERCEL_HOST<zone_path>/",
},
// in appZoneAssetRoutes, only if the page sets an assetPrefix
{
  source: "/_zones/NAME/:path*",
  destination: "https://VERCEL_HOST/_zones/NAME/:path*",
},
```

If the older page has no `basePath` and serves at `/`, the destination has no path: `destination: "https://VERCEL_HOST/"` with `deepDestination: "https://VERCEL_HOST/:path*"`.

### 5c. Add apps.json entry (only if `embedding.register_in_apps_json: true`)

This is research-listing metadata. The dashboard is reachable at `policyengine.org/<zone_path>` from Step 5b alone; this entry adds it to the research/interactives listing.

Add to `app/src/data/apps/apps.json`:

```json
{
  "slug": "SLUG",
  "title": "TITLE",
  "description": "DESCRIPTION",
  "path": "/COUNTRY/SLUG",
  "tags": ["COUNTRY", "policy", "interactives"],
  "countryId": "COUNTRY",
  "displayWithResearch": true,
  "image": "SLUG-cover.png",
  "date": "CURRENT_DATE 12:00:00",
  "authors": ["AUTHOR_SLUG"]
}
```

The `path` field is the multi-zone route on `policyengine.org` (the host rewrites from 5b make it reachable). Do not use `"type": "iframe"` — that's the legacy embedding model and does not apply to multi-zone deployments.

Use `AskUserQuestion` to gather required metadata:

```
question: "What is the author slug for the apps.json entry? (Check existing entries in apps.json for format, e.g., 'max-ghenis')"
header: "Author"
options: [] (free text — let the user type via "Other")
```

If `displayWithResearch: true`, also ask:

```
question: "Do you have a cover image for the apps.json listing?"
header: "Cover image"
options:
  - label: "I'll provide one"
    description: "You'll give me the image file or path"
  - label: "Skip for now"
    description: "Use a placeholder — you can add a cover image later"
```

### 5d. Commit and open the PR

```bash
git add website/src/data/appZoneRoutes.ts   # and app/src/data/apps/apps.json if 5c ran
git commit -m "Connect NAME to policyengine.org"
git push -u origin "wire-NAME-zone"
gh pr create --repo PolicyEngine/policyengine-app-v2 --title "Connect NAME to policyengine.org" \
  --body "Makes NAME reachable at policyengine.org<zone_path>. Its pages come from VERCEL_HOST."
```

## Step 6: Smoke Test

Now, at the `vercel.app` address:

1. The dashboard loads and shows its results, not only its text. With a Modal backend, change one input and wait for the new result. **If the page uses the dashboard API** (`policyengine-api`), it can't show results at this address yet: the API refuses it until the route of Step 5 is live. Say so in the report, and test it at policyengine.org later.
2. Parameters in the address work and survive a refresh, if the page keeps its state there.

After the Step 5 pull request is merged and live:

3. `policyengine.org/<zone_path>` shows the dashboard, with styles, charts and results, and each subpage opens too. In the browser's network list, every file answers with 200, those under `/_zones/NAME/` too.

## Step 7: Report

> ## Dashboard published
>
> - **Page now:** its vercel.app address, and whether it already shows results there
> - **Page after the policyengine.org pull request is merged:** policyengine.org/<zone_path>
> - **Pull request for policyengine.org:** PR_URL, or "not needed"
> [With a backend:]
> - **Gateway:** GATEWAY_URL, Modal environment SELECTED_ENV
> - **Running while idle:** nothing, or each declared exception with its cost (from the README's "Running costs")
> - **Checked:** what you opened and saw
> - **Not checked:** what is still open

## Error Recovery

| Issue | Fix |
|-------|-----|
| `publish.mjs` says STOPPED | Its message names the reason. Repair that, then run it again: it is safe to repeat |
| Vercel build fails | Open the deployment that the script names. A build that works in the pull request's check but not here usually lacks an environment variable |
| Modal deploy fails | Check Python deps, sign-in, function timeouts |
| Wrong Modal workspace | `modal profile activate policyengine` |
| The page answers but shows an error instead of results | `modal app logs NAME`, or the dashboard API's answer in the browser's network list. 403 means that the route of Step 5 isn't live yet |
| Address parameters get lost | Check the `updateHash` call in embedding.ts |
