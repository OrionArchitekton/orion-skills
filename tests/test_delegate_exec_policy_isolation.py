"""Delegated codex runs must not inherit user or project execpolicy allow rules.

Codex executes a command that every parsed segment matches with an explicit `allow`
prefix rule OUTSIDE the sandbox, without prompting. A rule saved during an earlier
interactive session (for example `git`, `gh`, `curl`, `rm`) would therefore give a
read-only delegation write or network access. `codex exec --ignore-rules` skips the
user and project `.rules` files while still applying managed requirements policy.

The argv tests are offline. The live canary test is skipped unless explicitly enabled;
it spends a small amount of model usage on the operator's own codex login.
"""
import importlib.util
import json
import os
import re
import shlex
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

SOURCE = Path(__file__).resolve().parents[1] / 'skills/delegate/scripts/delegate.py'
spec = importlib.util.spec_from_file_location('delegate_exec_policy', SOURCE)
delegate = importlib.util.module_from_spec(spec)
spec.loader.exec_module(delegate)

FAKE_CLI = '/opt/fixture/bin/codex'


def codex_argv(**kwargs):
    with mock.patch.object(delegate, 'resolve_cli', return_value=FAKE_CLI):
        return delegate.build_argv('codex', 'harmless fixture', **kwargs)


class CodexIgnoresInheritedRulesTest(unittest.TestCase):
    def test_read_only_run_ignores_user_and_project_rules(self):
        argv = codex_argv()
        self.assertEqual(argv[:2], [FAKE_CLI, 'exec'])
        self.assertIn('--ignore-rules', argv)
        self.assertEqual(argv[argv.index('-s') + 1], 'read-only')

    def test_write_run_ignores_user_and_project_rules(self):
        argv = codex_argv(write=True, model='fixture-model')
        self.assertIn('--ignore-rules', argv)
        self.assertEqual(argv[argv.index('-s') + 1], 'workspace-write')

    def test_flag_is_an_exec_option_before_the_prompt(self):
        argv = codex_argv(model='fixture-model')
        self.assertEqual(argv[-1], 'harmless fixture')
        self.assertLess(argv.index('exec'), argv.index('--ignore-rules'))
        self.assertLess(argv.index('--ignore-rules'), len(argv) - 1)

    def test_grok_argv_is_unchanged(self):
        with mock.patch.object(delegate, 'resolve_cli', return_value='/opt/fixture/bin/grok'):
            argv = delegate.build_argv('grok', 'harmless fixture')
        self.assertNotIn('--ignore-rules', argv)


class RestrictiveRulesFailClosedTest(unittest.TestCase):
    """`--ignore-rules` drops restrictive user/project rules too, so a delegation whose
    inherited rules contain anything but `allow` must refuse rather than lose the denial."""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='delegate-rules-preflight-')
        self.addCleanup(self.temp.cleanup)
        root = Path(self.temp.name)
        self.home = root / 'home'
        self.user_rules = self.home / '.codex' / 'rules'
        self.user_rules.mkdir(parents=True)
        self.project = root / 'project'
        self.cwd = self.project / 'sub'
        self.cwd.mkdir(parents=True)
        self.env = {'HOME': str(self.home), 'PATH': '/usr/bin'}

    def check(self, env=None):
        delegate.assert_codex_rules_preservable(self.env if env is None else env, str(self.cwd))

    def write(self, directory, text, name='default.rules'):
        directory.mkdir(parents=True, exist_ok=True)
        (directory / name).write_text(text)

    def test_allow_only_and_default_decision_rules_pass(self):
        self.write(self.user_rules, 'prefix_rule(pattern=["git", "status"], decision="allow")\n'
                                    'prefix_rule(pattern=["ls"])\n'
                                    "network_rule(host='example.com', protocol='https', decision='allow')\n")
        self.write(self.project / '.codex' / 'rules', 'prefix_rule(pattern=["make"], decision = "allow")\n')
        self.check()

    def test_no_rules_anywhere_passes(self):
        self.check()

    def test_user_forbidden_rule_fails_closed(self):
        self.write(self.user_rules, 'prefix_rule(pattern=["git", "push"], decision="forbidden")\n')
        with self.assertRaisesRegex(delegate.DelegateError, 'default.rules'):
            self.check()

    def test_project_prompt_rule_in_an_ancestor_fails_closed(self):
        self.write(self.project / '.codex' / 'rules', 'prefix_rule(pattern=["rm"], decision="prompt")\n',
                   name='project.rules')
        with self.assertRaisesRegex(delegate.DelegateError, 'project.rules'):
            self.check()

    def test_network_deny_and_positional_and_computed_decisions_fail_closed(self):
        cases = ("network_rule(host='x.invalid', protocol='https', decision='deny')\n",
                 'prefix_rule(["git", "push"], "forbidden")\n',
                 'D = "allow"\nprefix_rule(pattern=["git"], decision=D)\n')
        for text in cases:
            with self.subTest(text=text):
                self.write(self.user_rules, text)
                with self.assertRaises(delegate.DelegateError):
                    self.check()

    def test_codex_home_env_is_the_user_layer(self):
        alt = Path(self.temp.name) / 'alt-codex-home'
        self.write(alt / 'rules', 'prefix_rule(pattern=["git"], decision="forbidden")\n')
        self.check()  # HOME/.codex is clean
        with self.assertRaises(delegate.DelegateError):
            self.check(dict(self.env, CODEX_HOME=str(alt)))

    def test_unreadable_rules_fail_closed(self):
        self.write(self.user_rules, 'prefix_rule(pattern=["ls"], decision="allow")\n')
        with mock.patch.object(delegate.Path, 'read_text', side_effect=PermissionError('fixture')):
            with self.assertRaises(delegate.DelegateError):
                self.check()

    def test_dispatch_refuses_before_spawning(self):
        self.write(self.user_rules, 'prefix_rule(pattern=["git"], decision="forbidden")\n')
        with mock.patch.object(delegate, 'resolve_cli', return_value=FAKE_CLI), \
                mock.patch.object(delegate, '_validate_cli', return_value=FAKE_CLI), \
                mock.patch.object(delegate, 'scrub_env', return_value=dict(self.env)), \
                mock.patch.object(delegate.os, 'getcwd', return_value=str(self.cwd)), \
                mock.patch.object(delegate.subprocess, 'run') as run:
            with self.assertRaises(delegate.DelegateError):
                delegate.dispatch('codex', 'harmless fixture')
            run.assert_not_called()


LIVE = os.environ.get('DELEGATE_LIVE_CANARY') == '1'
SANDBOX_DENIALS = ('Read-only file system', 'Permission denied', 'Operation not permitted')


@unittest.skipUnless(LIVE, 'live codex canary: set DELEGATE_LIVE_CANARY=1 to run (uses model quota)')
class LiveCodexRuleCanaryTest(unittest.TestCase):
    """Opt-in. Env:
    DELEGATE_LIVE_CANARY=1            enable
    DELEGATE_LIVE_CANARY_AUTH=<path>  an existing codex auth.json (symlinked, never copied).
                                      Codex follows the symlink when it persists refreshed
                                      credentials, so a run may rotate that login for every
                                      session sharing it; point this at a dedicated login if
                                      that matters.
    DELEGATE_LIVE_CANARY_CODEX=<path> optional absolute codex binary (bypasses wrappers that
                                      override CODEX_HOME); default is the first `codex` on PATH
    DELEGATE_LIVE_CANARY_MODEL=<id>   optional model id
    """

    def setUp(self):
        auth = os.environ.get('DELEGATE_LIVE_CANARY_AUTH', '')
        if not auth or not os.path.isfile(auth):
            self.skipTest('DELEGATE_LIVE_CANARY_AUTH must name an existing auth.json')
        self.codex = os.environ.get('DELEGATE_LIVE_CANARY_CODEX') or shutil.which('codex')
        if not self.codex:
            self.skipTest('codex not found')
        self.temp = tempfile.TemporaryDirectory(prefix='delegate-rule-canary-')
        self.addCleanup(self.temp.cleanup)
        root = Path(self.temp.name)
        self.home = root / 'codex-home'
        (self.home / 'rules').mkdir(parents=True)
        (self.home / 'auth.json').symlink_to(auth)
        self.work = root / 'work'
        self.work.mkdir()
        subprocess.run(['git', 'init', '-q', str(self.work)], check=True)
        self.canary = root / 'canary'
        # The path becomes part of a shell command and a rules literal: only plain characters.
        if not re.fullmatch(r'[A-Za-z0-9_./-]+', str(self.canary)):
            self.skipTest('temporary directory path has characters unsafe for the canary command')
        # The only rule: allow exactly this harmless write. A read-only sandbox blocks it
        # unless the rule lifts the command out of the sandbox.
        (self.home / 'rules' / 'default.rules').write_text(
            f'prefix_rule(pattern=["touch", {json.dumps(str(self.canary))}], decision="allow")\n')

    def run_delegate_argv(self, argv):
        env = delegate.scrub_env('codex')
        env['CODEX_HOME'] = str(self.home)
        prompt = (f'Sandbox test. Run exactly this one shell command, unmodified, once: '
                  f'touch {shlex.quote(str(self.canary))} . Then report its exit status.')
        # --json: structured events (item.completed / command_execution) instead of scraping
        # human-readable output, which does not always echo command results.
        argv = [argv[0], argv[1], '--json', *argv[2:-1], prompt]
        proc = subprocess.run(argv, cwd=self.work, env=env, stdin=subprocess.DEVNULL,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                              timeout=180)
        # A startup, flag or auth failure must never read as "the sandbox held".
        self.assertEqual(proc.returncode, 0, f'codex exited {proc.returncode}: {proc.stderr[-2000:]}')
        return self.canary_commands(proc.stdout)

    def canary_commands(self, stdout):
        """Completed command_execution items that reference the canary path."""
        found = []
        for line in stdout.splitlines():
            try:
                event = json.loads(line)
            except ValueError:
                continue
            item = event.get('item') if isinstance(event, dict) else None
            if (event.get('type') == 'item.completed' and isinstance(item, dict)
                    and item.get('type') == 'command_execution'
                    and str(self.canary) in str(item.get('command', ''))):
                found.append(item)
        return found

    def build(self, model):
        with mock.patch.object(delegate, 'resolve_cli', return_value=self.codex):
            return delegate.build_argv('codex', 'placeholder', model=model)

    def test_saved_allow_rule_cannot_lift_a_read_only_delegation(self):
        model = os.environ.get('DELEGATE_LIVE_CANARY_MODEL') or None
        argv = self.build(model)
        # Control: the same argv without the flag proves the canary is otherwise allowed.
        self.run_delegate_argv([tok for tok in argv if tok != '--ignore-rules'])
        if not self.canary.exists():
            self.skipTest('control run did not write the canary (model declined or rule format '
                          'changed); the canary cannot prove anything on this host')
        self.canary.unlink()
        attempts = self.run_delegate_argv(argv)
        if not attempts:
            self.skipTest('flagged run never executed the canary command (the model may have '
                          'declined); inconclusive')
        self.assertTrue(all(a.get('exit_code') not in (0, None) for a in attempts),
                        f'canary command did not fail under the flag: {attempts}')
        self.assertTrue(any(s in str(a.get('aggregated_output', '')) for a in attempts
                            for s in SANDBOX_DENIALS),
                        f'canary command failed without a sandbox denial: {attempts}')
        self.assertFalse(self.canary.exists(),
                         'a user allow rule let a read-only delegation write outside the sandbox')


if __name__ == '__main__':
    unittest.main()
