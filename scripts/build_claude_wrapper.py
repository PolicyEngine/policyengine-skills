#!/usr/bin/env python3
"""Build the generated PolicyEngine Claude wrapper from the source repo.

``targets/claude/marketplace.template.json`` holds the base version. A plain
build writes it into the marketplace's own ``version`` and into every plugin
entry. A release build names a checkout of the published wrapper with
``--published-root`` and writes the release version instead: the published
version when the shipped files match the published ones, and otherwise the
published version with its patch number raised by one. A base version above
the published one is released as it stands.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import stat
from pathlib import Path

VERSION_PATTERN = re.compile(r"(\d+)\.(\d+)\.(\d+)")

# Left out when a build is compared with the published wrapper: git's own
# directory, and the file naming the source commit, which every sync rewrites.
NOT_SHIPPED_CONTENT = {".git", "GENERATED_FROM"}


def load_json(path: Path) -> dict:
    return json.loads(path.read_text())


def parse_version(version: str) -> tuple[int, int, int]:
    match = VERSION_PATTERN.fullmatch(version)
    if match is None:
        raise ValueError(f"version {version!r} is not MAJOR.MINOR.PATCH")
    major, minor, patch = (int(part) for part in match.groups())
    return major, minor, patch


def release_version(base: str, published: str | None, content_changed: bool) -> str:
    """Return the version a release build writes.

    Claude Code replaces an installed plugin's files only when the plugin's
    version string differs from the installed one, so a release that changes
    shipped files needs a version no earlier release used.
    """
    base_parts = parse_version(base)
    if published is None or base_parts > parse_version(published):
        return base
    if not content_changed:
        return published
    major, minor, patch = parse_version(published)
    return f"{major}.{minor}.{patch + 1}"


def published_version(published_root: Path) -> str | None:
    """Return the highest version in the published marketplace, or None if it has none."""
    marketplace_path = published_root / ".claude-plugin" / "marketplace.json"
    if not marketplace_path.exists():
        return None
    marketplace = load_json(marketplace_path)
    entries = [marketplace, *marketplace.get("plugins", [])]
    versions = [entry["version"] for entry in entries if "version" in entry]
    return max(versions, key=parse_version, default=None)


def shipped_files(root: Path) -> dict[str, tuple[str, bool]]:
    """Map each shipped file under ``root`` to its content hash and executable bit."""
    files: dict[str, tuple[str, bool]] = {}
    for directory, subdirectories, names in os.walk(root):
        if Path(directory) == root:
            subdirectories[:] = [
                name for name in subdirectories if name not in NOT_SHIPPED_CONTENT
            ]
            names = [name for name in names if name not in NOT_SHIPPED_CONTENT]
        for name in names:
            path = Path(directory) / name
            digest = hashlib.sha256(path.read_bytes()).hexdigest()
            executable = bool(path.stat().st_mode & stat.S_IXUSR)
            files[path.relative_to(root).as_posix()] = (digest, executable)
    return files


def stamp_version(manifest: dict, version: str) -> dict:
    """Return the marketplace with ``version`` in its own field and every plugin entry."""
    stamped = dict(manifest)
    stamped["version"] = version
    stamped["plugins"] = [{**plugin, "version": version} for plugin in manifest["plugins"]]
    return stamped


def load_bundles(source_root: Path) -> list[dict]:
    bundle_dir = source_root / "bundles"
    bundles: list[dict] = []
    for bundle_path in sorted(bundle_dir.glob("*.json")):
        bundle = load_json(bundle_path)
        validate_bundle(source_root, bundle_path, bundle)
        bundles.append(normalize_plugin(bundle))
    return bundles


def normalize_plugin(bundle: dict) -> dict:
    # Claude Code 2.1.89+ requires `source` on every plugin and rejects `hooks: null`;
    # newer versions also reject the file-path string form for `hooks` in marketplace
    # entries. Every plugin's source is the wrapper root, which ships hooks/hooks.json
    # at the location Claude Code auto-loads, so marketplace entries carry no `hooks`
    # key at all. The bundle-level `hooks` field remains as validated intent only.
    plugin = dict(bundle)
    plugin.setdefault("source", "./")
    plugin.pop("hooks", None)
    return plugin


def validate_bundle(source_root: Path, bundle_path: Path, bundle: dict) -> None:
    skill_names = {Path(path).name for path in bundle.get("skills", [])}
    command_names = {Path(path).stem for path in bundle.get("commands", [])}
    collisions = skill_names & command_names
    if collisions:
        raise ValueError(
            f"{bundle_path}: duplicate skill/command entrypoints: {sorted(collisions)}"
        )
    for key in ("skills", "commands", "agents"):
        for rel_path in bundle.get(key, []):
            source_path = resolve_source_path(source_root, rel_path)
            if not source_path.exists():
                raise FileNotFoundError(f"{bundle_path}: missing path {rel_path}")

    hooks = bundle.get("hooks")
    if hooks and not resolve_source_path(source_root, hooks).exists():
        raise FileNotFoundError(f"{bundle_path}: missing hooks path {hooks}")


def resolve_source_path(source_root: Path, rel_path: str) -> Path:
    normalized = rel_path[2:] if rel_path.startswith("./") else rel_path

    if normalized.startswith("commands/"):
        return source_root / "targets" / "claude" / normalized
    if normalized.startswith("agents/"):
        return source_root / "targets" / "claude" / normalized
    if normalized.startswith("hooks/"):
        return source_root / "targets" / "claude" / normalized
    if normalized.startswith("lessons/"):
        return source_root / "targets" / "claude" / normalized
    return source_root / normalized


def copy_tree_if_exists(source: Path, destination: Path) -> None:
    if source.exists():
        shutil.copytree(source, destination, dirs_exist_ok=True)


def build_wrapper(
    source_root: Path,
    output_root: Path,
    source_sha: str | None = None,
    published_root: Path | None = None,
) -> str:
    """Build the wrapper into ``output_root`` and return the version it carries."""
    if published_root is not None:
        if not published_root.is_dir():
            raise FileNotFoundError(f"published wrapper {published_root} is not a directory")
        if published_root == output_root:
            raise ValueError("--published-root and --output-root name the same directory")
    if output_root.exists():
        shutil.rmtree(output_root)
    output_root.mkdir(parents=True)

    template = load_json(source_root / "targets" / "claude" / "marketplace.template.json")
    bundles = load_bundles(source_root)
    manifest = dict(template)
    manifest["plugins"] = bundles

    copy_tree_if_exists(source_root / "skills", output_root / "skills")
    copy_tree_if_exists(source_root / "targets" / "claude" / "commands", output_root / "commands")
    copy_tree_if_exists(source_root / "targets" / "claude" / "agents", output_root / "agents")
    copy_tree_if_exists(source_root / "targets" / "claude" / "hooks", output_root / "hooks")
    copy_tree_if_exists(source_root / "targets" / "claude" / "lessons", output_root / "lessons")

    readme_src = source_root / "targets" / "claude" / "README.md"
    if readme_src.exists():
        shutil.copy2(readme_src, output_root / "README.md")

    license_src = source_root / "LICENSE"
    if license_src.exists():
        shutil.copy2(license_src, output_root / "LICENSE")

    claude_plugin_dir = output_root / ".claude-plugin"
    claude_plugin_dir.mkdir(parents=True, exist_ok=True)

    def write_marketplace(version: str) -> None:
        stamped = stamp_version(manifest, version)
        (claude_plugin_dir / "marketplace.json").write_text(json.dumps(stamped, indent=2) + "\n")

    version = template["version"]
    if published_root is not None:
        published = published_version(published_root)
        content_changed = True
        if published is not None:
            # With the published version written, the two trees differ only
            # where shipped content does.
            write_marketplace(published)
            content_changed = shipped_files(output_root) != shipped_files(published_root)
        version = release_version(version, published, content_changed)
    write_marketplace(version)

    generated_from = source_sha or os.environ.get("GITHUB_SHA") or "local"
    (output_root / "GENERATED_FROM").write_text(f"{generated_from}\n")
    return version


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--source-root", default=".", help="Path to policyengine-skills repo")
    parser.add_argument("--output-root", required=True, help="Directory for generated wrapper output")
    parser.add_argument("--source-sha", default=None, help="Source commit SHA for GENERATED_FROM")
    parser.add_argument(
        "--published-root",
        default=None,
        help=(
            "Checkout of the published wrapper (PolicyEngine/policyengine-claude). "
            "Makes this a release build, which writes the release version."
        ),
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    output_root = Path(args.output_root).resolve()
    version = build_wrapper(
        Path(args.source_root).resolve(),
        output_root,
        args.source_sha,
        Path(args.published_root).resolve() if args.published_root else None,
    )
    print(f"Built {output_root} at version {version}")


if __name__ == "__main__":
    main()
