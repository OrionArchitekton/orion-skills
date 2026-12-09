# Changelog

All notable changes to the orion-skills library. This project follows Semantic
Versioning (https://semver.org): adding a skill is a MINOR bump, a non-breaking change to
an existing skill is a PATCH, and removing or breaking a skill is a MAJOR bump.

## [1.0.0] - Unreleased (prepared 2026-11-26)

MAJOR release: `delegate` now rejects workspace-local and relative CLI
installations that earlier versions accepted (PR #35), which breaks those
setups. It also adds three skills and directory-listing metadata. The catalog
now contains 32 skills.

### Breaking

- Delegate rejects relative and workspace-controlled CLI selections before launch,
  checks intermediate symlinks and rechecks the selected launcher before spawning.
  Outside custom, user, system and manager-shim layouts retain launcher identity.
  Workspace-local and relative installs previously accepted now fail; use a CLI
  installed outside the workspace with an absolute PATH entry (an outside symlink
  to an in-workspace target does not migrate it). See
  `docs/runbooks/delegate-executable-selection.md` for the fixture compatibility
  matrix, migration and unqualified native-platform boundaries.
- Delegate passes `--ignore-rules` to `codex exec`, so user and project
  execpolicy `.rules` files no longer apply to delegated runs. Codex runs a
  command matched by an explicit `allow` rule outside the sandbox without
  prompting, so a rule saved in an earlier interactive session could give a
  read-only delegation write or network access. Managed requirements policy
  still applies. Requires a codex CLI whose `exec` accepts `--ignore-rules`
  (0.172.0 and 0.174.0 do; 0.104.0 does not); older CLIs now fail closed.
  Because the flag also drops restrictive rules, codex delegation now refuses
  to start unless every user and project rules file is provably allow-only
  (one plain allow rule per line); restrictive, computed or unparseable rules,
  unreadable files and files over 4 MiB fail closed. Move restrictions to
  managed requirements policy. Codex delegation now always requires
  `DELEGATE_CODEX_HOME`, the absolute path of the `CODEX_HOME` the codex
  launcher uses; it is never inferred from the launcher. The delegate scans
  that home, starts codex with `CODEX_HOME` set to it, and pins codex to the
  scanned working directory with `-C`. Set `DELEGATE_CODEX_HOME` (for a plain
  install, `~/.codex`) before upgrading.

### Added

- `orion-web-director`, `orion-frontend-builder` and `web-render-reviewer`: the
  9-stage web design triad (PR #37).
- Public technical identifier allowlist for the shared publish redactor (PR #36).
- Claude plugin listing metadata: `displayName` "Orion Skills", `author.url`, a
  rewritten description and a directory listing icon at `.claude-plugin/icon.png`
  (1024x1024 PNG).
- `gemini-extension.json`: the repository root is a skills-only Gemini CLI
  extension; Gemini CLI discovers `skills/*/SKILL.md`. No MCP servers.
- README "Examples" and "Data, network and privacy" sections.

### Changed

- Plugin runbook and README skill counts now read 32 (29 at v0.7.1).

## [0.7.1] - 2026-11-02

Published at `13ee89202f6a730e8b79326343bb885d0a82eda5` with a compatible optional
plugin loading path. Existing direct installs and the three Codex qualification
pins are unchanged.

### Added

- Optional Claude Code plugin manifest using the existing skill tree, qualified
  with Claude Code 2.1.316 validation and offline component inventory. No hooks,
  MCP servers, permissions, marketplace catalog or automatic updates are added.
- Clone/archive loading and removal runbook with explicit compatibility limits.

### Fixed

- Document plugin-relative, quoted helper paths for readonly, X, Gist and Grokbot
  while preserving their direct-install paths and helper implementations.

## [0.7.0] - 2026-11-02

Published at `530df6169d01ac65059e6de7cc6f04dad8f4865d`.
The released catalog contains 29 skills under the new-skill MINOR policy.

### Added

- **reprobe-stale-premise**: optional bounded read-only local file observations
  with explicit confirmed, drifted/refuted, missing and unknown results. Manual
  checks and the existing Codex qualification pin remain unchanged.
- **reassert-guards-on-rewrite**: a portable procedure and synthetic tenant-write
  example for verifying that moved guards still deny before the protected effect.
- **apply-review-findings**: a portable procedure and worked ledger for revalidating
  attributed findings at the current target and verifying immutable final source.
  Dan Mercede confirmed MIT adaptation rights and maintains both new procedures.
- **author-workflow-fanout**: optional local Node.js 24/POSIX helper that persists
  exact UTF-8 results before acceptance, bounds one complete serialized snapshot
  in bytes, and recovers every result with digest and final-count verification.
  Prose-only use remains supported; process/disk/recovery memory are unbounded.

### Fixed

- X and Gist refuse invalid or unreadable safety configuration, preserve damaged
  cap ledgers, and check the exact outbound text before reserving a send. The
  denylist remains one Python regex per line, including JSON-looking regexes.
- Tool routing requires affirmative authentication evidence; configured keys and
  successful commands with unknown output do not establish access. The TDD
  scanner example requires exit zero and a parsed empty findings array.
- Office-hours checks Git's exclusion path in ordinary and linked worktrees
  before profile, journey and analytics writes.

### Changed

- Task-scoped handoff guidance preserves task identity and checkpoints, verifies
  the accepted baseline, and refuses ambiguous legacy pickup.
- Release documentation runs on the feature branch before merge. Pre-PR review
  maps changed behavior to tests or worked scenarios.
- Adapted skills retain upstream and Orion notices in standalone copies. Research
  docs name executor prerequisites and record Dan Mercede's independent-authorship
  attestation with its evidence limits. Final qualification and explicit release
  approval were completed for this release; native research support is unqualified.
- Delegate documentation corrects the absolute-path trust claim. A stricter
  installation policy is deferred for an explicit platform/layout and version
  decision; this release preserves existing executable-selection behavior.
- CI runs pinned Python checks, bundled Node tests, X/Gist selftests, and narrow
  source/README/mandatory-file distribution contracts.

Release preparation and verification: [operator runbook](docs/runbooks/orion-skills-release.md).

## [0.6.0] - 2026-09-28

Catalog has grown from 26 skills to 27.

### Added

- **grokbot**: hands a task to a bot in xAI's Grok Bot desktop app through the documented routine webhook, and gets the result back through an outbox file the bot writes with the app's local execution, so no UI is touched (`grokbot-send --wait`, `--collect`). Also reads any bot's chat from the app's local cache (`grokbot-read`, an undocumented format labeled as such). Rails enforced in code: never resends a request that might have reached the server (the webhook has no documented idempotency), reporting an outcome-unknown exit with the request id instead; refuses webhook redirects so the key never reaches another host, and never prints a server's response body, which could echo it; accepts only https webhook URLs and never prints the URL or key; sends each request id at most once per machine (an atomic local ledger) and rejects path-like ids; reads only regular, size-capped result files and strips terminal control characters from anything it prints. The skill sets out when a bot is the right tool, the webhook-key plus local-execution trade-off, and the rules for driving the app's UI over the DevTools protocol. Ships a capability reference cited to the official docs.

### Fixed

- `readonly` hook: a `json.py` (or `json/` package) in the session directory no
  longer disables the gate. The harness runs hooks from the session directory and
  `python3 -` put it first on the import path, so an audited repo carrying that file
  turned an active marker into an allow and ran its own code on every edit attempt.
  The hook and `readonly-mode.sh` now run python isolated (`-I`). A fail-closed
  denial now prints the marker path and recovery commands on stderr instead of
  blocking silently; `status` runs the hook file directly and reports UNKNOWN for a
  hook the harness could not execute or start (exit 126/127). The hook no longer reads
  stdin before deciding: the payload only decorates the deny message, so it is read
  after the marker says deny, with a 1 s deadline and a 16 KiB cap, and the rest is
  drained for at most 2 s. A caller that stalls mid-write, or never writes, cannot hold
  the hook until the harness kills it, a large payload does not meet a closed pipe, and
  no process outlives the hook. The self-test runs the hook file directly, as the
  harness does.
- `readonly` hook: a marker that is not a regular file (a named pipe, a device, a
  socket) or is larger than 64 KiB now denies immediately. Previously a named pipe or
  an endless device at the marker path made the hook hang until the harness killed it,
  which lets the write run, and a pipe preloaded with `{"active": false}` could be read
  as a cleared marker. The hook now checks the file type before opening anything,
  opens without blocking, re-checks the open descriptor, and reads at most 64 KiB;
  `readonly-mode.sh on` refuses a reason too long to fit. The self-test adds those
  cases (including an oversized marker that parses as cleared) and now kills a hung
  hook's whole process group instead of orphaning its child.

### Changed

- Added a verified Codex CLI starter set for `reprobe-stale-premise`,
  `prove-control-binds`, and `prove-deploy-is-live`, with independent
  `$skill-installer` requests, non-overwriting manual local-install guidance,
  and a compatibility contract in CI.
- Quoted `reprobe-stale-premise` frontmatter so it is valid YAML and passes the
  OpenAI skill validator.
- Quoted `goal-prompt` frontmatter so strict YAML loaders stop skipping it (the
  `skills` CLI listed 25 of 26 skills), and added a contract test that parses every
  skill's frontmatter strictly (duplicate keys rejected, matching the CLI's parser)
  instead of only the Codex starter set.
- Documented listing and installing skills with the `skills` CLI, pinned to the
  version verified for Claude Code, including its telemetry opt-out.

## [0.5.1] - 2026-07-24

### Changed

- Normalized punctuation library-wide: every em, en, and horizontal-bar dash (446 occurrences across 37 files) is now a comma, colon, or hyphen. No behavior change. The sweep covers project docs, `SKILL.md` prose, `references/`, and the comments, docstrings, and console strings in `publish-core`; no regex pattern, denylist entry, or test fixture was altered, and the `publish-core` selftests still pass 19/19 and 43/43. Two generator templates (`pre-compact` handoff packs, `incident-as-code` solution docs) were emitting long dashes into every artifact they produced, which this also stops.

## [0.5.0] - 2026-07-08

Catalog has grown from 25 skills to 26.

### Added

- **delegate**: hands a scoped subagent, bulk, or background task to a non-Anthropic model CLI (Codex on a ChatGPT plan, Grok on a metered xAI key, or a free local model via Ollama) so it runs off the Anthropic budget with that vendor's native tool calling, behind a sandbox and env-scrub gate. Shells out to each vendor's own CLI rather than a router-proxy under `ANTHROPIC_BASE_URL` (a proxy corrupts tool calls). Security rails enforced in code: no sandbox-bypass flags, a whitelist environment scrub, absolute-path CLI resolution, and a read-only sandbox default.

## [0.4.0] - 2026-07-06

Catalog has grown from 21 skills to 25.

### Added

- **office-hours**: YC-style product ideation with six forcing questions, wedge and specificity pressure, and a builder brainstorm mode; saves a design doc.
- **investigate**: systematic debugging in four phases with an Iron Law: no fixes without root cause.
- **design-consultation**: a full design-system consultation (aesthetic, typography, color, layout, motion) that produces DESIGN.md as the project's design source of truth.
- **document-release**: post-ship documentation sync; reads all project docs, cross-references the diff, and updates them to match what actually shipped.

## [0.3.0] - 2026-07-06

Catalog has grown from 19 skills to 21.

### Added

- **reprobe-stale-premise**: re-probe any claim you did not just verify before acting on it; a handoff premise, a teammate diagnosis, or a stale registry state is a hypothesis, not a fact.
- **triage-fanout-verdicts**: read multi-agent fan-out verdicts honestly; an abstention or crashed lens is PENDING, never a verdict. Ships a deterministic triage helper.

### Changed

- **learn-capture**: optional confidence/scope calibration metadata on new notes.
- **goal-prompt**: deterministic validation checklist for emitted conditions plus context-economy guidance for the fired run.
- **author-workflow-fanout**: new unbounded-agent-hoard lint rule; the shipped linter gained wrapper-aware no-catch handling (safe and schema-bound wrappers recognized) and hardened numeric handling.
- **scope-guard**: non-goals clarification (write scope, not concurrent-session racing).

## [0.2.0] - 2026-07-04

Catalog has grown from 10 skills to 19.

### Added

- **orion-deep-research**: durable, fact-checked deep research with honest abstention accounting, an independent judge-gate, and persistence of the cited report.
- **oss-loop**: carry an OSS tool from idea to a published release, with a human touching only the irreversible gates.
- **chain-launcher**: surface the exact implement-phase command after a research or decision plan is approved.
- **tools-router**: an auth-aware, low-token index of the CLIs and MCP servers an agent can reach, preferring a working CLI over its MCP.
- **prove-deploy-is-live**: prove a deploy actually serves on its real route, because green CI, docker ps, and /health 200 all lie.
- **prove-control-binds**: prove a gate, hook, monitor, or reaper fires by injecting a synthetic violation and watching it block.
- **design-fail-closed-gate**: author unattended and self-policed gates that fail closed by construction.
- **author-workflow-fanout**: author a multi-agent fan-out correctly, with per-agent error handling, pipeline vs barrier choice, budget and cap loops, and bulk results written to disk.
- **tdd-loop**: drive a spec to a CI-green PR through a self-correcting RED/GREEN/REFACTOR loop where every green binds to an artifact; ships with advisory computational sensor gates (mutation, behavioral, and optional property-based) that RUN rather than read the diff, complementing the inferential reviewer roles, plus a coverage-is-not-a-quality-proxy red flag.

## [0.1.0] - 2026-06-21

Initial public release: 10 skills (gist, goal-prompt, incident-as-code, learn-capture, pre-compact, pre-pr, readonly, scope-guard, ship, x).

[0.2.0]: https://github.com/OrionArchitekton/orion-skills/releases/tag/v0.2.0
[0.1.0]: https://github.com/OrionArchitekton/orion-skills/releases/tag/v0.1.0
