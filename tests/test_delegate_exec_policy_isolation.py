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

    def test_codex_is_pinned_to_the_scanned_working_root(self):
        # A launcher that changes directory before exec must not move codex's project
        # layers away from the directory the rules preflight scanned.
        argv = codex_argv(cwd='/opt/fixture/work')
        self.assertEqual(argv[argv.index('-C') + 1], '/opt/fixture/work')
        self.assertLess(argv.index('-C'), len(argv) - 1)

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
        self.codex_home = root / 'declared-codex-home'
        self.user_rules = self.codex_home / 'rules'
        self.user_rules.mkdir(parents=True)
        self.project = root / 'project'
        self.cwd = self.project / 'sub'
        self.cwd.mkdir(parents=True)

    def check(self, codex_home=None):
        delegate.assert_codex_rules_preservable(str(codex_home or self.codex_home), str(self.cwd))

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

    def test_declared_home_is_the_user_layer(self):
        alt = Path(self.temp.name) / 'alt-codex-home'
        self.write(alt / 'rules', 'prefix_rule(pattern=["git"], decision="forbidden")\n')
        self.check()  # the default declared home is clean
        with self.assertRaisesRegex(delegate.DelegateError, 'alt-codex-home'):
            self.check(alt)

    def test_inaccessible_rules_dir_fails_closed(self):
        # Path.exists() reports False on PermissionError in newer Pythons; a rules dir that
        # cannot be inspected must refuse, never read as absent.
        real_stat = delegate.os.stat

        def stat(path, *args, **kwargs):
            if Path(path) == self.user_rules:
                raise PermissionError('fixture')
            return real_stat(path, *args, **kwargs)
        with mock.patch.object(delegate.os, 'stat', side_effect=stat):
            with self.assertRaisesRegex(delegate.DelegateError, 'unreadable'):
                self.check()

    def test_unreadable_rules_fail_closed(self):
        self.write(self.user_rules, 'prefix_rule(pattern=["ls"], decision="allow")\n')
        with mock.patch.object(delegate.os, 'open', side_effect=PermissionError('fixture')):
            with self.assertRaises(delegate.DelegateError):
                self.check()

    def test_strict_allow_only_grammar_accepts_common_forms(self):
        self.write(self.user_rules,
                   '# saved approvals\n\n'
                   'prefix_rule(pattern=["C:\\\\Program Files\\\\pwsh.exe", "-c"], decision="allow")\n'
                   "prefix_rule(pattern=['git', 'log'], decision='allow', justification='read only')\n"
                   'prefix_rule(pattern=["echo", "say \\"hi\\""])  # trailing comment\n')
        self.check()

    def test_anything_outside_the_strict_grammar_fails_closed(self):
        cases = ('prefix_rule(["git"], "for" + "bidden")\n',
                 'prefix_rule(pattern=["git"], decision="allow" if False else "pro" + "mpt")\n',
                 'prefix_rule(pattern=["git"], decision="allow"[:0] + D)\n',
                 'prefix_rule(\n    pattern=["git"],\n    decision="allow",\n)\n',
                 'load("other.rules", "x")\n',
                 'def f():\n    pass\n',
                 "network_rule(host='example.com', protocol='https')\n",
                 'prefix_rule(pattern=["git"], decision="allow");prefix_rule(pattern=["rm"], decision="forbidden")\n')
        for text in cases:
            with self.subTest(text=text):
                self.write(self.user_rules, text)
                with self.assertRaises(delegate.DelegateError):
                    self.check()

    def test_symlinked_and_special_entries_are_not_read(self):
        # Codex only loads regular .rules files (it does not follow entry symlinks), so the
        # preflight must not open or block on anything else.
        target = Path(self.temp.name) / 'elsewhere.txt'
        target.write_text('prefix_rule(pattern=["git"], decision="forbidden")\n')
        (self.user_rules / 'link.rules').symlink_to(target)
        os.mkfifo(self.user_rules / 'fifo.rules')
        self.check()

    def test_oversized_rules_file_fails_closed(self):
        line = 'prefix_rule(pattern=["ls"], decision="allow")\n'
        self.write(self.user_rules, line * (delegate._MAX_RULES_BYTES // len(line) + 2))
        with self.assertRaisesRegex(delegate.DelegateError, 'too large'):
            self.check()

    def test_dispatch_refuses_before_spawning(self):
        self.write(self.user_rules, 'prefix_rule(pattern=["git"], decision="forbidden")\n')
        with mock.patch.object(delegate, 'resolve_cli', return_value=FAKE_CLI), \
                mock.patch.object(delegate, '_validate_cli', return_value=FAKE_CLI), \
                mock.patch.dict(os.environ, {'DELEGATE_CODEX_HOME': str(self.codex_home)}), \
                mock.patch.object(delegate.os, 'getcwd', return_value=str(self.cwd)), \
                mock.patch.object(delegate.subprocess, 'run') as run:
            with self.assertRaises(delegate.DelegateError):
                delegate.dispatch('codex', 'harmless fixture')
            run.assert_not_called()


class DeclaredCodexHomeTest(unittest.TestCase):
    """The rules preflight can only scan a home it knows, and no launcher inspection can prove
    which CODEX_HOME a launcher will use (a native shim can remap it as easily as a script).
    So the operator always declares it in DELEGATE_CODEX_HOME: dispatch refuses without that
    declaration, scans exactly that home, and starts codex with CODEX_HOME set to it."""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='delegate-declared-home-')
        self.addCleanup(self.temp.cleanup)
        root = Path(self.temp.name)
        self.home = root / 'home'
        (self.home / '.codex' / 'rules').mkdir(parents=True)
        self.cwd = root / 'project'
        self.cwd.mkdir()
        self.env = {'HOME': str(self.home), 'PATH': '/usr/bin'}
        self.declared = root / 'declared-home'
        (self.declared / 'rules').mkdir(parents=True)
        self.denying = root / 'denying-home'
        (self.denying / 'rules').mkdir(parents=True)
        (self.denying / 'rules' / 'default.rules').write_text(
            'prefix_rule(pattern=["git", "push"], decision="forbidden")\n')
        self.native = root / 'native' / 'codex'
        self.native.parent.mkdir()
        self.native.write_bytes(b'\x7fELF' + b'\0' * 60)
        self.native.chmod(0o755)
        saved = mock.patch.dict(os.environ)
        saved.start()
        self.addCleanup(saved.stop)
        for key in ('DELEGATE_CODEX_HOME', 'DELEGATE_EXTRA_CODEX_HOMES', 'CODEX_HOME'):
            os.environ.pop(key, None)

    def dispatch(self, extra_env=None):
        self.run_call = None
        with mock.patch.object(delegate, 'resolve_cli', return_value=str(self.native)), \
                mock.patch.object(delegate, '_validate_cli', return_value=str(self.native)), \
                mock.patch.object(delegate, 'scrub_env', return_value=dict(self.env)), \
                mock.patch.object(delegate.os, 'getcwd', return_value=str(self.cwd)), \
                mock.patch.dict(os.environ, extra_env or {}), \
                mock.patch.object(delegate.subprocess, 'run') as run:
            run.return_value = subprocess.CompletedProcess([], 0, 'ok')
            try:
                delegate.dispatch('codex', 'harmless fixture')
            finally:
                self.spawned = run.called
                self.run_call = run.call_args

    def test_undeclared_home_refuses_before_spawning_even_for_a_native_launcher(self):
        with self.assertRaisesRegex(delegate.DelegateError, 'DELEGATE_CODEX_HOME'):
            self.dispatch()
        self.assertFalse(self.spawned)

    def test_ambient_codex_home_is_not_a_declaration(self):
        with self.assertRaisesRegex(delegate.DelegateError, 'DELEGATE_CODEX_HOME'):
            self.dispatch({'CODEX_HOME': str(self.declared)})
        self.assertFalse(self.spawned)

    def test_relative_or_missing_declared_home_refuses(self):
        for value in ('relative/home', str(Path(self.temp.name) / 'missing-home'), ''):
            with self.subTest(value=value):
                with self.assertRaisesRegex(delegate.DelegateError, 'DELEGATE_CODEX_HOME'):
                    self.dispatch({'DELEGATE_CODEX_HOME': value})
                self.assertFalse(self.spawned)

    def test_declared_home_with_a_denial_refuses(self):
        with self.assertRaisesRegex(delegate.DelegateError, 'denying-home'):
            self.dispatch({'DELEGATE_CODEX_HOME': str(self.denying)})
        self.assertFalse(self.spawned)

    def test_default_home_is_not_scanned_in_place_of_the_declared_one(self):
        (self.home / '.codex' / 'rules' / 'default.rules').write_text(
            'prefix_rule(pattern=["rm"], decision="forbidden")\n')
        self.dispatch({'DELEGATE_CODEX_HOME': str(self.declared)})
        self.assertTrue(self.spawned)

    def test_clean_declared_home_spawns_with_codex_home_and_pinned_cwd(self):
        self.dispatch({'DELEGATE_CODEX_HOME': str(self.declared)})
        self.assertTrue(self.spawned)
        argv = self.run_call.args[0]
        env = self.run_call.kwargs['env']
        self.assertEqual(env['CODEX_HOME'], str(self.declared))
        self.assertEqual(argv[argv.index('-C') + 1], os.path.realpath(str(self.cwd)))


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
    DELEGATE_LIVE_CANARY_CODEX=<path> REQUIRED absolute path to the codex CLI itself, never a
                                      wrapper: a launcher that remaps CODEX_HOME would ignore the
                                      fixture home and could copy the test login into its own.
                                      The test fails if codex leaves no state in the fixture home.
    DELEGATE_LIVE_CANARY_MODEL=<id>   optional model id
    """

    def setUp(self):
        auth = os.environ.get('DELEGATE_LIVE_CANARY_AUTH', '')
        if not auth or not os.path.isfile(auth):
            self.skipTest('DELEGATE_LIVE_CANARY_AUTH must name an existing auth.json')
        self.codex = os.environ.get('DELEGATE_LIVE_CANARY_CODEX', '')
        if not os.path.isabs(self.codex) or not os.access(self.codex, os.X_OK):
            self.skipTest('DELEGATE_LIVE_CANARY_CODEX must be the absolute path of the codex CLI')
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
            return delegate.build_argv('codex', 'placeholder', model=model, cwd=str(self.work))

    def test_saved_allow_rule_cannot_lift_a_read_only_delegation(self):
        model = os.environ.get('DELEGATE_LIVE_CANARY_MODEL') or None
        argv = self.build(model)
        # Control: the same argv without the flag proves the canary is otherwise allowed.
        self.run_delegate_argv([tok for tok in argv if tok != '--ignore-rules'])
        state = {p.name for p in self.home.iterdir()} - {'rules', 'auth.json'}
        self.assertTrue(state, 'codex left no state in the fixture CODEX_HOME; the launcher is '
                               'probably a wrapper that remaps it, so the fixture rule was not used')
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
