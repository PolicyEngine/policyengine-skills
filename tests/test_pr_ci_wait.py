"""Exercise the shared CI wait with a local GitHub CLI stub."""

from pathlib import Path
import re
import shutil
import subprocess
import sys
import time

import pytest


ROOT = Path(__file__).resolve().parents[1]
STANDARDS = ROOT / "skills/policyengine-standards/SKILL.md"
STUB = r"""
import json
import os
from pathlib import Path
import subprocess
import sys
import time

case = os.environ["CASE"]
state = Path(os.environ["STATE"])
args = sys.argv[1:]
with (state / "calls").open("a") as log:
    print(" ".join(args), file=log)
head = "B" if (state / "moved").exists() else "A"
draft = not (state / "ready").exists()
late = (state / "late").exists()
configured = ["build"]
if case == "partial":
    configured.append("lint")
if case == "all" or (case in ("late", "late_pending") and not late):
    configured = []

if args[0] == "api":
    endpoint = args[3].removeprefix("repos/PolicyEngine/example/")
    if endpoint == "pulls/1":
        mergeable = None if case == "merge_computing" and not (state / "watched").exists() else True
        response = dict(state="open", head={"sha": head}, base={"ref": "main"},
                        merge_commit_sha="M" if mergeable else None, mergeable=mergeable, draft=draft)
    elif endpoint == "branches/main":
        tip = "U" if (state / "base-moved").exists() else "T"
        response = dict(name="main", commit={"sha": tip}, protected=case == "classic")
    elif endpoint == "branches/main/protection":
        print("HTTP 403", file=sys.stderr)
        sys.exit(1)
    elif endpoint == "rules/branches/main":
        response = []
        if configured:
            response.append(dict(type="required_status_checks", parameters={
                "required_status_checks": [{"context": name} for name in configured]}))
        if case == "workflow":
            response.append(dict(type="workflows"))
    elif endpoint == "git/commits/M":
        response = {"parents": [{"sha": "T"}, {"sha": "A"}]}
    elif endpoint in ("commits/M/status", "commits/M/check-runs?filter=all&per_page=1"):
        runs = [{"name": "build", "conclusion": "failure"}] if case == "merge" and "check-runs" in endpoint else []
        response = {"total_count": len(runs), "check_runs": runs}
        if case == "base_before":
            (state / "base-moved").touch()
    else:
        sys.exit(f"Unexpected endpoint {endpoint}")
    if "--jq" in args:
        sys.exit(subprocess.run(["jq", "-r", args[-1]], input=json.dumps(response), text=True).returncode)
    print(json.dumps(response))
elif args[:2] == ["pr", "checks"]:
    required = "--required" in args
    watch = "--watch" in args
    if required and (not configured or case == "optional"):
        print("no required checks reported on the 'branch' branch", file=sys.stderr)
        sys.exit(1)
    if case in ("late", "late_pending") and watch and not required:
        (state / "late").touch()
        if case == "late_pending":
            time.sleep(60)
        print("Optional check failed")
        sys.exit(1)
    if case == "warning" and watch:
        print("authentication warning", file=sys.stderr)
        sys.exit(1)
    if case == "cancelled" and watch:
        time.sleep(60)
    if watch:
        (state / "watched").touch()
    if not watch:
        name = "optional" if case in ("optional", "all") else "build"
        bucket = {"warning": "fail", "cancelled": "cancel"}.get(case, "pass")
        checks = [dict(name=name, bucket=bucket, state=bucket, link="https://github.com/check")]
        if not required and late:
            checks.append(dict(name="optional", bucket="fail", state="FAILURE"))
        if case == "cancelled":
            checks.append(dict(name="pending", bucket="pending", state="IN_PROGRESS"))
        print(json.dumps(checks))
elif args[:2] == ["pr", "ready"]:
    if "--undo" in args:
        (state / "ready").unlink()
    else:
        if case == "slow":
            time.sleep(60)
        if case == "race":
            (state / "moved").touch()
        (state / "ready").touch()
        if case == "lost":
            sys.exit(2)
else:
    sys.exit(f"Unexpected command {args}")
"""


@pytest.mark.parametrize(
    "case,status,ready_calls,draft,message",
    [
        ("optional", 1, 0, True, "Missing required results: build"),
        ("partial", 1, 0, True, "Missing required results: lint"),
        ("late", 0, 1, False, "Switching to the required-check watch"),
        ("late_pending", 0, 1, False, "Switching to the required-check watch"),
        ("merge", 1, 0, True, "Test merge commit M has results"),
        ("merge_computing", 0, 1, False, "Confirmed PR ready"),
        ("base_before", 1, 0, True, "PR candidate changed"),
        ("race", 1, 2, True, "Confirmed PR is draft"),
        ("slow", 124, 1, True, "Observed PR still in draft"),
        ("warning", 1, 0, True, "Hand the snapshot to fix-pr"),
        ("cancelled", 124, 0, True, "Hand the snapshot to fix-pr"),
        ("classic", 1, 0, True, "Cannot verify required check configuration"),
        ("workflow", 1, 0, True, "Cannot verify branch requirements: workflows"),
        ("all", 0, 1, False, "Confirmed PR ready"),
        ("lost", 0, 1, False, "Ready request exited 2"),
        ("green", 0, 1, False, "Confirmed PR ready"),
    ],
)
def test_shared_wait(tmp_path, case, status, ready_calls, draft, message):
    for name in ("bash", "jq", "mktemp", "rm", "sleep"):
        (tmp_path / name).symlink_to(shutil.which(name))
    (tmp_path / "timeout").symlink_to(shutil.which("gtimeout") or shutil.which("timeout"))
    gh = tmp_path / "gh"
    gh.write_text(f"#!{sys.executable}\n" + STUB)
    gh.chmod(0o755)
    snippet = re.search(r"```bash\n(# 2\. Wait.*?\n)```", STANDARDS.read_text(), re.S)[1]
    started = time.monotonic()
    result = subprocess.run(
        ["bash", "-s"],
        input=snippet,
        text=True,
        capture_output=True,
        env={
            "PATH": str(tmp_path),
            "CASE": case,
            "STATE": str(tmp_path),
            "PR_URL": "https://github.com/PolicyEngine/example/pull/1",
            "CI_WAIT_BUDGET": {"cancelled": "2s", "late_pending": "16s"}.get(case, "5s"),
        },
        timeout=18,
    )
    calls = (tmp_path / "calls").read_text().splitlines()
    output = result.stdout + result.stderr
    print(f"{case}: wall={time.monotonic() - started:.2f}s exit={result.returncode} gh calls={len(calls)}")
    assert result.returncode == status, output
    assert message in output
    assert sum(call.startswith("pr ready ") for call in calls) == ready_calls
    assert (not (tmp_path / "ready").exists()) == draft
    if case in ("optional", "partial"):
        assert not any("--watch" in call and "--required" not in call for call in calls)
    if case in ("late", "late_pending"):
        assert sum("--watch" in call for call in calls) == 2
        assert any("--required --watch" in call for call in calls)
    if case == "race":
        assert any(call.endswith("--undo") for call in calls)
        assert '["A","main","T"]' in output and '"head":"B"' in output
        assert calls[-1].endswith("--jq .draft")
    if case == "slow":
        assert "Ready request exited 124" in output
        assert calls[-2].endswith("pulls/1")
    if case in ("warning", "cancelled"):
        assert "Final CI snapshot for A" in output
    if case == "warning":
        assert "authentication warning" in result.stderr


def test_resumed_plan_exposes_previous_staged_change(tmp_path):
    def git(*args):
        return subprocess.check_output(
            ["git", "-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid", *args],
            cwd=tmp_path,
            text=True,
            env={"GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": "/dev/null"},
        )

    git("init", "-q")
    git("commit", "--allow-empty", "-qm", "Base")
    for name in ("previous.txt", "current.txt"):
        (tmp_path / name).write_text("pending change\n")
        git("add", name)

    workflow = (ROOT / "skills/fix-pr/references/workflow.md").read_text()
    assert "resolve their disposition with\nthe user before repair continues" in workflow
    audit = re.search(r"before committing, inspect the entire `(git diff --cached)`", workflow)
    assert audit
    staged = git(*audit[1].split()[1:])
    assert "+++ b/current.txt" in staged
    assert "+++ b/previous.txt" in staged
    assert git("diff", "--cached", "--name-only", "--", "current.txt") == "current.txt\n"
    print("resumed plan: whole index exposes 1 approved and 1 excluded staged file")
