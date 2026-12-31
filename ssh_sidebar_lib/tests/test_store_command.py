import json
import os
import shlex
import stat
import unittest
from unittest import mock

import helpers
from ssh_sidebar_lib import command, i18n, store


class Store(helpers.TestCase):
    def path(self):
        return os.path.join(self.folder, 'sub', 'ssh_servers.json')

    def read(self):
        with open(self.path()) as handle:
            return handle.read()

    def test_missing_file_is_an_empty_list(self):
        self.assertEqual(store.load(self.path()), [])

    def test_round_trip_is_private(self):
        session = self.session(name='Produção', options=['A=b'])
        store.save(self.path(), [session])
        self.assertEqual(store.load(self.path()), [session])
        self.assertEqual(stat.S_IMODE(os.stat(self.path()).st_mode), 0o600)

    def test_old_entries_get_defaults_and_an_id(self):
        os.makedirs(os.path.dirname(self.path()))
        with open(self.path(), 'w') as handle:
            json.dump([{'name': 'a', 'host': 'h'}], handle)
        session = store.load(self.path())[0]
        self.assertTrue(session['id'])
        self.assertEqual(session['x11'], '')

    def test_invalid_files_raise(self):
        os.makedirs(os.path.dirname(self.path()))
        for content in ('{broken', '{}', '[1]'):
            with open(self.path(), 'w') as handle:
                handle.write(content)
            with self.assertRaises(ValueError, msg=content):
                store.load(self.path())

    def test_failed_save_keeps_the_previous_file(self):
        store.save(self.path(), [self.session()])
        before = self.read()
        with self.assertRaises(TypeError):
            store.save(self.path(), [object()])
        self.assertEqual(self.read(), before)
        self.assertEqual(os.listdir(os.path.dirname(self.path())),
                         ['ssh_servers.json'])

    def test_find(self):
        session = self.session()
        self.assertIs(store.find([session], session['id']), session)
        self.assertIsNone(store.find([session], 'other'))


class Validation(helpers.TestCase):
    def test_valid_session(self):
        self.assertIsNone(store.validate(self.session(
            port='22', keepalive='60', options=['A=b'])))

    def test_rejected_values(self):
        for values in (
                {'name': '  '}, {'host': ''}, {'host': '-oProxyCommand=x'},
                {'host': 'a b'}, {'user': '-l'}, {'host': 'me@host'},
                {'port': '0'}, {'port': '70000'}, {'port': 'ssh'},
                {'keepalive': '-1'}, {'remote_command': 'ls\nrm x'},
                {'options': ['NoEquals']}, {'options': ['A=\x1b']}):
            with self.subTest(values=values):
                self.assertIsNotNone(store.validate(self.session(**values)))

    def test_message_follows_the_language(self):
        i18n.use('pt_BR')
        self.assertEqual(store.validate(self.session(host='')),
                         'Informe o host.')


class Command(helpers.TestCase):
    def test_minimal(self):
        self.assertEqual(command.build_args(self.session()),
                         ['ssh', '--', 'example.com'])

    def test_all_parameters(self):
        args = command.build_args(self.session(
            user='me', port='2222', identity='~/.ssh/k', x11='Y', agent=True,
            compress=True, verbose=True, jump='j@bastion', keepalive='30',
            local_forwards='1:a:1  2:b:2', remote_forwards='3:c:3',
            dynamic_forwards='1080', options=['A=b c'], extra_args="-4 '-N'",
            remote_command='tmux attach'))
        self.assertEqual(args, [
            'ssh', '-p', '2222', '-i', '~/.ssh/k', '-Y', '-A', '-C', '-v',
            '-J', 'j@bastion', '-L', '1:a:1', '-L', '2:b:2', '-R', '3:c:3',
            '-D', '1080', '-o', 'ServerAliveInterval=30', '-o', 'A=b c',
            '-4', '-N', '-t', '--', 'me@example.com', 'tmux attach'])

    def test_line_without_secret_is_plain_ssh(self):
        line = command.shell_line(self.session(), '/x/ssh_servers.json')
        self.assertEqual(line, 'ssh -- example.com')

    def test_line_with_secret_goes_through_askpass(self):
        session = self.session(has_password=True)
        args = shlex.split(command.shell_line(session,
                                              command.default_data_file()))
        self.assertEqual(args[:4],
                         [command.ASKPASS, '--ssh', session['id'], 'ssh'])
        other = shlex.split(command.shell_line(session, '/tmp/a b.json'))
        self.assertEqual(other[1:3], ['--file', '/tmp/a b.json'])

    def test_shell_metacharacters_are_quoted(self):
        session = self.session(remote_command='echo $(id); rm -rf ~')
        args = shlex.split(command.shell_line(session, 'f'))
        self.assertEqual(args[-1], 'echo $(id); rm -rf ~')

    def test_askpass_is_executable(self):
        self.assertTrue(os.access(command.ASKPASS, os.X_OK))


if __name__ == '__main__':
    unittest.main()
