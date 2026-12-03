from __future__ import annotations

import json
import shutil
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from scripts.build_claude_wrapper import release_version  # noqa: E402


def test_build_claude_wrapper(tmp_path: Path) -> None:
    repo_root = Path(__file__).resolve().parent.parent
    output_dir = tmp_path / "policyengine-claude"

    subprocess.run(
        [
            sys.executable,
            str(repo_root / "scripts" / "build_claude_wrapper.py"),
            "--source-root",
            str(repo_root),
            "--output-root",
            str(output_dir),
            "--source-sha",
            "test-sha",
        ],
        check=True,
    )

    manifest_path = output_dir / ".claude-plugin" / "marketplace.json"
    assert manifest_path.exists()

    manifest = json.loads(manifest_path.read_text())
    assert manifest["name"] == "policyengine-claude"

    bundle_dir = repo_root / "bundles"
    expected_plugins = len(list(bundle_dir.glob("*.json")))
    assert len(manifest["plugins"]) == expected_plugins == 8

    for plugin in manifest["plugins"]:
        skills = {Path(path).name for path in plugin.get("skills", [])}
        commands = {Path(path).stem for path in plugin.get("commands", [])}
        assert not skills & commands, "A compatibility command must not shadow a skill"
        assert plugin.get("source") == "./", f"{plugin['name']} missing source=./"
        assert "hooks" not in plugin, (
            f"{plugin['name']} has a hooks entry; Claude Code rejects both hooks: null "
            "and file-path strings in marketplace entries - hooks/hooks.json at the "
            "plugin root is auto-loaded instead"
        )
        if "review-program" in skills:
            assert "./agents/country-models/review-worker.md" in plugin["agents"]
        if "encode-policy-v2" in skills:
            assert "./agents/country-models/model-worker.md" in plugin["agents"]

    assert (output_dir / "skills" / "policyengine" / "SKILL.md").exists()
    assert (output_dir / "skills" / "policyengine-us" / "SKILL.md").exists()
    assert (output_dir / "commands" / "create-pr.md").exists()
    for name in ("encode-policy-v2", "review-program", "fix-pr"):
        assert (output_dir / "skills" / name / "SKILL.md").is_file()
        assert not (output_dir / "commands" / f"{name}.md").exists()
    assert (output_dir / "agents" / "country-models" / "rules-engineer.md").exists()
    for profile in ("review-worker", "model-worker"):
        worker = output_dir / "agents" / "country-models" / f"{profile}.md"
        worker_config = yaml.safe_load(worker.read_text().split("---", 2)[1])
        allowed_tools = {name.strip() for name in worker_config["tools"].split(",")}
        denied_tools = {
            name.strip() for name in worker_config["disallowedTools"].split(",")
        }
        assert "Skill" in allowed_tools, profile
        assert not {"Agent", "Task"} & allowed_tools, profile
        assert {"Agent", "Task"} <= denied_tools, profile
    assert (output_dir / "hooks" / "hooks.json").exists()
    assert (output_dir / "GENERATED_FROM").read_text().strip() == "test-sha"


def test_bundle_versions_align_with_marketplace_template() -> None:
    repo_root = Path(__file__).resolve().parent.parent
    template = json.loads(
        (repo_root / "targets" / "claude" / "marketplace.template.json").read_text()
    )
    expected = template["version"]

    for bundle_path in sorted((repo_root / "bundles").glob("*.json")):
        bundle = json.loads(bundle_path.read_text())
        assert bundle.get("version") == expected, (
            f"{bundle_path.name} version {bundle.get('version')} != template {expected}"
        )


@pytest.mark.parametrize(
    "base, published, content_changed, expected",
    [
        pytest.param("4.3.1", None, True, "4.3.1", id="nothing published yet"),
        pytest.param("4.3.1", "4.3.1", False, "4.3.1", id="same files keep the version"),
        pytest.param("4.3.1", "4.3.1", True, "4.3.2", id="base equal to published"),
        pytest.param("4.3.2", "4.3.9", True, "4.3.10", id="hand-raised patch below published"),
        pytest.param("4.3.10", "4.3.9", True, "4.3.10", id="parts compare as numbers"),
        pytest.param("4.4.0", "4.3.9", False, "4.4.0", id="higher base starts a series"),
    ],
)
def test_release_version(
    base: str, published: str | None, content_changed: bool, expected: str
) -> None:
    assert release_version(base, published, content_changed) == expected


@pytest.mark.parametrize("version", ["4.3", "4.3.1-rc1", "v4.3.1"])
def test_release_version_rejects_a_version_that_is_not_three_numbers(version: str) -> None:
    with pytest.raises(ValueError):
        release_version(version, None, True)


def write_source(root: Path, version: str, skill_text: str) -> None:
    """Write the smallest source repo the wrapper build accepts."""
    skill_dir = root / "skills" / "example"
    skill_dir.mkdir(parents=True, exist_ok=True)
    (skill_dir / "SKILL.md").write_text(skill_text)
    (root / "bundles").mkdir(exist_ok=True)
    bundle = {"name": "example", "version": version, "skills": ["./skills/example"]}
    (root / "bundles" / "example.json").write_text(json.dumps(bundle))
    template_dir = root / "targets" / "claude"
    template_dir.mkdir(parents=True, exist_ok=True)
    template = {"name": "example-marketplace", "version": version}
    (template_dir / "marketplace.template.json").write_text(json.dumps(template))


def build(source: Path, output: Path, sha: str, published: Path | None = None) -> set[str]:
    """Run the wrapper build and return every version in the marketplace it wrote."""
    command = [
        sys.executable,
        str(ROOT / "scripts" / "build_claude_wrapper.py"),
        "--source-root",
        str(source),
        "--output-root",
        str(output),
        "--source-sha",
        sha,
    ]
    if published is not None:
        command = command + ["--published-root", str(published)]
    subprocess.run(command, check=True)
    marketplace = json.loads((output / ".claude-plugin" / "marketplace.json").read_text())
    return {marketplace["version"]} | {plugin["version"] for plugin in marketplace["plugins"]}


def test_release_build_raises_the_patch_only_when_shipped_files_change(
    tmp_path: Path,
) -> None:
    source = tmp_path / "source"
    write_source(source, "1.2.0", "First text.\n")

    first = tmp_path / "first"
    assert build(source, first, "sha-1") == {"1.2.0"}
    # The sync checks the wrapper repo out with its .git directory.
    (first / ".git").mkdir()
    (first / ".git" / "HEAD").write_text("ref: refs/heads/main\n")

    # Same files from a later commit: only GENERATED_FROM differs.
    second = tmp_path / "second"
    assert build(source, second, "sha-2", published=first) == {"1.2.0"}

    write_source(source, "1.2.0", "Second text.\n")
    third = tmp_path / "third"
    assert build(source, third, "sha-3", published=second) == {"1.2.1"}

    # The base version is now below the published one, and it stays there.
    fourth = tmp_path / "fourth"
    assert build(source, fourth, "sha-4", published=third) == {"1.2.1"}

    write_source(source, "1.2.0", "Third text.\n")
    fifth = tmp_path / "fifth"
    assert build(source, fifth, "sha-5", published=fourth) == {"1.2.2"}


def remove_skill(published: Path) -> None:
    shutil.rmtree(published / "skills")


def add_file(published: Path) -> None:
    (published / "skills" / "example" / "notes.md").write_text("Notes.\n")


def make_executable(published: Path) -> None:
    (published / "skills" / "example" / "SKILL.md").chmod(0o755)


@pytest.mark.parametrize("change_published", [remove_skill, add_file, make_executable])
def test_release_build_counts_file_set_and_mode_changes(
    tmp_path: Path, change_published: Callable[[Path], None]
) -> None:
    source = tmp_path / "source"
    write_source(source, "1.2.0", "First text.\n")
    published = tmp_path / "published"
    build(source, published, "sha-1")

    change_published(published)

    assert build(source, tmp_path / "output", "sha-2", published=published) == {"1.2.1"}


def test_release_build_stops_when_the_published_wrapper_is_missing(tmp_path: Path) -> None:
    source = tmp_path / "source"
    write_source(source, "1.2.0", "First text.\n")

    with pytest.raises(subprocess.CalledProcessError):
        build(source, tmp_path / "output", "sha-1", published=tmp_path / "missing")


def test_sync_copies_files_by_content() -> None:
    """The sync must copy a changed file even when its size and time match.

    The wrapper checkout and the build write their files in the same second.
    Without ``--checksum``, rsync skips a changed file whose size and
    modification time both match. The marketplace is one when the version goes
    from 4.3.1 to 4.3.2, so the new version never reached the wrapper repo.
    """
    workflow = yaml.safe_load((ROOT / ".github" / "workflows" / "sync-claude.yml").read_text())
    steps = workflow["jobs"]["sync-claude"]["steps"]
    sync = next(step for step in steps if step.get("name") == "Sync files")

    assert "--checksum" in sync["run"].split()
