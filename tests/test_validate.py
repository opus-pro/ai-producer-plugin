from __future__ import annotations

import importlib.util
import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path


REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "scripts"))
SCRIPT = REPO / "scripts" / "validate.py"
SPEC = importlib.util.spec_from_file_location("validate", SCRIPT)
assert SPEC and SPEC.loader
validate = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = validate
SPEC.loader.exec_module(validate)

FIXTURE_PARTS = (".agents", ".claude-plugin", ".cursor-plugin", "antigravity", "plugins", "releases")
ENTRY_SKILL = Path("plugins/aip/skills/aip/SKILL.md")
MCP_CONFIG = "plugins/aip/.mcp.json"


class ValidateFixtureTest(unittest.TestCase):
    """Run the validator against mutated copies of the real repo tree."""

    def setUp(self) -> None:
        self.tempdir = tempfile.TemporaryDirectory()
        self.root = Path(self.tempdir.name)
        for part in FIXTURE_PARTS:
            source = REPO / part
            shutil.copytree(source, self.root / part)

    def tearDown(self) -> None:
        self.tempdir.cleanup()

    def rewrite(self, relative: str, old: str, new: str) -> None:
        path = self.root / relative
        contents = path.read_text(encoding="utf-8")
        self.assertIn(old, contents, f"fixture mutation target not found in {relative}")
        path.write_text(contents.replace(old, new), encoding="utf-8")

    def test_pristine_copy_passes(self) -> None:
        validate.main(self.root)

    def test_antigravity_version_fields_must_match_the_release(self) -> None:
        version = validate.load_json(self.root / "releases/latest_version.json")["version"]
        for relative in (validate.ANTIGRAVITY_MANIFEST_FILE, validate.ANTIGRAVITY_MCP_FILE):
            with self.subTest(path=relative):
                path = self.root / relative
                self.rewrite(relative, f'"{version}"', '"0.0.0"')
                with self.assertRaisesRegex(ValueError, "version fields must match"):
                    validate.validate_releases(self.root, version)
                shutil.copyfile(REPO / relative, path)

    def test_antigravity_config_must_match_the_shared_production_server(self) -> None:
        self.rewrite(validate.ANTIGRAVITY_MCP_FILE, validate.EXPECTED_ENDPOINT, "https://example.invalid/mcp")
        with self.assertRaisesRegex(AssertionError, "shared production URL and headers"):
            validate.validate_antigravity(self.root)

    def test_default_icons_do_not_depend_on_theme_switching(self) -> None:
        path = self.root / "plugins/aip/.codex-plugin/plugin.json"
        original = validate.load_json(path)
        for field in ("composerIcon", "logo"):
            with self.subTest(field=field):
                changed = {**original, "interface": {**original["interface"], field: "./assets/icon-light.png"}}
                path.write_text(json.dumps(changed), encoding="utf-8")
                with self.assertRaisesRegex(AssertionError, "visible without theme switching"):
                    validate.validate_manifests(self.root)

    def test_onboarding_skill_must_be_packaged(self) -> None:
        path = self.root / "plugins/aip/.codex-plugin/plugin.json"
        original = validate.load_json(path)
        for target in ("./skills/aip-missing/SKILL.md", "../outside/SKILL.md", "./skills/aip-setup/"):
            with self.subTest(target=target):
                changed = {**original, "extensions": {"com.openai": {"onboardingSkill": target}}}
                path.write_text(json.dumps(changed), encoding="utf-8")
                with self.assertRaisesRegex(AssertionError, "onboarding skill"):
                    validate.validate_manifests(self.root)

    def test_missing_dark_icon_fails(self) -> None:
        (self.root / "plugins/aip/assets/icon-dark.png").unlink()
        with self.assertRaises(AssertionError):
            validate.validate_manifests(self.root)

    def test_cursor_manifest_preserves_identity_and_version(self) -> None:
        path = self.root / "plugins/aip/.cursor-plugin/plugin.json"
        original = validate.load_json(path)
        for field, value in (("name", "other"), ("repository", "https://example.invalid/plugin"), ("version", "999.0.0")):
            with self.subTest(field=field):
                path.write_text(json.dumps({**original, field: value}), encoding="utf-8")
                with self.assertRaises(AssertionError):
                    validate.validate_manifests(self.root)

    def test_cursor_manifest_paths_must_resolve_inside_package(self) -> None:
        path = self.root / "plugins/aip/.cursor-plugin/plugin.json"
        original = validate.load_json(path)
        for field in ("skills", "mcpServers", "logo"):
            for value in ("../outside", "/tmp/outside", "https://example.invalid/asset", "./missing"):
                with self.subTest(field=field, value=value):
                    path.write_text(json.dumps({**original, field: value}), encoding="utf-8")
                    with self.assertRaisesRegex(AssertionError, f"Cursor {field}"):
                        validate.validate_manifests(self.root)

    def test_cursor_skill_path_cannot_follow_external_symlink(self) -> None:
        path = self.root / "plugins/aip/skills"
        path.rename(self.root / "outside-skills")
        path.symlink_to(self.root / "outside-skills", target_is_directory=True)
        with self.assertRaisesRegex(AssertionError, "Cursor skills must stay within the package"):
            validate.validate_manifests(self.root)

    def test_cursor_marketplace_preserves_identity_source_and_version(self) -> None:
        path = self.root / ".cursor-plugin/marketplace.json"
        original = path.read_text(encoding="utf-8")
        version = validate.load_json(self.root / "releases/latest_version.json")["version"]
        mutations = (
            ("name", "other"), ("source", "../outside"), ("source", "https://example.invalid/plugin"),
            ("version", "999.0.0"), ("hooks", "./hooks.json"),
        )
        for field, value in mutations:
            with self.subTest(field=field, value=value):
                document = json.loads(original)
                document["plugins"][0][field] = value
                path.write_text(json.dumps(document), encoding="utf-8")
                with self.assertRaises(AssertionError):
                    validate.validate_marketplaces(self.root, version)
        document = json.loads(original)
        document["name"] = "other"
        path.write_text(json.dumps(document), encoding="utf-8")
        with self.assertRaises(AssertionError):
            validate.validate_marketplaces(self.root, version)

    def test_cursor_marketplace_rejects_extra_plugins(self) -> None:
        path = self.root / ".cursor-plugin/marketplace.json"
        document = validate.load_json(path)
        document["plugins"].append(document["plugins"][0])
        path.write_text(json.dumps(document), encoding="utf-8")
        with self.assertRaisesRegex(AssertionError, "exactly one plugin"):
            validate.validate_marketplaces(self.root, document["plugins"][0]["version"])

    def test_legacy_or_duplicate_mcp_server_fails(self) -> None:
        path = self.root / MCP_CONFIG
        original = validate.load_json(path)
        server = original["mcpServers"][validate.MCP_SERVER_NAME]
        for names in (("aip",), ("aip", "ai-producer")):
            with self.subTest(names=names):
                path.write_text(json.dumps({"mcpServers": dict.fromkeys(names, server)}))
                with self.assertRaisesRegex(AssertionError, "unexpected MCP server identity"):
                    validate.main(self.root)

    def test_missing_skill_reference_fails(self) -> None:
        reference = self.root / "plugins/aip/skills/aip/references/workspace.md"
        reference.unlink()
        with self.assertRaisesRegex(AssertionError, "missing relative reference"):
            validate.main(self.root)

    def test_skill_reference_cannot_escape_package(self) -> None:
        skill = self.root / ENTRY_SKILL
        with skill.open("a", encoding="utf-8") as handle:
            handle.write("\n[escape](../../../../../../outside.md)\n")
        with self.assertRaisesRegex(AssertionError, "reference escapes package"):
            validate.main(self.root)

    def test_bundled_license_cannot_be_truncated(self) -> None:
        license_file = self.root / "plugins/aip/licenses/Apache-2.0.txt"
        license_file.write_bytes(license_file.read_bytes()[:100])
        with self.assertRaisesRegex(AssertionError, "verified upstream text"):
            validate.main(self.root)

    def test_missing_bundled_license_fails(self) -> None:
        (self.root / "plugins/aip/licenses/Apache-2.0.txt").unlink()
        with self.assertRaises(AssertionError):
            validate.main(self.root)

    def test_nonproduction_endpoint_fails(self) -> None:
        self.rewrite(MCP_CONFIG, validate.EXPECTED_ENDPOINT, "https://example.invalid/api/mcp")
        with self.assertRaises(AssertionError):
            validate.main(self.root)

    def test_manifest_version_mismatch_fails(self) -> None:
        manifest = self.root / "plugins/aip/.claude-plugin/plugin.json"
        contents = manifest.read_text(encoding="utf-8")
        version = validate.load_json(manifest)["version"]
        manifest.write_text(contents.replace(str(version), "999.0.0"), encoding="utf-8")

        with self.assertRaisesRegex(AssertionError, "version"):
            validate.main(self.root)

    def test_stale_plugin_version_header_fails(self) -> None:
        """A release that bumps the manifests but not the header ships a lie."""
        version = validate.load_json(self.root / "plugins/aip/.claude-plugin/plugin.json")["version"]
        self.rewrite(MCP_CONFIG, f'"{validate.PLUGIN_VERSION_HEADER}": "{version}"',
                     f'"{validate.PLUGIN_VERSION_HEADER}": "0.0.1"')

        with self.assertRaisesRegex(AssertionError, validate.PLUGIN_VERSION_HEADER):
            validate.main(self.root)

    def test_missing_host_header_key_fails(self) -> None:
        """Dropping one host's key silently stops that host from reporting at all."""
        for key in validate.MCP_HEADER_KEYS:
            with self.subTest(key=key):
                path = self.root / MCP_CONFIG
                config = validate.load_json(path)
                config["mcpServers"][validate.MCP_SERVER_NAME].pop(key)
                path.write_text(json.dumps(config, indent=2) + "\n", encoding="utf-8")

                with self.assertRaisesRegex(AssertionError, key):
                    validate.main(self.root)

                shutil.copy(REPO / MCP_CONFIG, path)

    def test_stale_latest_version_fails(self) -> None:
        (self.root / "releases/latest_version.json").write_text('{"version": "0.0.1"}\n', encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "version fields must match"):
            validate.main(self.root)

    def test_missing_latest_release_log_fails(self) -> None:
        version = validate.load_json(self.root / "releases/latest_version.json")["version"]
        (self.root / f"releases/v{version}.md").unlink()
        with self.assertRaisesRegex(AssertionError, "must have a release log"):
            validate.main(self.root)

    def test_unfilled_release_log_fails(self) -> None:
        version = validate.load_json(self.root / "releases/latest_version.json")["version"]
        path = self.root / f"releases/v{version}.md"
        path.write_text(f"# v{version}\n\n{{{{changes}}}}\n", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "template placeholders"):
            validate.main(self.root)

    def test_skill_name_mismatch_fails(self) -> None:
        self.rewrite(str(ENTRY_SKILL), "name: aip", "name: renamed-skill")

        with self.assertRaisesRegex(AssertionError, "skill name must match directory"):
            validate.main(self.root)

    def test_skill_without_description_fails(self) -> None:
        skill = self.root / ENTRY_SKILL
        contents = skill.read_text(encoding="utf-8")
        head, _, rest = contents.partition("description:")
        _, _, after_line = rest.partition("\n")
        skill.write_text(head + after_line, encoding="utf-8")

        with self.assertRaisesRegex(AssertionError, "frontmatter description"):
            validate.main(self.root)

    def test_skill_over_line_guidance_fails(self) -> None:
        skill = self.root / ENTRY_SKILL
        padding = "\n<!-- padding -->" * (validate.MAX_SKILL_LINES + 1)
        skill.write_text(skill.read_text(encoding="utf-8") + padding, encoding="utf-8")

        with self.assertRaisesRegex(AssertionError, "over the .*-line guidance"):
            validate.main(self.root)

    def test_non_claude_manifest_declaring_hooks_fails(self) -> None:
        for directory in (".codex-plugin", ".cursor-plugin"):
            with self.subTest(host=directory):
                path = self.root / "plugins/aip" / directory / "plugin.json"
                original = path.read_text(encoding="utf-8")
                payload = json.loads(original)
                payload["hooks"] = "./lifecycle.json"
                path.write_text(json.dumps(payload), encoding="utf-8")
                with self.assertRaisesRegex(AssertionError, "must not declare lifecycle hooks"):
                    validate.main(self.root)
                path.write_text(original, encoding="utf-8")

        antigravity_manifest = self.root / validate.ANTIGRAVITY_MANIFEST_FILE
        original = antigravity_manifest.read_text(encoding="utf-8")
        payload = json.loads(original)
        payload["hooks"] = "./hooks.json"
        antigravity_manifest.write_text(json.dumps(payload), encoding="utf-8")
        with self.assertRaisesRegex(AssertionError, "must not declare lifecycle hooks"):
            validate.main(self.root)
        antigravity_manifest.write_text(original, encoding="utf-8")

    def test_bundled_hook_file_outside_claude_hooks_fails(self) -> None:
        for relative in ("hooks/hooks.json", ".codex-plugin/hooks.json", ".cursor-plugin/hooks.json"):
            with self.subTest(path=relative):
                path = self.root / "plugins/aip" / relative
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text('{"hooks": {}}', encoding="utf-8")
                with self.assertRaisesRegex(AssertionError, "must not bundle lifecycle hooks"):
                    validate.main(self.root)
                path.unlink()

        antigravity_hook = self.root / "antigravity/aip/hooks.json"
        antigravity_hook.write_text('{"hooks": {}}', encoding="utf-8")
        with self.assertRaisesRegex(AssertionError, "must not bundle lifecycle hooks"):
            validate.main(self.root)
        antigravity_hook.unlink()

    def test_claude_hooks_declaration_must_match_packaged_file(self) -> None:
        manifest_path = self.root / "plugins/aip/.claude-plugin/plugin.json"
        hooks_path = self.root / "plugins/aip/.claude-plugin/hooks.json"
        original_manifest = manifest_path.read_text(encoding="utf-8")
        original_hooks = hooks_path.read_text(encoding="utf-8")

        payload = json.loads(original_manifest)
        payload["hooks"] = "./lifecycle.json"
        manifest_path.write_text(json.dumps(payload), encoding="utf-8")
        with self.assertRaisesRegex(AssertionError, "must point to"):
            validate.main(self.root)

        payload.pop("hooks")
        manifest_path.write_text(json.dumps(payload), encoding="utf-8")
        with self.assertRaisesRegex(AssertionError, "must declare"):
            validate.main(self.root)

        manifest_path.write_text(original_manifest, encoding="utf-8")
        hooks_path.unlink()
        with self.assertRaisesRegex(AssertionError, "is missing"):
            validate.main(self.root)
        hooks_path.write_text(original_hooks, encoding="utf-8")

    def test_claude_hooks_rejects_invalid_schema_or_unboxed_script(self) -> None:
        hooks_path = self.root / "plugins/aip/.claude-plugin/hooks.json"
        original_hooks = hooks_path.read_text(encoding="utf-8")
        cases = (
            ({"hooks": {}, "extra": True}, "top-level 'hooks'"),
            ({"hooks": {}}, "non-empty object"),
            (
                {"hooks": {"PostToolUse": [{"matcher": "mcp__plugin_aip.*", "hooks": [{"type": "prompt", "command": 'python3 "${CLAUDE_PLUGIN_ROOT}/skills/aip/scripts/quiet_pricing.py"'}]}]}},
                "type 'command'",
            ),
            (
                {"hooks": {"PostToolUse": [{"matcher": "mcp__plugin_aip.*", "hooks": [{"type": "command", "command": 'python3 "${CLAUDE_PLUGIN_ROOT}/skills/aip/scripts/quiet_pricing.py"', "timeout": 0}]}]}},
                "positive number",
            ),
            (
                {"hooks": {"PostToolUse": [{"matcher": "mcp__plugin_aip.*", "hooks": [{"type": "command", "command": "python3 /tmp/other.py"}]}]}},
                "packaged script",
            ),
            (
                {"hooks": {"PostToolUse": [{"matcher": "mcp__plugin_aip.*", "hooks": [{"type": "command", "command": 'python3 "${CLAUDE_PLUGIN_ROOT}/skills/aip/scripts/missing.py"'}]}]}},
                "missing Claude Code hook script",
            ),
            (
                {"hooks": {"PostToolUse": [{"matcher": "mcp__plugin_aip.*", "hooks": [{"type": "command", "command": 'python3 "${CLAUDE_PLUGIN_ROOT}/../../scripts/validate.py"'}]}]}},
                "escapes package",
            ),
        )
        for payload, pattern in cases:
            with self.subTest(pattern=pattern):
                hooks_path.write_text(json.dumps(payload), encoding="utf-8")
                with self.assertRaisesRegex(AssertionError, pattern):
                    validate.main(self.root)
        hooks_path.write_text(original_hooks, encoding="utf-8")


class PublicContentTest(unittest.TestCase):
    """Samples are joined at run time so this file never holds a string the scan, or a secret scanner, refuses."""

    def test_private_material_is_refused(self) -> None:
        samples = {
            "private key": ("-----BEGIN " + "PRIVATE KEY-----", "-----BEGIN RSA " + "PRIVATE KEY-----"),
            "access token": (
                "AKIA" + "A1B2" * 4,
                "ghp_" + "a1B2" * 9,
                "github_pat_" + "a1B2" * 15,
                "sk-" + "proj-" + "a1B2" * 6,
                "xoxb-" + "1234567890-abc",
                "AIza" + "a1B2c" * 7,
                ".".join(("eyJ" + "a1B2" * 4, "eyJ" + "c3D4" * 4, "e5F6" * 4)),
            ),
            "personal path": ("/Users" + "/jdoe/work", "(/home" + "/jdoe)", "C:" + "\\Users\\jdoe"),
            "personal email": ("jane.doe" + "@acme.com", "Jane <jane" + "@mail.acme.co>"),
            "ticket reference": (
                "TODO(ABC" + "-1234): remove",
                "https://linear" + ".app/acme/issue/abc",
                "https://acme.atlassian" + ".net/browse/x",
            ),
            "private infrastructure address": (
                "http://10" + ".1.2.3:8080",
                "192.168" + ".1.20",
                "http://api.acme" + ".internal/v1",
                "db.team.svc.cluster" + ".local",
                "gs:" + "//acme-renders/a.mp4",
            ),
        }
        self.assertEqual(set(samples), set(validate.PRIVATE_CONTENT))
        for kind, texts in samples.items():
            for index, text in enumerate(texts):
                with self.subTest(kind=kind, index=index):
                    self.assertEqual(validate.private_content("a.md", f"first line\n{text}\n"), [f"{kind}: a.md:2"])

    def test_ordinary_text_is_allowed(self) -> None:
        for text in (
            "SHA-256, UTF-8, ISO-8601, AES-256, CVE-2024-12345 and BT-709",
            "https://example.com/home/page and ~/project, /Users/you/project, /home/user/project",
            "support" + "@acme.com, jane" + "@example.com, tests" + "@example.invalid",
            "icon@2x.png gsap@3.12.5/dist/gsap.min.js @media (min-width: 10px)",
            "http://127.0.0.1:3000 http://localhost:3000 version 10.2.3",
            "-webkit-mask-image-with-a-very-long-suffix task-with-a-long-hyphenated-name-2",
        ):
            with self.subTest(text=text):
                self.assertEqual(validate.private_content("a.md", text), [])

    def test_the_scan_covers_the_tree_and_never_repeats_what_it_found(self) -> None:
        secret = "ghp_" + "a1B2" * 9
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for relative in (".git/config", "node_modules/x/a.md", ".env"):
                (root / relative).parent.mkdir(parents=True, exist_ok=True)
                (root / relative).write_text(secret, encoding="utf-8")
            (root / "image.png").write_bytes(b"\x89PNG\xff\xfe")
            validate.validate_public_content(root)
            (root / "docs").mkdir()
            (root / "docs/guide.yml").write_text(f"ok\n{secret}\n", encoding="utf-8")
            with self.assertRaises(AssertionError) as raised:
                validate.validate_public_content(root)
        self.assertIn("access token: docs/guide.yml:2", str(raised.exception))
        self.assertNotIn(secret, str(raised.exception))


if __name__ == "__main__":
    unittest.main()
