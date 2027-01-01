"""A session saved from the ssh that runs in a terminal."""

import base64
import os
import unittest
from unittest import mock

import helpers
from ssh_sidebar_lib import busy, capture, command

if helpers.has_display():
    from gi.repository import Gtk
    from ssh_sidebar_lib.ui import connect, transfer_ui


class CommandLine(helpers.TestCase):
    def test_the_options_become_fields(self):
        found = capture.from_argv([
            '/usr/bin/ssh', '-p', '2222', '-AC', '-J', 'jump.example.com',
            '-i', '/k/one', '-L', '8080:localhost:80', '-o',
            'ServerAliveInterval=30', 'demo@example.com'])
        self.assertEqual(
            {k: found[k] for k in (
                'host', 'user', 'port', 'agent', 'compress', 'jump',
                'identity', 'local_forwards', 'keepalive')},
            {'host': 'example.com', 'user': 'demo', 'port': '2222',
             'agent': True, 'compress': True, 'jump': 'jump.example.com',
             'identity': '/k/one', 'local_forwards': '8080:localhost:80',
             'keepalive': '30'})

    def test_the_first_user_wins_as_in_ssh(self):
        for argv, user in (
                (['-l', 'a', 'b@example.com'], 'a'),
                (['-o', 'User=a', 'b@example.com'], 'a'),
                (['b@example.com', '-l', 'a'], 'b'),
                (['b@example.com'], 'b')):
            self.assertEqual(capture.from_argv(['ssh'] + argv)['user'], user,
                             argv)

    def test_relative_files_are_found_where_ssh_runs(self):
        found = capture.from_argv(
            ['ssh', '-i', 'key.pem', '-o', 'IdentityFile=k2',
             'example.com'], cwd='/srv/x')
        self.assertEqual(found['identity'], '/srv/x/key.pem')
        self.assertEqual(found['options'], ['IdentityFile=/srv/x/k2'])
        self.assertEqual(capture.from_argv(
            ['ssh', '-i', '~/k', 'example.com'], cwd='/srv')['identity'], '~/k')
        terminal = mock.Mock()
        terminal.vte.get_pty.return_value.get_fd.return_value = 0
        with mock.patch.object(os, 'tcgetpgrp', return_value=os.getpid()):
            self.assertEqual(busy.folder(terminal), os.getcwd())

    def test_run_on_connect_survives_following_the_folder(self):
        for line in ('', 'tmux attach || tmux'):
            found = capture.from_argv(
                ['ssh', 'example.com', command.following(line, 'ab')])
            self.assertEqual((found['after_command'],
                              found['remote_command']), (line, ''))

    def test_a_terminal_connected_by_an_older_version(self):
        script = base64.b64encode(
            command.follow_script('tmux', 'ab').encode()).decode()
        found = capture.from_argv(['ssh', 'example.com', (
            'exec sh -c \'s=$(echo %s | base64 -d) && eval "$s"; '
            'exec "${SHELL:-/bin/sh}" -l\'' % script)])
        self.assertEqual((found['after_command'], found['remote_command']),
                         ('tmux', ''))

    def test_what_the_panel_added_is_left_out(self):
        found = capture.from_argv([
            'ssh', '-o', 'ControlMaster=yes', '-o', 'ControlPath=/s/c-1',
            '-o', 'ControlPersist=no', 'example.com'], '/s')
        self.assertEqual(found['options'], [])
        mine = capture.from_argv(
            ['ssh', '-o', 'ControlPath=/mine/c', 'example.com'], '/s')
        self.assertEqual(mine['options'], ['ControlPath=/mine/c'])

    def test_only_ssh_with_a_destination_is_taken(self):
        for argv in (None, [], ['ssh'], ['vim', 'a'],
                     ['sshpass', '-p', 'secret', 'ssh', 'example.com']):
            self.assertIsNone(capture.from_argv(argv), argv)


@helpers.needs_display
class Menu(helpers.GtkTestCase):
    ARGV = ['ssh', '-A', '-o', 'ProxyCommand=run-me %h', 'example.com', 'id']

    def setUp(self):
        super().setUp()
        self.line = self.patch(busy, 'command_line', return_value=self.ARGV)
        self.patch(connect, 'current_terminal')
        self.error = self.patch(transfer_ui, 'show_error')
        self.message = self.patch(transfer_ui, '_message')
        self.host = self.window()
        self.host._ssh_panel = mock.Mock()

    def save(self, answer):
        self.message.return_value = answer
        transfer_ui.save_from_terminal(self.host)
        return self.host._ssh_panel.new_session

    def test_what_runs_programs_is_shown_and_can_be_removed(self):
        opened = self.save(transfer_ui.REMOVE)
        shown = self.message.call_args[0][2]
        self.assertIn('run-me', shown)
        self.assertIn('id', shown.split('\n'))
        self.assertIn('on this computer', shown)
        self.assertEqual([label for label, _r in self.message.call_args[0][3]
                          ][1:], ['Save with it', 'Save without it'])
        session = opened.call_args[0][0]
        self.assertEqual((session['options'], session['remote_command'],
                          session['agent']), ([], '', False))

    def test_it_can_be_kept_or_given_up(self):
        self.save(Gtk.ResponseType.CANCEL).assert_not_called()
        self.save(Gtk.ResponseType.DELETE_EVENT).assert_not_called()
        session = self.save(transfer_ui.KEEP).call_args[0][0]
        self.assertEqual(session['remote_command'], 'id')

    def test_what_was_captured_is_shown_without_disguise(self):
        session = capture.from_argv(
            ['ssh', 'example.com', 'echo \u202egnp.exe'])
        message = self.patch(transfer_ui, '_message',
                             return_value=Gtk.ResponseType.CANCEL)
        transfer_ui._confirm_captured(self.window(), session)
        self.assertIn('\\u202e', message.call_args[0][2])
        self.assertNotIn('\u202e', message.call_args[0][2])

    def test_no_ssh_says_so(self):
        self.line.return_value = None
        self.save(None).assert_not_called()
        self.assertTrue(self.error.called)


if __name__ == '__main__':
    unittest.main()
