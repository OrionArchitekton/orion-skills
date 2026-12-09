#!/usr/bin/env python3
"""delegate.py - off-Anthropic subagent-delegation layer for the Claude Code orchestrator.

Your Claude model stays the orchestrator; this hands a scoped subagent/background task to a
NON-Anthropic model CLI so the work runs off the Anthropic budget. Three targets:

  codex  -> `codex exec` on the operator's ChatGPT SUBSCRIPTION (ToS-sanctioned, off-budget)
  grok   -> `grok` (xAI Grok Build TUI) on a METERED XAI_API_KEY (sanctioned api-key path)
  gemma  -> a free local model via a self-hosted Ollama HTTP endpoint (zero marginal cost)

Mechanism is headless-CLI-subprocess, NOT an ANTHROPIC_BASE_URL router-proxy (which corrupts
tool calls). Security rails are enforced in code and asserted by tests:
  - NEVER emits a sandbox-bypass flag (see BYPASS_FLAGS);
  - scrubs the child env to a least-privilege WHITELIST (no sibling-provider keys, no
    GH/Slack/secret-manager tokens, no ANTHROPIC key);
  - rejects workspace-controlled CLI paths while retaining outside launcher identity;
  - defaults the codex sandbox to read-only (workspace-write only on explicit opt-in);
  - codex stdin is /dev/null (guards the >=0.120 non-TTY exec deadlock).

Design rationale: a router-proxy behind a custom ANTHROPIC_BASE_URL corrupts tool calls
(empty-string params, fake tool_use, mistranslated server tools -> infinite Read loops).
Shelling out to each vendor's own CLI keeps tool-calling native and the work off-budget.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import stat
import subprocess
import sys
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

TARGETS = frozenset({"codex", "grok", "gemma"})

# Flags that drop the sandbox / approval guardrail. This layer must NEVER emit any of these
# (the whole selling point over the community bridges that bake them in).
BYPASS_FLAGS = frozenset({
    "--dangerously-bypass-approvals-and-sandbox",
    "--dangerously-skip-permissions",
    "--skip-permissions",
    "--yolo",
    "--full-auto",
    "-y",
})

# Env keys the child NEVER needs and that would leak if inherited (denylist backstop; the
# real guard is the per-target WHITELIST in scrub_env).
_NEVER_LEAK = frozenset({
    "ANTHROPIC_API_KEY", "GH_TOKEN", "GITHUB_TOKEN", "DOPPLER_TOKEN",
    "OPENAI_API_KEY", "GEMINI_API_KEY", "GOOGLE_CLOUD_API_KEY", "AI_AZURE_API_KEY",
})

# Base env every child gets (least-privilege): enough to run, nothing sensitive.
_BASE_ENV_KEYS = ("PATH", "HOME", "USER", "LANG", "LC_ALL", "TERM")

# Per-target additional env keys the child legitimately needs.
_TARGET_ENV_KEYS = {
    "codex": (),                 # auth via ~/.codex/auth.json (HOME), no key in env
    "grok": ("XAI_API_KEY",),    # metered xAI api key
    "gemma": ("OLLAMA_HOST",),   # points at your Ollama endpoint
}

_GEMMA_MODEL_DEFAULT = "gemma4:26b"
_GEMMA_HOST_DEFAULT = "http://localhost:11434"


class DelegateError(Exception):
    """Raised on an unknown target, a missing CLI, or an invalid delegation request."""


def _workspace_root() -> Path:
    """Nearest enclosing Git workspace, or cwd for a non-Git caller."""
    cwd = Path.cwd().resolve(strict=True)
    for directory in (cwd, *cwd.parents):
        if (directory / ".git").exists():
            return directory
    return cwd


def _validate_cli(path: str) -> str:
    """Exclude workspace paths; retain the selected launcher, not its target."""
    candidate = Path(path)
    try:
        workspace = _workspace_root()
        if not candidate.is_absolute():
            raise DelegateError("CLI selection must use an absolute PATH entry")
        # Walk symlinks explicitly: checking only the final realpath misses
        # outside -> workspace -> outside chains and `link/../name` traversal.
        current = Path(candidate.anchor)
        pending = list(candidate.parts[1:])
        links = 0
        while pending:
            part = pending.pop(0)
            current = current.parent if part == ".." else current / part
            if current.is_relative_to(workspace) or current.samefile(workspace):
                raise DelegateError("refusing workspace-controlled CLI selection")
            info = current.lstat()
            if (stat.S_ISLNK(info.st_mode)
                    or getattr(current, "is_junction", lambda: False)()):
                links += 1
                if links > 40:
                    raise DelegateError("CLI symlink chain is cyclic or too deep")
                target = current.readlink()
                current = Path(target.anchor) if target.is_absolute() else current.parent
                pending = list(target.parts[1:] if target.is_absolute() else target.parts) + pending
            elif pending and not stat.S_ISDIR(info.st_mode):
                raise DelegateError("CLI path traverses a non-directory")
        if not current.is_file() or not os.access(current, os.X_OK):
            raise DelegateError("CLI selection is not an executable file")
    except (OSError, RuntimeError) as exc:
        raise DelegateError("CLI path could not be checked") from exc
    return str(candidate)


def resolve_cli(name: str) -> str:
    """Validate the first PATH hit; never fall back after an unsafe selection."""
    path = shutil.which(name)
    if not path:
        raise DelegateError(f"CLI not found on PATH: {name!r}")
    return _validate_cli(path)


def _assert_no_bypass(argv: list) -> list:
    for tok in argv:
        if tok in BYPASS_FLAGS or tok.startswith("--dangerous"):
            raise DelegateError(f"refusing to emit sandbox-bypass flag: {tok!r}")
    return argv


# Strict allow-only grammar for inherited codex .rules files. Codex evaluates them as Starlark,
# so anything a line-level parser cannot PROVE to be a plain allow rule is treated as possibly
# restrictive and refuses the delegation (fail-closed). Accepted, one rule per line:
#   prefix_rule(pattern=[<str>, ...]) / (..., decision="allow") / (..., justification=<str>)
# plus blank lines and `#` comments. Strings are plain single- or double-quoted literals.
_STR = r"""(?:"(?:[^"\\\n]|\\.)*"|'(?:[^'\\\n]|\\.)*')"""
_ALLOW_RULE_LINE = re.compile(
    r"\s*prefix_rule\(\s*pattern\s*=\s*\[\s*" + _STR + r"(?:\s*,\s*" + _STR + r")*\s*\]"
    r"(?:\s*,\s*decision\s*=\s*(?:\"allow\"|'allow'))?"
    r"(?:\s*,\s*justification\s*=\s*" + _STR + r")?"
    r"\s*\)\s*(?:#[^\n]*)?"
    r"|\s*network_rule\(\s*host\s*=\s*" + _STR + r"\s*,\s*protocol\s*=\s*" + _STR +
    r"\s*,\s*decision\s*=\s*(?:\"allow\"|'allow')"
    r"(?:\s*,\s*justification\s*=\s*" + _STR + r")?\s*\)\s*(?:#[^\n]*)?")
_COMMENT_OR_BLANK = re.compile(r"\s*(?:#[^\n]*)?")
_MAX_RULES_BYTES = 4 * 1024 * 1024   # per file; larger files fail closed


def declared_codex_home() -> str:
    """The operator-declared CODEX_HOME for delegated codex runs (DELEGATE_CODEX_HOME).

    No inspection of the launcher can prove which home it will use: a native shim can remap
    CODEX_HOME as easily as a script. So the home is always declared, never inferred: it must
    be an absolute path to an existing directory, the rules preflight scans exactly it, and
    dispatch starts codex with CODEX_HOME set to it. A launcher that overrides CODEX_HOME with
    anything else is outside this contract; declare the home it actually uses. Fail-closed."""
    home = os.environ.get("DELEGATE_CODEX_HOME", "")
    if not home or not os.path.isabs(home):
        raise DelegateError(
            "codex delegation needs DELEGATE_CODEX_HOME: the absolute path of the CODEX_HOME the "
            "codex launcher uses (for a plain codex install, the default ~/.codex). It is "
            "never inferred; set it, then retry.")
    try:
        is_dir = stat.S_ISDIR(os.stat(home).st_mode)
    except OSError as exc:
        raise DelegateError(
            f"DELEGATE_CODEX_HOME could not be inspected ({exc.__class__.__name__}); "
            "it must name an existing directory") from exc
    if not is_dir:
        raise DelegateError("DELEGATE_CODEX_HOME must name an existing directory")
    return os.path.normpath(home)


def _codex_rules_dirs(codex_home: str, cwd: str) -> list:
    """User layer (the declared CODEX_HOME) and every `.codex/rules` from cwd upward: a
    superset of the project layers codex may load when pinned to cwd with -C."""
    dirs = [Path(codex_home) / "rules"]
    start = Path(cwd).resolve()
    dirs += [d / ".codex" / "rules" for d in (start, *start.parents)]
    return dirs


def _read_regular_rules_file(path: Path):
    """Return the text of a regular, non-symlink file, or None when codex would not load the
    entry (symlink, FIFO, device, directory). Never blocks on special files; bounded size."""
    try:
        st = os.lstat(path)
    except FileNotFoundError:
        return None
    if not stat.S_ISREG(st.st_mode):
        return None   # codex skips entries whose own type is not a regular file
    fd = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0))
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            return None
        with os.fdopen(fd, "rb", closefd=True) as fh:
            fd = None
            data = fh.read(_MAX_RULES_BYTES + 1)
    finally:
        if fd is not None:
            os.close(fd)
    if len(data) > _MAX_RULES_BYTES:
        raise ValueError("too large")
    return data.decode("utf-8")


def assert_codex_rules_preservable(codex_home: str, cwd: str) -> None:
    """`--ignore-rules` drops user and project rules WHOLESALE, restrictive ones included. Refuse
    to delegate unless every inherited rules file is provably allow-only under the strict
    grammar above, so a saved denial is never silently lost. Allow rules only grant."""
    offenders = []
    for d in _codex_rules_dirs(codex_home, cwd):
        try:
            os.stat(d)   # not Path.exists(): newer Pythons report False on PermissionError
        except (FileNotFoundError, NotADirectoryError):
            continue
        except OSError as exc:
            offenders.append(f"{d} (unreadable: {exc.__class__.__name__})")
            continue
        try:
            names = sorted(os.listdir(d))
        except OSError as exc:
            offenders.append(f"{d} (unreadable: {exc.__class__.__name__})")
            continue
        for name in names:
            if not name.endswith(".rules"):
                continue
            path = d / name
            try:
                text = _read_regular_rules_file(path)
            except ValueError as exc:
                offenders.append(f"{path} ({exc})")
                continue
            except (OSError, UnicodeDecodeError) as exc:
                offenders.append(f"{path} (unreadable: {exc.__class__.__name__})")
                continue
            if text is None:
                continue
            if not all(_ALLOW_RULE_LINE.fullmatch(line) or _COMMENT_OR_BLANK.fullmatch(line)
                       for line in text.splitlines()):
                offenders.append(str(path))
    if offenders:
        raise DelegateError(
            "codex delegation runs with --ignore-rules, which drops user and project execpolicy "
            "rules; these files are not provably allow-only (one plain prefix_rule per line): "
            + ", ".join(offenders) + ". Move restrictions to managed requirements policy "
            "(kept under --ignore-rules) or remove them, then retry.")


def build_argv(target: str, task: str, *, write: bool = False, model=None, cwd=None) -> list:
    """Build the child CLI argv for a spawned target. gemma is HTTP, not argv."""
    if target not in TARGETS:
        raise DelegateError(f"unknown delegation target: {target!r} (allowed: {sorted(TARGETS)})")
    if target == "gemma":
        raise DelegateError("gemma is the local Ollama HTTP lane; use dispatch(), not build_argv()")
    if not task or not task.strip():
        raise DelegateError("empty delegation task")

    cli = resolve_cli(target)
    if target == "codex":
        sandbox = "workspace-write" if write else "read-only"
        # Explicit sandbox + approval policy after `exec` so the run never inherits the user's
        # codex config (whose defaults can be danger-full-access). workspace-write only on --write.
        # --ignore-rules: codex runs a command matched by an explicit `allow` execpolicy rule
        # OUTSIDE the sandbox, so a rule saved in an earlier interactive session would lift a
        # read-only delegation. Skip user and project .rules files; managed requirements policy
        # still applies. Fail-closed on a codex too old to know the flag (it rejects the argv).
        # -C pins codex's working root (and so its project rules layers) to the directory the
        # rules preflight scans, even if the launcher changes directory before exec.
        root = os.path.realpath(cwd or os.getcwd())
        argv = [cli, "exec", "--ignore-rules", "-C", root, "-s", sandbox,
                "-c", 'approval_policy="never"']
        if model:
            argv += ["-m", model]
        argv.append(task)
    else:  # grok
        # grok headless: -p/--single prints the reply and EXITS. A POSITIONAL prompt opens the
        # interactive TUI and hangs a non-TTY caller, so the -p flag is load-bearing.
        argv = [cli, "-p", task, "--output-format", "json"]
    return _assert_no_bypass(argv)


def scrub_env(target: str, base_env=None) -> dict:
    """Least-privilege child env built by WHITELIST (not denylist): base keys + only the
    target's own needed key. Sibling-provider keys and GH/Slack/secret-manager/Anthropic
    tokens never survive."""
    if target not in TARGETS:
        raise DelegateError(f"unknown delegation target: {target!r}")
    src = os.environ if base_env is None else base_env
    env = {}
    for k in _BASE_ENV_KEYS:
        if k in src:
            env[k] = src[k]
    for k in _TARGET_ENV_KEYS[target]:
        if k in src:
            env[k] = src[k]
    # defensive backstop: strip any never-leak key that is not explicitly needed by this target
    needed = set(_TARGET_ENV_KEYS[target])
    for k in list(env):
        if k in _NEVER_LEAK and k not in needed:
            del env[k]
    return env


def should_delegate(task: dict) -> dict:
    """Decision helper (c): recommend where a task should run. Pure function.

    task keys (all optional): off_budget(bool), bulk(bool), cheap_ok(bool),
    needs_frontier(bool), needs_grok(bool), needs_x_search(bool).
    """
    if not task.get("off_budget"):
        return {"recommend": "stay-claude",
                "reason": "not flagged off-budget; keep on the Claude orchestrator"}
    if task.get("bulk") and task.get("cheap_ok"):
        return {"recommend": "gemma",
                "reason": "bulk + cheap-ok + off-budget -> free local model via Ollama, zero marginal cost"}
    if task.get("needs_grok") or task.get("needs_x_search"):
        return {"recommend": "grok",
                "reason": "needs xAI/Grok (X-search or grok-specific) -> grok via metered XAI key"}
    return {"recommend": "codex",
            "reason": "frontier/coding off-budget -> Codex on the sanctioned ChatGPT subscription"}


def _dispatch_gemma(task: str, *, model=None, timeout: int) -> dict:
    env = scrub_env("gemma")
    host = env.get("OLLAMA_HOST", _GEMMA_HOST_DEFAULT).rstrip("/")
    payload = json.dumps({
        "model": model or _GEMMA_MODEL_DEFAULT,
        "prompt": task,
        "stream": False,
        # keep_alive:-1 so a probe does NOT evict the hot local model.
        "keep_alive": -1,
    }).encode()
    req = urllib.request.Request(f"{host}/api/generate", data=payload,
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            body = json.loads(r.read().decode())
        return {"target": "gemma", "ok": True, "exit": 0,
                "output": (body.get("response") or "").strip()[:4000],
                "off_anthropic": True, "endpoint": f"{host}/api/generate"}
    except Exception as e:  # network/host errors are an honest failure, not a crash
        return {"target": "gemma", "ok": False, "exit": None, "error": str(e),
                "off_anthropic": True, "endpoint": f"{host}/api/generate"}


def dispatch(target: str, task: str, *, write: bool = False, model=None, timeout: int = 180) -> dict:
    """Run one delegated task on a non-Anthropic target; return a structured result.
    All three targets run OFF the Anthropic budget."""
    if target not in TARGETS:
        raise DelegateError(f"unknown delegation target: {target!r}")
    if target == "gemma":
        return _dispatch_gemma(task, model=model, timeout=timeout)

    cwd = os.path.realpath(os.getcwd())
    codex_home = declared_codex_home() if target == "codex" else None
    argv = build_argv(target, task, write=write, model=model, cwd=cwd)
    env = scrub_env(target)
    if target == "codex":
        env["CODEX_HOME"] = codex_home
        assert_codex_rules_preservable(codex_home, cwd)
    # Recheck this exact launcher, without reselecting PATH, after argv/env setup.
    _validate_cli(argv[0])
    try:
        proc = subprocess.run(
            argv, env=env,
            stdin=subprocess.DEVNULL,   # codex >=0.120 deadlocks on a non-TTY pipe otherwise
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            timeout=timeout, text=True,
        )
        return {"target": target, "ok": proc.returncode == 0, "exit": proc.returncode,
                "output": (proc.stdout or "").strip()[-4000:], "off_anthropic": True,
                "argv0": argv[0]}
    except subprocess.TimeoutExpired:
        return {"target": target, "ok": False, "exit": None, "error": f"timeout after {timeout}s",
                "off_anthropic": True, "argv0": argv[0]}


def fanout(specs: list, *, max_workers: int = 4) -> list:
    """Dispatch several delegations concurrently and join. Each spec: {target, task, write?, model?}.
    An errored/timed-out lens is tagged PENDING (abstention), never silently dropped.
    NOTE: codex app-server launches serialize via the broker; grok/gemma are independent
    processes and parallelize freely."""
    def _one(spec):
        try:
            r = dispatch(spec["target"], spec["task"], write=spec.get("write", False),
                         model=spec.get("model"), timeout=spec.get("timeout", 180))
            r["state"] = "ok" if r.get("ok") else "pending"
            return r
        except Exception as e:
            return {"target": spec.get("target"), "state": "pending", "ok": False, "error": str(e)}
    with ThreadPoolExecutor(max_workers=max_workers) as ex:
        return list(ex.map(_one, specs))


def _main(argv: list) -> int:
    import argparse
    p = argparse.ArgumentParser(description="Delegate a task to a non-Anthropic model (off-budget).")
    p.add_argument("target", choices=sorted(TARGETS))
    p.add_argument("task")
    p.add_argument("--write", action="store_true", help="codex: escalate sandbox to workspace-write")
    p.add_argument("--model", default=None)
    p.add_argument("--dry-run", action="store_true", help="print the argv/plan, do not run")
    p.add_argument("--timeout", type=int, default=180)
    a = p.parse_args(argv)
    if a.dry_run:
        if a.target == "gemma":
            print(json.dumps({"target": "gemma", "http": True,
                              "model": a.model or _GEMMA_MODEL_DEFAULT}, indent=2))
        else:
            print(json.dumps({"target": a.target,
                              "argv": build_argv(a.target, a.task, write=a.write, model=a.model),
                              "env_keys": sorted(scrub_env(a.target).keys())}, indent=2))
        return 0
    res = dispatch(a.target, a.task, write=a.write, model=a.model, timeout=a.timeout)
    print(json.dumps(res, indent=2))
    return 0 if res.get("ok") else 1


if __name__ == "__main__":
    sys.exit(_main(sys.argv[1:]))
