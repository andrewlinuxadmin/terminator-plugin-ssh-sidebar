"""The command line interface."""

import io
import os
import subprocess
import sys
import unittest
from unittest import mock

import helpers
from ssh_sidebar_lib import store, vault

cli = helpers.load_cli()

RUN = subprocess.run


class Cli(helpers.TestCase):
    def setUp(self):
        super().setUp()
        self.file = os.path.join(self.folder, 'ssh_servers.json')
        self.stored = mock.patch.object(vault, 'store').start()
        self.cleared = mock.patch.object(vault, 'clear').start()
        self.addCleanup(mock.patch.stopall)

    def run_cli(self, *args, stdin=''):
        out, err = io.StringIO(), io.StringIO()
        with mock.patch('sys.stdout', out), mock.patch('sys.stderr', err), \
                mock.patch('sys.stdin', io.StringIO(stdin)):
            try:
                code = cli.main(['--file', self.file, *args])
            except SystemExit as ex:  # argparse
                code = ex.code
        return code, out.getvalue(), err.getvalue()

    def test_add_every_option(self):
        code, out, _ = self.run_cli(
            'add', 'web', 'me@host', '-p', '22', '-i', '/k', '-Y', '-A', '-C',
            '-v', '-J', 'b', '-L', '1:a:1', '-L', '2:a:2', '-R', '3:a:3',
            '-D', '1080', '-o', 'Compression=yes', '--keepalive', '30',
            '--remote-command', 'top', '--extra-args=-4')
        self.assertEqual(code, 0)
        self.assertIn('added', out)
        session = store.load(self.file)[0]
        del session['id']
        expected = dict(
            store.DEFAULTS, name='web', host='host', user='me', port='22',
            identity='/k', x11='Y', agent=True, compress=True, verbose=True,
            jump='b', local_forwards='1:a:1 2:a:2', remote_forwards='3:a:3',
            dynamic_forwards='1080', options=['Compression=yes'], keepalive='30',
            remote_command='top', extra_args='-4')
        del expected['id']
        self.assertEqual(session, expected)
        self.stored.assert_not_called()

    def test_password_from_stdin_goes_to_the_keyring_only(self):
        code, *_ = self.run_cli('add', 'a', 'h', '--password-stdin',
                                stdin='s3cret\n')
        self.assertEqual(code, 0)
        self.assertEqual(self.stored.call_args[0][1::2], ('password', 's3cret'))
        self.assertTrue(store.load(self.file)[0]['has_password'])
        with open(self.file) as handle:
            self.assertNotIn('s3cret', handle.read())

    def test_typed_password_and_passphrase(self):
        with mock.patch.object(cli.getpass, 'getpass', side_effect=['p', 'k']):
            self.run_cli('add', 'a', 'h', '--ask-password',
                         '--ask-passphrase')
        self.assertEqual([c[0][3] for c in self.stored.call_args_list],
                         ['p', 'k'])

    def test_invalid_data_saves_nothing(self):
        for args in (('add', ' ', 'h'), ('add', 'a', 'me@', '-p', '1'),
                     ('add', 'a', 'h', '-p', 'x'),
                     ('add', 'a', 'me@h', '-u', 'you'),
                     ('add', 'a', 'h', '-o', 'bad'),
                     ('add', 'a', 'h', '--extra-args="'),
                     ('add', 'a', 'h', '-X', '-Y'), ('add', 'a')):
            with self.subTest(args):
                self.assertNotEqual(self.run_cli(*args)[0], 0)
        code, *_ = self.run_cli('add', 'a', 'h', '--password-stdin')
        self.assertEqual(code, 1)
        self.assertEqual(store.load(self.file), [])
        self.stored.assert_not_called()

    def test_duplicate_name_is_refused_before_the_keyring(self):
        self.run_cli('add', 'Web', 'h')
        code, _, err = self.run_cli('add', ' web', 'x', '--password-stdin',
                                    stdin='p\n')
        self.assertEqual((code, len(store.load(self.file))), (1, 1))
        self.assertIn('already exists', err)
        self.stored.assert_not_called()

    def test_broken_file_is_copied_before_being_rewritten(self):
        with open(self.file, 'w') as handle:
            handle.write('{')
        self.assertEqual(self.run_cli('add', 'a', 'h')[0], 0)
        copy = [n for n in os.listdir(self.folder) if '.broken-' in n]
        with open(os.path.join(self.folder, copy[0])) as handle:
            self.assertEqual(handle.read(), '{')

    def test_list_warns_about_ignored_entries(self):
        with open(self.file, 'w') as handle:
            handle.write('[{"name": "a", "host": "h"}, {"name": "b"}]')
        code, out, err = self.run_cli('list')
        self.assertEqual((code, out), (0, 'a\th\n'))
        self.assertIn('1 invalid entries ignored', err)

    def test_write_failure_removes_the_stored_secret(self):
        with mock.patch.object(store, 'save', side_effect=OSError('full')):
            code, _, err = self.run_cli('add', 'a', 'h', '--password-stdin',
                                        stdin='p\n')
        self.assertEqual(code, 1)
        self.assertIn('full', err)
        self.cleared.assert_called_once()

    def test_list(self):
        self.run_cli('add', 'b', 'h')
        self.run_cli('add', 'A', 'u@h', '-p', '2')
        self.assertEqual(self.run_cli('list')[1], 'A\tu@h:2\nb\th\n')

    def test_default_file_is_in_the_terminator_folder(self):
        with mock.patch.dict(os.environ, {'XDG_CONFIG_HOME': '/c'}):
            self.assertEqual(cli.default_file(),
                             '/c/terminator/ssh_servers.json')

    def test_runs_as_a_script(self):
        done = RUN([sys.executable, '-B', cli.__file__, '--file', self.file,
                    'add', 'a', 'h'], capture_output=True, text=True,
                   cwd=self.folder)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertTrue(os.access(cli.__file__, os.X_OK))


if __name__ == '__main__':
    unittest.main()
