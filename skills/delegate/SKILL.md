---
name: delegate
description: Use when your Claude Code orchestrator should hand a scoped subagent, workflow, or background task to a NON-Anthropic model to keep it off the Anthropic budget - GPT via Codex (ChatGPT subscription), Grok (metered xAI key), or a free local model via Ollama. Triggers - "delegate this to codex/grok/gemma", "run this off-budget", "hand this to a cheaper model", "/delegate". NOT a router-proxy under ANTHROPIC_BASE_URL (that corrupts tool calls); this shells out to each vendor's own headless CLI so tool-calling stays native.
---

# delegate - off-Anthropic subagent delegation

Keep your Claude model orchestrating; push scoped subagent, bulk, or background work to a
non-Anthropic model CLI so it runs **off the Anthropic budget** with that vendor's **native**
tool calling. The mechanism is a headless-CLI subprocess, never an `ANTHROPIC_BASE_URL`
router-proxy: a proxy makes a non-Claude model speak Claude Code's Anthropic-shaped API, and the
translation shim corrupts tool calls (empty-string params, fake tool_use, mistranslated server
tools, infinite Read loops). Each vendor's own CLI speaks its own protocol natively, so the tool
loop stays intact and the work bills that vendor, not your Anthropic allocation.

## When to use (the decision)

Call `should_delegate(task)` (pure fn in `scripts/delegate.py`) or apply its rule directly:

| Task shape | Recommend | Why |
|---|---|---|
| off-budget + bulk + cheap-ok | **gemma** | free local model via Ollama, zero marginal cost |
| off-budget + needs X/Grok | **grok** | metered xAI key, X-search-grounded |
| off-budget + frontier coding | **codex** | GPT on the ToS-sanctioned ChatGPT subscription |
| not off-budget | **stay-claude** | keep it on the orchestrator |

Only delegate genuinely separable, well-scoped work.

**Terms-of-Service reality (the binding constraint, not the tooling).** Reusing a consumer
*subscription* inside a third-party harness is prohibited and enforced at most vendors. Codex on
a ChatGPT plan is the one sanctioned subscription path. Grok here uses a **metered API key**, not
a consumer login; the local Ollama lane has no subscription to reuse. Do NOT wire a consumer
Gemini, Grok, or Claude subscription through this layer; if you want those models, use their paid
API keys.

## Usage

```bash
D=~/.claude/skills/delegate/scripts/delegate.py
python3 "$D" codex "Refactor foo.py for readability" --dry-run   # inspect argv + env, run nothing
python3 "$D" codex "Summarize the diff in HEAD"                    # real off-budget codex run
# grok + gemma read their config from the environment at call time (keep secrets off the argv):
XAI_API_KEY=xai-...                          python3 "$D" grok "X sentiment on agentic coding"
OLLAMA_HOST=http://<your-ollama-host>:11434  python3 "$D" gemma "cheap bulk summarize"
```

From Python (fan-out, abstention-safe):
```python
import delegate
delegate.fanout([
    {"target": "codex", "task": "..."},
    {"target": "gemma", "task": "..."},   # runs concurrently; errored lens -> state:"pending", never dropped
])
```

## Security posture (enforced in code, asserted by tests)

- NEVER emits a sandbox-bypass flag (`--dangerously-*`, `-y`, `--yolo`, ...). Community CLI-bridges
  commonly bake those in; this layer exists partly to avoid that.
- Child env is a least-privilege WHITELIST: base keys + ONLY the target's own key; no
  sibling-provider keys, no GH/Slack/secret-manager/Anthropic tokens.
- Child CLI selection must be an absolute first PATH hit outside the workspace.
  Each traversed symlink/junction is checked, and the exact selected launcher is
  checked again immediately before dispatch; launcher identity is preserved.
  Unsafe selections raise `DelegateError`, with no fallback to another CLI.
  This is workspace path exclusion, not publisher/binary authentication.
- codex runs `codex exec -s <sandbox> -c approval_policy="never"` (both pinned after `exec`, never
  inherited from the user's codex config). The sandbox defaults to read-only; `--write` escalates to
  `workspace-write` (never `danger-full-access`).
- codex also runs with `--ignore-rules`: user and project execpolicy `.rules` files are not loaded.
  Codex runs a command matched by an explicit `allow` rule outside the sandbox without prompting,
  so an approval saved in an interactive session must not lift a delegated run. Managed
  requirements policy still applies. A codex CLI without the flag rejects the argv (fail-closed).
  The flag drops restrictive rules too, so before spawning codex the delegate scans the user rules
  of the declared home (`$DELEGATE_CODEX_HOME/rules`) and every `.codex/rules` from the working
  directory upward, and refuses to run unless every regular `.rules` file is provably allow-only: one plain
  `prefix_rule(pattern=[...])` (optional `decision="allow"`, `justification=...`) or
  `network_rule(..., decision="allow")` per line, plus comments. Anything else (restrictive or
  computed decisions, multi-line calls, other statements), an unreadable file, or a file over
  4 MiB fails closed. Symlinked and special entries are skipped, as codex skips them. Move
  restrictions to managed requirements policy to keep delegating.
- codex delegation always needs `DELEGATE_CODEX_HOME`: the absolute path of an existing directory
  that is the `CODEX_HOME` the codex launcher uses (for a plain install, the default `~/.codex`).
  It is never inferred, and an ambient `CODEX_HOME` does not count: no inspection of a launcher
  (script, Node.js launcher or native shim) can prove which home it will use. The delegate scans
  exactly that home, starts codex with `CODEX_HOME` set to it, and passes `-C <cwd>` so codex's
  project rules come from the directory that was scanned. A launcher that overrides `CODEX_HOME`
  or the working directory with anything else is outside this contract.
  Opt-in live check: `DELEGATE_LIVE_CANARY=1 DELEGATE_LIVE_CANARY_AUTH=<auth.json> python -m pytest
  tests/test_delegate_exec_policy_isolation.py` (spends a little model quota).
- codex stdin is `/dev/null` (guards the >=0.120 non-TTY exec deadlock).
- **Rule of Two:** a delegate acting on untrusted input must not also hold private access AND
  unsandboxed/consequential output at once. Keep the sandbox read-only unless you have vetted the input.

## Gotchas

- **Compatibility change proposed for the next MAJOR release:** relative/empty PATH
  selections and even intentional workspace-local CLI installs are now denied.
  System, user, custom and group-writable absolute installations outside the
  workspace remain accepted; no fixed installation allowlist is used.
  Workspace means the nearest enclosing `.git` marker, otherwise cwd. Start a
  non-Git call at the intended workspace root; nested repos define separate roots.
  Choose a vetted external installation deliberately; do not bypass denial by
  pointing an outside symlink back into the workspace. No version is reserved.
- The OS, caller cwd/marker selection, outside installation writers and launcher
  contents are trusted. Interpreters, dependencies, inherited PATH and HOME access
  are unchanged. Hard-link/mount aliases and same-user replacement after the last
  check are not prevented. Use OS isolation for hostile code. Native Windows and
  macOS process execution remain unqualified; Linux fixture results are not native
  platform certification.
- The helper assignment above remains a deliberate direct-install path. Plugin-only
  helper resolution is not qualified by this change, and loading grants no
  execution permission.

- grok/gemma need their config at call time: an `XAI_API_KEY` for grok, an `OLLAMA_HOST` pointed
  at your endpoint for gemma. Without them the run fails honestly (no silent fallback). A shell
  HOOK cannot reliably wrap a secret-injection step (it fails open); call this from an interactive
  session or a timer/service that already has the secret in its environment.
- codex OAuth tokens are single-use/rotating; a concurrent Codex app-server (e.g. an IDE
  extension) can invalidate this one (`refresh_token_reused` 401). `codex login status` can LIE;
  trust a real run.
- gemma uses `keep_alive:-1` so a probe does not evict the hot local model.
- Parallel fan-out: codex app-server launches serialize via a broker; grok/gemma are independent.
  Reap an orphaned broker process by EXACT PID, never a broad `pkill -f`.
- The `grok -p/--single` flag is load-bearing: a positional prompt opens the interactive TUI and
  hangs a non-interactive caller.

## Boundary (defer to your own setup)

This skill is the DECISION + a uniform 3-target interface + fan-out; it is deliberately not a
credential manager or a deploy tool. Secret storage/injection, which host runs Ollama, and which
ChatGPT/xAI plan you hold are your environment's concern. Provide `XAI_API_KEY` and `OLLAMA_HOST`
from wherever you keep them; the skill only ever reads the one key its target needs and never
prints it. Adapt the three target CLIs to whichever vendor CLIs you have authenticated locally.

Verify a target is live before trusting it: `python3 scripts/delegate.py codex "Reply with exactly: PONG"`
should return `ok:true, off_anthropic:true` with an absolute `argv0` and a genuine model reply.
