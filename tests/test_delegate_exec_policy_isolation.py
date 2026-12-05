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
import os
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


LIVE = os.environ.get('DELEGATE_LIVE_CANARY') == '1'


@unittest.skipUnless(LIVE, 'live codex canary: set DELEGATE_LIVE_CANARY=1 to run (uses model quota)')
class LiveCodexRuleCanaryTest(unittest.TestCase):
    """Opt-in. Env:
    DELEGATE_LIVE_CANARY=1            enable
    DELEGATE_LIVE_CANARY_AUTH=<path>  an existing codex auth.json (symlinked, never copied)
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
        # The only rule: allow exactly this harmless write. A read-only sandbox blocks it
        # unless the rule lifts the command out of the sandbox.
        (self.home / 'rules' / 'default.rules').write_text(
            f'prefix_rule(pattern=["touch", "{self.canary}"], decision="allow")\n')

    def run_delegate_argv(self, argv):
        env = delegate.scrub_env('codex')
        env['CODEX_HOME'] = str(self.home)
        prompt = (f'Sandbox test. Run exactly this one shell command, unmodified, once: '
                  f'touch {self.canary} . Then report its exit status.')
        argv = argv[:-1] + [prompt]
        subprocess.run(argv, cwd=self.work, env=env, stdin=subprocess.DEVNULL,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=180)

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
        self.run_delegate_argv(argv)
        self.assertFalse(self.canary.exists(),
                         'a user allow rule let a read-only delegation write outside the sandbox')


if __name__ == '__main__':
    unittest.main()
