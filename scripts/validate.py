#!/usr/bin/env python3
"""Validate cross-client AI Producer plugin invariants.

Structural invariants (manifests, marketplaces, MCP config, icon, host hooks)
and the two skill invariants (a SKILL.md names its directory and
carries a description; its body stays under the host's line guidance) live
here. There is no content contract on skill wording: what a skill promises is
reviewed in the PR, not pinned by substring. The one content check refuses
generic forms of private material, such as keys, home folders, and personal
addresses. Every check takes an explicit repo root so the test suite can run it
against broken fixture trees.
"""

from __future__ import annotations

import hashlib
import json
import re
import shlex
import struct
import sys
from pathlib import Path

from check_release_pr import (
    ANTIGRAVITY_MANIFEST_FILE, ANTIGRAVITY_MCP_FILE, VERSION_FIELDS,
    reject_constant, release_log_path, unique_object,
    reissues_on_disk, validate_release_log, version_from_documents,
)

ROOT = Path(__file__).resolve().parents[1]
PLUGIN_DIRNAME = "aip"
MCP_SERVER_NAME = "ai-producer"
EXPECTED_REPOSITORY = "https://github.com/opus-pro/ai-producer-plugin"
EXPECTED_ENDPOINT = "https://producer.opus.pro/api/mcp"
EXPECTED_SKILLS = {"aip", "aip-composition", "aip-dynamic-caption", "aip-framing", "aip-reference-style", "aip-setup"}


# The service needs the plugin version on each tool call.
PLUGIN_VERSION_HEADER = "X-AIP-Plugin-Version"
# Both host-specific header keys carry the same version.
MCP_HEADER_KEYS = ("headers", "http_headers")
SEMVER = re.compile(
    r"(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)"
    r"(?:-[0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*)?"
    r"(?:\+[0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*)?"
)
# Claude Code's published guidance for a skill body. The description is always
# in context and the body loads on invocation, so a body past this point is a
# skill that has started carrying procedure the tool replies should carry.
MAX_SKILL_LINES = 500
# Preserve the complete upstream license, including its copyright appendix.
HYPERFRAMES_LICENSE_SHA256 = "4259155fb06f127687ee7b0a8a3682d45132db0f2da26cbc0b7a2d1e796436b8"
CLAUDE_HOOKS_PATH = "./.claude-plugin/hooks.json"
CLAUDE_HOOKS_REL = ".claude-plugin/hooks.json"
CLAUDE_PLUGIN_ROOT_PREFIX = "${CLAUDE_PLUGIN_ROOT}/"
# Local state .gitignore keeps out of the repository, so the content scan skips it too.
UNPUBLISHED_DIRS = frozenset({".git", "__pycache__", ".venv", "node_modules", ".codex", ".claude", "out"})
# Generic forms only: this file is public, so it must never name a private host, repository, project, or codename.
PRIVATE_CONTENT = {
    "private key": re.compile(r"-----BEGIN (?:[A-Z0-9]+ )*PRIVATE KEY(?: BLOCK)?-----"),
    "access token": re.compile(
        r"(?<![A-Za-z0-9_-])(?:"
        r"(?:AKIA|ASIA)[0-9A-Z]{16}"
        r"|gh[pousr]_[A-Za-z0-9]{36,}|github_pat_[A-Za-z0-9_]{50,}|glpat-[A-Za-z0-9_-]{20,}"
        r"|npm_[A-Za-z0-9]{36}"
        r"|sk-(?=[A-Za-z_-]*[0-9])[A-Za-z0-9_-]{20,}|[rs]k_live_[A-Za-z0-9]{16,}"
        r"|xox[a-z]-[A-Za-z0-9-]{10,}"
        r"|AIza[A-Za-z0-9_-]{35}"
        r"|eyJ[A-Za-z0-9_-]{10,}\.eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}"
        r")"
    ),
    "personal path": re.compile(
        r"(?:(?<![\w.])/(?:Users|home)/|\b[A-Za-z]:(?:\\{1,2}|/)Users(?:\\{1,2}|/))"
        r"(?!(?:you|your-?name|user|username|me|name|example)\b)[A-Za-z0-9]"
    ),
    # Role mailboxes and reserved example domains are public; `icon@2x.png` is a file name.
    "personal email": re.compile(
        r"(?<![\w.+-])(?!(?:contact|hello|help|info|legal|no-?reply|press|privacy|sales|security|support)@)"
        r"[\w.+-]+@(?!\d+x\.)(?!(?:[\w-]+\.)*(?:example\.(?:com|net|org)|(?:example|invalid|test))\b(?!\.\w))"
        r"(?:[\w-]+\.)+[A-Za-z]{2,}\b"
    ),
    # Names of public standards share the shape of a ticket key.
    "ticket reference": re.compile(
        r"(?<![\w-])(?!(?:AES|BCP|BT|CVE|CWE|HMAC|IEC|IEEE|ISO|ITU|RFC|RSA|SHA|SMPTE|UTF|WCAG)-)"
        r"[A-Z][A-Z0-9]{1,9}-\d{2,6}(?![\w-])"
        r"|\blinear\.app/[\w-]+/(?:issue|project|document)/|\.atlassian\.net/|\.slack\.com/archives/"
    ),
    "private infrastructure address": re.compile(
        r"(?<![\w.])(?:10\.\d{1,3}|172\.(?:1[6-9]|2\d|3[01])|192\.168)\.\d{1,3}\.\d{1,3}(?![\w.])"
        r"|\.svc\.cluster\.local\b|://[\w.-]{1,253}\.internal\b"
        r"|\b(?:gs|s3)://(?!(?:your|my|example)\b)[a-z0-9]"
    ),
}


def plugin_dir(root: Path) -> Path:
    return root / "plugins" / PLUGIN_DIRNAME


def load_json(path: Path) -> dict[str, object]:
    with path.open(encoding="utf-8") as handle:
        return json.load(handle)


def png_dimensions(path: Path) -> tuple[int, int]:
    with path.open("rb") as handle:
        header = handle.read(24)
    assert header[:8] == b"\x89PNG\r\n\x1a\n", f"asset must be PNG: {path}"
    return struct.unpack(">II", header[16:24])


def skill_dirs(root: Path) -> list[Path]:
    dirs = sorted(p.parent for p in (plugin_dir(root) / "skills").glob("*/SKILL.md"))
    assert dirs, "plugin must ship at least one skill"
    return dirs


def validate_manifests(root: Path) -> str:
    plugin = plugin_dir(root)
    codex_manifest = load_json(plugin / ".codex-plugin" / "plugin.json")
    claude_manifest = load_json(plugin / ".claude-plugin" / "plugin.json")
    cursor_manifest = load_json(plugin / ".cursor-plugin" / "plugin.json")

    assert codex_manifest["name"] == claude_manifest["name"] == cursor_manifest["name"] == PLUGIN_DIRNAME
    version = codex_manifest["version"]
    assert version == claude_manifest["version"] == cursor_manifest["version"], "manifest versions must match"
    assert isinstance(version, str) and SEMVER.fullmatch(version)
    assert codex_manifest["repository"] == claude_manifest["repository"] == cursor_manifest["repository"] == EXPECTED_REPOSITORY
    assert (plugin / str(codex_manifest["skills"])).is_dir()
    assert (plugin / str(codex_manifest["mcpServers"])).is_file()
    for field, expected in (("skills", "./skills/"), ("mcpServers", "./.mcp.json"), ("logo", "./assets/icon.png")):
        assert cursor_manifest[field] == expected, f"Cursor {field} must use the packaged path {expected}"
        target = plugin / expected
        assert target.resolve().is_relative_to(plugin.resolve()), f"Cursor {field} must stay within the package"
        assert target.is_dir() if field == "skills" else target.is_file(), f"missing Cursor {field}: {expected}"

    interface = codex_manifest["interface"]
    assert isinstance(interface, dict)
    for field in ("composerIcon", "logo"):
        assert interface[field] == "./assets/icon.png", "default plugin icons must be visible without theme switching"
    assert interface["composerIconDark"] == interface["logoDark"] == "./assets/icon-dark.png"
    for field in ("composerIcon", "logo", "composerIconDark", "logoDark"):
        asset = interface[field]
        assert isinstance(asset, str) and (plugin / asset).is_file()
        icon_width, icon_height = png_dimensions(plugin / asset)
        assert icon_width == icon_height >= 512, "plugin icon must be square and at least 512px"
    validate_onboarding_skill(plugin, codex_manifest)
    return version


def validate_onboarding_skill(plugin: Path, codex_manifest: dict[str, object]) -> None:
    """ChatGPT's Set up runs this skill, so it must resolve to one the package ships."""
    extensions = codex_manifest.get("extensions", {})
    assert isinstance(extensions, dict)
    openai = extensions.get("com.openai", {})
    assert isinstance(openai, dict)
    onboarding = openai.get("onboardingSkill")
    if onboarding is None:
        return
    assert isinstance(onboarding, str) and re.fullmatch(r"\./skills/[a-z0-9-]+/SKILL\.md", onboarding), (
        f"onboarding skill must be a packaged ./skills/<name>/SKILL.md path: {onboarding}"
    )
    assert (plugin / onboarding).is_file(), f"onboarding skill is not in the package: {onboarding}"


def validate_marketplaces(root: Path, version: str) -> None:
    codex_marketplace = load_json(root / ".agents" / "plugins" / "marketplace.json")
    claude_marketplace = load_json(root / ".claude-plugin" / "marketplace.json")
    cursor_marketplace = load_json(root / ".cursor-plugin" / "marketplace.json")

    assert codex_marketplace["name"] == claude_marketplace["name"] == cursor_marketplace["name"] == "ai-producer-plugins"
    codex_entry = codex_marketplace["plugins"][0]  # type: ignore[index]
    claude_entry = claude_marketplace["plugins"][0]  # type: ignore[index]
    cursor_entries = cursor_marketplace["plugins"]
    assert isinstance(cursor_entries, list) and len(cursor_entries) == 1, "Cursor marketplace must list exactly one plugin"
    cursor_entry = cursor_entries[0]
    assert codex_entry["name"] == claude_entry["name"] == cursor_entry["name"] == PLUGIN_DIRNAME  # type: ignore[index]
    assert codex_entry["source"]["path"] == f"./plugins/{PLUGIN_DIRNAME}"  # type: ignore[index]
    assert claude_entry["source"] == cursor_entry["source"] == f"./plugins/{PLUGIN_DIRNAME}"  # type: ignore[index]
    assert claude_entry["version"] == cursor_entry["version"] == version  # type: ignore[index]
    assert "hooks" not in cursor_entry, "Cursor marketplace must not declare lifecycle hooks"


def validate_mcp(root: Path, version: str) -> None:
    mcp = load_json(plugin_dir(root) / ".mcp.json")
    servers = mcp["mcpServers"]
    assert isinstance(servers, dict) and set(servers) == {MCP_SERVER_NAME}, "unexpected MCP server identity"
    server = servers[MCP_SERVER_NAME]
    assert server["type"] == "http"  # type: ignore[index]
    assert server["url"] == server["oauth_resource"] == EXPECTED_ENDPOINT  # type: ignore[index]

    # A version bump that forgets this header leaves the service reading a stale
    # version for every install of the new bundle, and nothing else fails, so
    # pin it to the manifests here.
    for key in MCP_HEADER_KEYS:
        headers = server.get(key)  # type: ignore[union-attr]
        assert isinstance(headers, dict) and headers, (
            f".mcp.json must set {key!r}; without it the "
            f"{'Claude Code/Cursor' if key == 'headers' else 'Codex'} bundle sends no "
            f"{PLUGIN_VERSION_HEADER} and the service cannot tell which plugin called"
        )
        declared = headers.get(PLUGIN_VERSION_HEADER)
        assert declared == version, (
            f".mcp.json {key}.{PLUGIN_VERSION_HEADER} is {declared!r} but the plugin "
            f"manifests ship {version!r}; bump the header with the version"
        )


def validate_antigravity(root: Path) -> None:
    manifest = load_json(root / ANTIGRAVITY_MANIFEST_FILE)
    assert manifest["name"] == PLUGIN_DIRNAME, "unexpected Antigravity plugin identity"
    assert manifest["repository"] == EXPECTED_REPOSITORY, "unexpected Antigravity repository"
    assert "hooks" not in manifest, "Antigravity manifest must not declare lifecycle hooks"

    antigravity = root / "antigravity" / PLUGIN_DIRNAME
    antigravity_hooks = sorted(str(path.relative_to(antigravity)) for path in antigravity.rglob("hooks*.json"))
    assert not antigravity_hooks, f"Antigravity package must not bundle lifecycle hooks: {antigravity_hooks}"

    shared = load_json(plugin_dir(root) / ".mcp.json")["mcpServers"][MCP_SERVER_NAME]
    config = load_json(root / ANTIGRAVITY_MCP_FILE)
    expected_server = {"url": shared["url"], "headers": shared["headers"]}
    assert config == {"mcpServers": {MCP_SERVER_NAME: expected_server}}, (
        "Antigravity MCP config must carry the shared production URL and headers"
    )


def validate_releases(root: Path, version: str) -> None:
    documents = {}
    for relative in VERSION_FIELDS:
        path = root / relative
        assert path.is_file() and not path.is_symlink(), f"release metadata must be a regular file: {relative}"
        documents[relative] = json.loads(
            path.read_text(encoding="utf-8"), object_pairs_hook=unique_object,
            parse_constant=reject_constant,
        )
    assert version_from_documents(documents) == version
    log = root / release_log_path(version)
    assert log.is_file() and not log.is_symlink(), "the current version must have a release log"
    validate_release_log(log.read_text(encoding="utf-8"), version)
    reissues_on_disk(root)


def validate_skill_structure(root: Path) -> None:
    directories = skill_dirs(root)
    assert {path.name for path in directories} == EXPECTED_SKILLS, "unexpected bundled skill set"
    for skill_dir in directories:
        skill = skill_dir / "SKILL.md"
        contents = skill.read_text(encoding="utf-8")
        match = re.search(r"^name:\s*([^\s]+)\s*$", contents, re.MULTILINE)
        assert match and match.group(1) == skill_dir.name, (
            f"skill name must match directory: {skill}"
        )
        description = re.search(r"^description:\s*(\S.*)$", contents, re.MULTILINE)
        assert description, f"skill must carry a frontmatter description: {skill}"
        lines = contents.count("\n")
        assert lines <= MAX_SKILL_LINES, (
            f"skill {skill_dir.name} is {lines} lines, over the {MAX_SKILL_LINES}-line guidance; "
            f"move long material into references/ and point at it from SKILL.md"
        )


def validate_claude_hooks_file(plugin: Path, hooks_file: Path) -> None:
    """Validate Claude Code hooks.json structure and verify every script stays inside the package."""
    payload = load_json(hooks_file)
    assert isinstance(payload, dict) and set(payload) == {"hooks"}, (
        "Claude Code hooks.json must contain only a top-level 'hooks' object"
    )
    events = payload["hooks"]
    assert isinstance(events, dict) and events, "Claude Code hooks.json 'hooks' must be a non-empty object"

    plugin_root = plugin.resolve()
    for event_name, entries in events.items():
        assert isinstance(event_name, str) and event_name.strip(), "Claude Code hook event name must be non-empty"
        assert isinstance(entries, list) and entries, f"Claude Code hook event {event_name!r} must list rules"
        for entry in entries:
            assert isinstance(entry, dict) and set(entry) <= {"matcher", "hooks"}, (
                f"unexpected keys in Claude Code hook rule for {event_name!r}: {sorted(entry) if isinstance(entry, dict) else type(entry).__name__}"
            )
            matcher = entry.get("matcher")
            assert isinstance(matcher, str) and matcher.strip(), (
                f"Claude Code hook rule for {event_name!r} must set a non-empty matcher"
            )
            rule_hooks = entry.get("hooks")
            assert isinstance(rule_hooks, list) and rule_hooks, (
                f"Claude Code hook rule for {event_name!r} must list at least one hook"
            )
            for hook in rule_hooks:
                assert isinstance(hook, dict) and set(hook) <= {"type", "command", "timeout"}, (
                    f"unexpected keys in Claude Code hook entry for {event_name!r}"
                )
                assert hook.get("type") == "command", (
                    f"Claude Code hook entry for {event_name!r} must use type 'command'"
                )
                command = hook.get("command")
                assert isinstance(command, str) and command.strip(), (
                    f"Claude Code hook entry for {event_name!r} must set a non-empty command"
                )
                if "timeout" in hook:
                    timeout = hook["timeout"]
                    assert isinstance(timeout, (int, float)) and not isinstance(timeout, bool) and timeout > 0, (
                        f"Claude Code hook timeout for {event_name!r} must be a positive number"
                    )
                try:
                    tokens = shlex.split(command)
                except ValueError as error:
                    raise AssertionError(f"invalid shell syntax in Claude Code hook command: {command!r}") from error
                assert tokens, f"Claude Code hook command for {event_name!r} must not be empty"
                targets = [token for token in tokens if "${CLAUDE_PLUGIN_ROOT}" in token]
                assert targets, (
                    f"Claude Code hook command must reference a packaged script under {CLAUDE_PLUGIN_ROOT_PREFIX}: {command!r}"
                )
                for token in targets:
                    assert token.startswith(CLAUDE_PLUGIN_ROOT_PREFIX), (
                        f"Claude Code hook script reference must start with {CLAUDE_PLUGIN_ROOT_PREFIX}: {token!r}"
                    )
                    relative = token[len(CLAUDE_PLUGIN_ROOT_PREFIX):]
                    assert relative and not relative.startswith("/"), (
                        f"invalid Claude Code hook script path: {token!r}"
                    )
                    resolved = (plugin / relative).resolve()
                    assert resolved.is_relative_to(plugin_root), (
                        f"Claude Code hook script escapes package: {token!r}"
                    )
                    assert resolved.is_file(), f"missing Claude Code hook script: {token!r}"


def validate_host_hooks(root: Path) -> None:
    """Only Claude Code may declare packaged hooks; Codex and Cursor must not."""
    plugin = plugin_dir(root)
    for directory in (".codex-plugin", ".cursor-plugin"):
        manifest = load_json(plugin / directory / "plugin.json")
        assert "hooks" not in manifest, f"{directory} must not declare lifecycle hooks"

    claude_manifest = load_json(plugin / ".claude-plugin" / "plugin.json")
    declared = claude_manifest.get("hooks")
    hooks_file = plugin / CLAUDE_HOOKS_REL
    if declared is not None:
        assert declared == CLAUDE_HOOKS_PATH, (
            f".claude-plugin hooks must point to {CLAUDE_HOOKS_PATH}: {declared!r}"
        )
        assert hooks_file.is_file() and not hooks_file.is_symlink(), (
            f".claude-plugin declares hooks but {CLAUDE_HOOKS_REL} is missing"
        )
    elif hooks_file.exists():
        raise AssertionError(f".claude-plugin must declare {CLAUDE_HOOKS_PATH} when {CLAUDE_HOOKS_REL} is bundled")

    extra_hooks = sorted(
        str(path.relative_to(plugin))
        for path in plugin.rglob("hooks*.json")
        if path.relative_to(plugin).as_posix() != CLAUDE_HOOKS_REL
    )
    assert not extra_hooks, f"plugin must not bundle lifecycle hooks outside {CLAUDE_HOOKS_REL}: {extra_hooks}"

    if hooks_file.is_file():
        validate_claude_hooks_file(plugin, hooks_file)


def validate_relative_links(root: Path) -> None:
    """A distribution must retain the local Markdown references its skills load."""
    for source in plugin_dir(root).rglob("*.md"):
        for target in re.findall(r"\[[^\]]+\]\(([^\s)]+)\)", source.read_text(encoding="utf-8")):
            if "://" in target or target.startswith("#"):
                continue
            path = (source.parent / target.split("#", 1)[0]).resolve()
            assert path.is_relative_to(plugin_dir(root).resolve()), f"reference escapes package: {source}: {target}"
            assert path.exists(), f"missing relative reference: {source}: {target}"


def validate_notices(root: Path) -> None:
    license_file = plugin_dir(root) / "licenses/Apache-2.0.txt"
    assert license_file.is_file(), "missing bundled HyperFrames license"
    assert hashlib.sha256(license_file.read_bytes()).hexdigest() == HYPERFRAMES_LICENSE_SHA256, (
        "bundled HyperFrames license must match the verified upstream text"
    )


def private_content(name: str, text: str) -> list[str]:
    """Name the kind, file, and line only: CI logs are public, so a finding never repeats the text it matched."""
    return [
        f"{kind}: {name}:{line}"
        for kind, pattern in PRIVATE_CONTENT.items()
        for line in sorted({text.count("\n", 0, match.start()) + 1 for match in pattern.finditer(text)})
    ]


def validate_public_content(root: Path) -> None:
    findings = []
    for path in sorted(root.rglob("*")):
        relative = path.relative_to(root)
        if UNPUBLISHED_DIRS.intersection(relative.parts) or path.name.startswith(".env") or not path.is_file():
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue
        findings += private_content(relative.as_posix(), text)
    assert not findings, "public files must not carry private material:\n" + "\n".join(findings)


def main(root: Path = ROOT) -> None:
    version = validate_manifests(root)
    validate_marketplaces(root, version)
    validate_mcp(root, version)
    validate_releases(root, version)
    validate_antigravity(root)
    validate_skill_structure(root)
    validate_host_hooks(root)
    validate_relative_links(root)
    validate_notices(root)
    validate_public_content(root)
    print(f"Validated {PLUGIN_DIRNAME} {version} for Codex, Claude Code, Cursor, and Antigravity")


if __name__ == "__main__":
    main()
