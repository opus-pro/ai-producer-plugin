# Contributing

Open an issue for a bug or proposal, or submit a focused pull request. Include the expected behavior, observed behavior, and steps to reproduce. Use synthetic examples; do not upload private footage, transcripts, credentials, project identifiers, or account data.

## Local checks

Python 3.9 or newer is sufficient for the offline checks:

```bash
python3 scripts/test.py
```

The suite validates host identities, marketplace entries, MCP version headers, skill structure, package-relative Markdown links, Claude Code hooks in `.claude-plugin/hooks.json` (and the absence of lifecycle hooks for Codex, Cursor, and Antigravity), and the release rules. It also refuses generic forms of private material in any text file: keys and access tokens, home-folder paths, personal email addresses, ticket references, and private infrastructure addresses. A finding names the kind, file, and line, never the text. The scan does not replace reading the diff. No authentication or hosted processing is performed.

For packaging changes, validate the marketplace and bundle with Claude Code, test marketplace discovery in an isolated Codex profile, and load the local package in Cursor to confirm skill discovery and MCP server registration. Run `agy plugin validate --strict antigravity/aip` and verify package installation in Antigravity. Report client versions and distinguish static validation from authenticated integration checks. CI runs on GitHub-hosted runners without service credentials; private integration checks are maintained separately.

## Ownership and compatibility

This repository publishes the client plugin. The packages (`plugins/aip/` and `antigravity/aip/`) and all three marketplace manifests are generated from OpusClip's plugin source, which also runs the behavioral tests. They reach this repository as reviewed pull requests. Report a package problem as an issue. Release history, release tooling, and this repository's documentation are edited here. Do not introduce employee environments, private fixtures, internal notification integrations, or organization-specific release orchestration.

Preserve the `ai-producer-plugins` marketplace identifier, `aip` plugin name, and `ai-producer` MCP server name unless a change includes an explicit migration. Claude Code hooks are scoped to `plugins/aip/.claude-plugin/hooks.json` and reference only packaged scripts; Codex, Cursor, and Antigravity packages carry no lifecycle hooks, and the plugin contains no self-update commands. Users manage installation and updates through their client.

## Workspace contract

Keep the plugin focused on AIP capabilities and the workspace files accepted by the service. The editing skill and its workspace reference live under `plugins/aip/skills/aip/`. The `aip-composition` skill describes the composition, timing, and editor contract. The agent chooses its authoring tools; this package does not install an authoring framework or bundle animation runtimes or caption implementations.

Verify workspace requirements against the service's current acceptance and playback behavior. Separate required files from optional conventions, and transfer acceptance from preview/export validation. Tool descriptions own service procedures and costs; the workspace reference owns the file contract.

## Versions

Follow the shared [release rule](.agents/rules/release.md) when preparing a version update. Codex and Cursor reach it through `AGENTS.md`; Claude Code imports it through `CLAUDE.md`. Merge functional changes through ordinary PRs first, then prepare a separate PR titled exactly `chore: release vX.Y.Z`, for example `chore: release v1.1.4`. Documentation-only or test-only changes do not require a plugin version bump.

`releases/latest_version.json` is the canonical declared version. A release PR may change only the version fields listed in the [release rule](.agents/rules/release.md#version-source) and add the matching `releases/vX.Y.Z.md` log. All values must agree with the PR title and log version, and the version must increase in SemVer precedence over both the PR's starting version and the current base version. Prerelease and build suffixes are supported; a metadata-only change does not increase precedence. Other fields, other files, renames, deletions, and file-mode changes are not allowed in a release PR. Historical logs cannot be changed. Template, release-tooling, and new host metadata belong in ordinary PRs. Historical base commits and reissue sources may predate newer host packages. The current PR head must contain all host metadata.

A deleted immutable GitHub Release may be reissued under an explicitly requested `vX.Y.Z+reissue.N` tag without changing the plugin package version. The reviewed record in `releases/reissues.json` and separate `releases/reissue-vX.Y.Z.md` notes belong in an ordinary PR; the new tag points to the original release commit. This does not signal a plugin upgrade. Follow the [reissue procedure](.agents/rules/release.md#reissue-a-deleted-immutable-release), including human approval and publication checks.

Prepare the files locally, then complete the generated log. Omit Changes, Compatibility, or Validation when there is nothing noteworthy to report. Group changes by category, summarize related PRs together, and append one or more PR-number links to each change. Keep the generated Full Changelog comparison link at the end. Unfilled placeholders and empty retained sections fail validation. Full validation evidence belongs in the PR description even when omitted from the log. This command does not commit, push, tag, or publish:

```bash
python3 scripts/prepare_release.py 1.1.4
# Fill in releases/v1.1.4.md before running checks.
python3 scripts/test.py
```

The directory uses `latest_version.json`, `reissues.json`, and `template.md` for its helper files, followed by `vX.Y.Z.md` logs when sorted by name. See the [release directory guide](releases/README.md) for their usage and the initial import of published `v1.0.0` through `v1.1.3` notes. Legacy logs retain their published format; new releases follow the template. The initial import may add historical logs at or below the declared version without editing existing logs, and does not publish another release. Once tracking exists, ordinary PRs cannot add or change historical logs.

The `Validate release PR` workflow runs on PR creation, reopening, new commits, and edits, including title changes. It detects version updates regardless of the PR title and validates ordinary PRs for version consistency. It runs the trusted validator from the workflow's commit and reads PR Git objects without checking out or executing PR code. It needs no credentials. After this workflow reaches the default branch, configure `Release PR policy` as a required status check and require branches to be up to date before merging so the base-version comparison stays current.

To run the same check locally with both commits and their history fetched:

```bash
python3 scripts/check_release_pr.py --base origin/main --head HEAD --title 'chore: release v1.1.4'
```

Before preparing a new version, verify the latest published stable GitHub Release and compare it with the repository's declared version. Default to the next patch version. Minor or major increases require a separate second confirmation from the user before editing version files, even when the initial request specifies the bump type or exact target. Follow the shared [version-selection procedure](.agents/rules/release.md#choose-a-new-version) for discrepancies and confirmation details.

Describe user-visible behavior and validation in the pull request. A full release request lets Codex, Claude Code, or Cursor prepare the PR, wait for required checks and reviews, merge under repository rules, and publish in the same session using the user's authenticated GitHub CLI session. Before edits, the agent announces the current and target versions with links to the current Release and pending changes; it shares the release log and PR inspection links as they become available and continues the default patch flow without another confirmation. Preparation-only requests stop at the PR. The agent creates the version tag at the release PR's merged commit on upstream `main` and publishes the matching log as the GitHub Release body. CI validates release PRs but does not publish. See [publication with a user account](releases/README.md#publication-with-a-user-account) for the shared procedure, existing tags, and failure recovery.

## Source and assets

Submit only material you have the right to contribute under this repository's license. Preserve applicable third-party notices. Do not add recordings or copied assets without a documented redistribution basis. Contribution review includes the complete diff and public issue or pull-request text, including links and screenshots.
