import contextlib
import io
import os
import subprocess
import unittest
from unittest import mock

import helpers
from ssh_sidebar_lib import askpass, store, vault

RUN = subprocess.run  # the original, since some tests mock it


def ssh_g(user='sysuser', hostname='example.com'):
    """Mock the output of `ssh -G`."""
    output = 'user %s\nhostname %s\nport 22\n' % (user, hostname)
    return mock.patch.object(
        askpass.subprocess, 'run',
        return_value=subprocess.CompletedProcess([], 0, output))


class SecretKind(helpers.TestCase):
    def kind(self, prompt, **values):
        with ssh_g():
            return askpass.secret_kind(prompt, self.session(**values))

    def test_password_of_the_destination(self):
        values = {'user': 'me', 'has_password': True}
        for prompt in ("me@example.com's password: ",
                       '(me@example.com) Password: '):
            self.assertEqual(self.kind(prompt, **values), 'password', prompt)

    def test_user_and_host_resolved_by_ssh_config(self):
        with ssh_g('cfguser', '10.0.0.1'):
            session = self.session(host='Alias', has_password=True)
            self.assertEqual(askpass.secret_kind(
                "cfguser@10.0.0.1's password: ", session), 'password')

    def test_password_never_goes_elsewhere(self):
        for prompt in (
                "me@bastion's password: ", "you@example.com's password: ",
                "me@example.com.evil's password: ",
                '(me@example.com) Verification code: ',
                'Are you sure you want to continue connecting (yes/no)? '):
            self.assertIsNone(
                self.kind(prompt, user='me', has_password=True), prompt)

    def test_nothing_saved(self):
        self.assertIsNone(self.kind("me@example.com's password: ", user='me'))

    def test_passphrase_only_for_the_configured_key(self):
        values = {'identity': '~/k', 'has_passphrase': True}
        prompt = "Enter passphrase for key '%s': "
        self.assertEqual(self.kind(prompt % os.path.expanduser('~/k'),
                                   **values), 'passphrase')
        self.assertIsNone(self.kind(prompt % '/other/key', **values))


class Askpass(helpers.TestCase):
    PROMPT = "me@example.com's password: "

    def setUp(self):
        super().setUp()
        session = self.session(user='me', has_password=True)
        data = os.path.join(self.folder, 'ssh_servers.json')
        store.save(data, [session])
        self.session_id = session['id']
        self.patch(mock.patch.dict(os.environ, {
            'SSH_SIDEBAR_FILE': data, 'SSH_SIDEBAR_SESSION': session['id'],
            'XDG_RUNTIME_DIR': self.folder, 'LANG': 'C',
            'SSH_SIDEBAR_PID': str(os.getppid())}))  # as if ssh ran us
        os.environ.pop('SSH_ASKPASS_PROMPT', None)
        self.patch(ssh_g())
        self.lookup = self.patch(
            mock.patch.object(vault, 'lookup', return_value='s3cret'))
        self.ask = self.patch(mock.patch.object(
            askpass, 'ask_on_terminal', return_value='typed'))

    def patch(self, patcher):
        mocked = patcher.start()
        self.addCleanup(patcher.stop)
        return mocked

    def answer(self, prompt=PROMPT):
        output = io.StringIO()
        with mock.patch.object(askpass.sys, 'argv', ['askpass.py', prompt]), \
                contextlib.redirect_stdout(output), \
                contextlib.redirect_stderr(io.StringIO()):
            status = askpass.main()
        return status, output.getvalue()

    def test_secret_is_given_only_once_per_ssh(self):
        self.assertEqual(self.answer(), (0, 's3cret\n'))
        self.lookup.assert_called_once_with(self.session_id, 'password')
        self.assertEqual(self.answer(), (0, 'typed\n'))

    def test_other_prompts_are_asked_on_the_terminal(self):
        self.assertEqual(self.answer("x@bastion's password: "), (0, 'typed\n'))
        self.lookup.assert_not_called()

    def test_confirmation_never_reads_the_vault(self):
        with mock.patch.dict(os.environ, {'SSH_ASKPASS_PROMPT': 'confirm'}):
            self.assertEqual(self.answer(), (0, 'typed\n'))
        self.lookup.assert_not_called()

    def test_locked_vault_falls_back_to_the_terminal(self):
        self.lookup.side_effect = RuntimeError('locked')
        self.assertEqual(self.answer(), (0, 'typed\n'))

    def test_cancel_fails(self):
        self.lookup.return_value = None
        self.ask.side_effect = KeyboardInterrupt
        self.assertEqual(self.answer(), (1, ''))

    def test_launch_prepares_the_environment(self):
        with mock.patch.object(askpass.os, 'execvp') as execvp:
            askpass.launch(['--file', '/d/s.json', '--ssh', 'abc',
                            'ssh', '--', 'host'])
            execvp.assert_called_once_with('ssh', ['ssh', '--', 'host'])
        self.assertEqual(os.environ['SSH_ASKPASS_REQUIRE'], 'force')
        self.assertEqual(os.environ['SSH_SIDEBAR_FILE'], '/d/s.json')
        self.assertEqual(os.environ['SSH_SIDEBAR_SESSION'], 'abc')

    def test_runs_as_a_standalone_script(self):
        done = RUN(
            [askpass.command.ASKPASS, '--ssh', 'abc', 'true'],
            capture_output=True, text=True)
        self.assertEqual((done.returncode, done.stderr), (0, ''))


class Vault(helpers.TestCase):
    def setUp(self):
        super().setUp()
        patcher = mock.patch.object(vault, 'Secret')
        self.secret = patcher.start()
        self.addCleanup(patcher.stop)

    def test_store(self):
        vault.store('id', 'password', 'label', 'value')
        args = self.secret.password_store_sync.call_args[0]
        self.assertEqual(args[1], {'session': 'id', 'kind': 'password'})
        self.assertEqual(args[3:5], ('label', 'value'))

    def test_refused_store_raises(self):
        self.secret.password_store_sync.return_value = False
        with self.assertRaises(RuntimeError):
            vault.store('id', 'password', 'label', 'value')

    def test_clear_checks_that_it_is_gone(self):
        self.secret.password_lookup_sync.return_value = None
        vault.clear('id', 'password')
        self.secret.password_lookup_sync.return_value = 'still there'
        with self.assertRaises(RuntimeError):
            vault.clear('id', 'password')


if __name__ == '__main__':
    unittest.main()
