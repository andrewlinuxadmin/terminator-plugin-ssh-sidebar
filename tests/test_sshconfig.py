"""Import from an OpenSSH configuration; the real ssh reads temporary files."""

import os
import shutil
import unittest
from unittest import mock

import helpers
from helpers import GtkTestCase, texts, walk
from ssh_sidebar_lib import sshconfig, store

if helpers.has_display():
    from gi.repository import Gtk

    from ssh_sidebar_lib import vault
    from ssh_sidebar_lib.ui import sshconfig_ui, transfer_ui

CONFIG = """
# comment
Host *.opentlc.com
        StrictHostKeyChecking no
        UserKnownHostsFile /dev/nul
Host web www.example.com
    HostName web.example.com
    User deploy
    Port 2222
Host=db # trailing comment
    HostName=10.0.0.5
Host jump?
    User x
Host !secret *
    ServerAliveInterval 30
Host github.com
    IdentityFile ~/.ssh/k
Host work-git
    HostName ssh.github.com
Host repo
    HostName git.example.com
    User git
Host tunnel
    SessionType none
    LocalForward 1 a:1
Host notty
    RequestTTY no
Host backup
    RemoteCommand /usr/bin/backup
Host tmux
    RemoteCommand tmux attach
    RequestTTY yes
Host -oProxyCommand=x
    User y
Match host nothing
    User z
"""


@unittest.skipUnless(shutil.which('ssh'), 'needs ssh')
class Scan(helpers.TestCase):
    def write(self, text, name='config'):
        path = os.path.join(self.folder, name)
        with open(path, 'w') as handle:
            handle.write(text)
        return path

    def test_keeps_only_what_makes_sense(self):
        hosts, left_out = sshconfig.scan(self.write(CONFIG))
        self.assertEqual([h[0] for h in hosts], ['web', 'db', 'tmux'])
        self.assertEqual(hosts[0][1], 'deploy@web.example.com:2222')
        self.assertTrue(hosts[1][1].endswith('@10.0.0.5'))
        self.assertEqual(dict(left_out), {
            '*.opentlc.com': 'pattern', 'jump?': 'pattern',
            '!secret *': 'pattern', 'github.com': 'git', 'work-git': 'git',
            'repo': 'git', 'tunnel': 'no_shell', 'notty': 'no_shell',
            'backup': 'no_shell', '-oProxyCommand=x': 'invalid'})

    def test_follows_include_without_looping(self):
        main = self.write('')
        other = self.write('Host inc\n  HostName h\nInclude %s\n' % main,
                           'other')
        self.write('Include %s /does/not/exist\nHost a\n' % other)
        self.assertEqual(sshconfig.aliases(main)[0], ['inc', 'a'])

    def test_bad_lines_and_repeated_hosts(self):
        path = self.write('Host a\nHost "unclosed\nHost a b\nHost\n\xff\n')
        self.assertEqual(sshconfig.aliases(path), (['a'], ['']))

    def test_missing_file(self):
        with self.assertRaises(OSError):
            sshconfig.scan(os.path.join(self.folder, 'none'))

    def test_hosts_already_in_the_sidebar(self):
        hosts = [('a', 'u@h'), ('b', 'u@i:2'), ('c', 'u@j'), ('d', 'u@k')]
        sessions = [self.session(name='A', host='x'),
                    self.session(name='n', user='u', host='i', port='2'),
                    self.session(name='m', host='c')]
        self.assertEqual(sshconfig.registered(hosts, sessions),
                         {'a', 'b', 'c'})

    def test_sessions_connect_by_alias(self):
        session, secrets = sshconfig.items(['web'])[0]
        self.assertEqual((session['name'], session['host'], session['user'],
                          session['port'], secrets), ('web', 'web', '', '', {}))
        self.assertIsNone(store.validate(session))


@helpers.needs_display
class Window(GtkTestCase):
    def setUp(self):
        super().setUp()
        self.data = os.path.join(self.folder, 's.json')
        self.patch(sshconfig_ui, 'data_file', return_value=self.data)
        self.patch(sshconfig_ui, 'refresh_all')
        self.patch(vault, 'clear')
        self.scan = self.patch(sshconfig, 'scan', return_value=(
            [('a', 'u@h'), ('b', 'u@i')], [('*.x', 'pattern')]))
        self.message = mock.Mock()
        self.errors = self.patch(sshconfig_ui, 'show_error')

    def run_import(self, response=None, untick=(), tick=()):
        shown = []

        def run(dialog):
            for widget in walk(dialog):
                if isinstance(widget, Gtk.CheckButton):
                    alias = widget.get_label().split()[0]
                    if alias in untick or alias in tick:
                        widget.set_active(alias in tick)
            shown.extend(texts(dialog))
            return response or Gtk.ResponseType.OK

        with mock.patch.object(Gtk.Dialog, 'run', run):
            sshconfig_ui.import_ssh_config(
                None, transfer_ui._conflict_resolver, self.message)
        return shown

    def names(self):
        return [s['name'] for s in store.load(self.data)]

    def test_imports_the_ticked_hosts(self):
        shown = self.run_import(untick=('b',))
        self.assertEqual(self.names(), ['a'])
        self.assertIn('*.x: pattern, not a host', shown)
        self.assertIn('Added: 1', self.message.call_args[0][2])

    def test_cancel_or_nothing_ticked(self):
        self.run_import(Gtk.ResponseType.CANCEL)
        self.run_import(untick=('a', 'b'))
        self.assertEqual(self.names(), [])
        self.message.assert_not_called()

    def test_existing_name_asks(self):
        store.save(self.data, [self.session(name='A', host='old')])
        with mock.patch.object(transfer_ui, '_message',
                               return_value=transfer_ui.IGNORE) as ask:
            self.run_import(tick=('a',))
        ask.assert_called_once()
        self.assertEqual(store.load(self.data)[0]['host'], 'old')
        self.assertEqual(self.names(), ['A', 'b'])

    def test_registered_hosts_start_unticked(self):
        store.save(self.data, [self.session(name='other', user='u', host='i')])
        shown = self.run_import()
        self.assertEqual(self.names(), ['other', 'a'])  # b is that server
        del shown

    def test_no_hosts_or_unreadable_file(self):
        self.scan.return_value = ([], [])
        self.run_import()
        self.assertIn('No host', self.message.call_args[0][2])
        self.scan.side_effect = PermissionError('denied')
        self.run_import()
        self.errors.assert_called_once()


if __name__ == '__main__':
    unittest.main()
