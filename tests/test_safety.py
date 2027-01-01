"""Concurrent writers, watched files and a slow keyring."""

import contextlib
import io
import json
import os
import pty
import signal
import subprocess
import sys
import time
import unittest
from unittest import mock

import helpers
from helpers import pump
from ssh_sidebar_lib import folders, risk, store
from ssh_sidebar_lib.ui.watcher import FileWatcher

CLI = os.path.join(helpers.PLUGINS, 'ssh_sidebar_lib', 'ssh-sidebar-cli.py')


class Lock(helpers.TestCase):
    def test_parallel_writers_lose_nothing(self):
        data = os.path.join(self.folder, 'ssh_servers.json')
        running = [subprocess.Popen(
            [sys.executable, CLI, '--file', data, 'add', 'n%d' % i, 'h',
             '--folder', 'f%d' % i], stdout=subprocess.DEVNULL)
            for i in range(12)]
        self.assertEqual([p.wait(60) for p in running], [0] * 12)
        self.assertEqual(len(store.load(data)), 12)

    def test_the_same_holder_may_take_it_again(self):
        data = os.path.join(self.folder, 'ssh_servers.json')
        with store.lock(data), store.lock(data):
            folders.create(data, 'a')


class Watching(helpers.TestCase):
    def test_any_of_the_files(self):
        data = os.path.join(self.folder, 'ssh_servers.json')
        changes = []
        watcher = FileWatcher(data, lambda: changes.append(1),
                              folders.path_for(data))
        watcher.check()
        folders.create(data, 'empty')
        watcher.check()
        watcher.check()
        self.assertEqual(changes, [1])


@helpers.needs_display
class Keyring(helpers.GtkTestCase):
    def test_the_window_stays_alive_while_waiting(self):
        from gi.repository import GLib
        from ssh_sidebar_lib import vault
        ticks, result = [], []

        def slow():
            time.sleep(0.4)
            return 'ok'

        def call():
            GLib.timeout_add(50, lambda: ticks.append(1) or len(ticks) < 20)
            result.append(vault._responsive(slow))

        GLib.idle_add(call)
        pump(800)
        self.assertEqual(result, ['ok'])
        self.assertGreater(len(ticks), 3)

    def test_errors_come_back(self):
        from gi.repository import GLib
        from ssh_sidebar_lib import vault
        caught = []

        def call():
            try:
                vault._responsive(int, 'x')
            except ValueError as ex:
                caught.append(ex)

        GLib.idle_add(call)
        pump(400)
        self.assertEqual(len(caught), 1)
        self.assertEqual(vault._responsive(int, '7'), 7)  # without a loop


class Risk(helpers.TestCase):
    def found(self, **fields):
        return risk.found(self.session(**fields))

    def test_what_runs_here(self):
        for fields in (
                {'options': ['ProxyCommand=x']},
                {'options': ['localcommand=x']},
                {'extra_args': '-o ProxyCommand=x'},
                {'extra_args': '-oProxyCommand=x'},
                {'extra_args': '-4oProxyCommand=x'},
                {'extra_args': '-o "ProxyCommand x y"'},
                {'extra_args': '-F /tmp/other'},
                {'extra_args': '-I/tmp/lib.so'},
                {'extra_args': '"unclosed'}):
            self.assertTrue(self.found(**fields), fields)

    def test_harmless(self):
        for fields in ({'options': ['StrictHostKeyChecking=accept-new']},
                       {'extra_args': '-4 -N -o Compression=yes'},
                       {'extra_args': '-l -F'}):  # -F is the user name here
            self.assertEqual(self.found(**fields), [], fields)

    def test_removed_keeps_the_rest(self):
        session = self.session(
            options=['ProxyCommand=x', 'Compression=yes'],
            extra_args='-4 -oProxyCommand=y -NvF z -o LogLevel=ERROR')
        clean = risk.removed(session)
        self.assertEqual(clean['options'], ['Compression=yes'])
        self.assertEqual(clean['extra_args'], '-4 -N -v -o LogLevel=ERROR')
        self.assertEqual(risk.found(clean), [])

    def test_command_line_import(self):
        source = os.path.join(self.folder, 'in.json')
        data = os.path.join(self.folder, 'ssh_servers.json')
        with open(source, 'w') as handle:
            json.dump([{'name': 'x', 'host': 'h',
                        'options': ['ProxyCommand=id']}], handle)
        cli = helpers.load_cli()
        for flags, expected in (([], []),
                                (['--replace', '--allow-commands'],
                                 ['ProxyCommand=id'])):
            with contextlib.redirect_stdout(io.StringIO()), \
                    contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(
                    cli.main(['--file', data, 'import', source, *flags]), 0)
            self.assertEqual(store.load(data)[0]['options'], expected)


@helpers.needs_display
class Asking(helpers.GtkTestCase):
    def test_import_question(self):
        from ssh_sidebar_lib.ui import transfer_ui
        items = [(self.session(name='x', options=['ProxyCommand=id']), {})]
        message = self.patch(transfer_ui, '_message')
        message.return_value = transfer_ui.REMOVE
        self.assertEqual(
            transfer_ui._check_commands(None, items)[0][0][0]['options'], [])
        message.return_value = transfer_ui.KEEP
        self.assertEqual(transfer_ui._check_commands(None, items),
                         (items, False))
        message.return_value = None
        self.assertIsNone(transfer_ui._check_commands(None, items))

    def terminal(self, program):
        terminal = mock.Mock(group='g', program=program)
        return terminal

    def test_typing_into_a_running_program(self):
        from ssh_sidebar_lib import busy
        from ssh_sidebar_lib.ui import connect
        idle, vim = self.terminal(None), self.terminal('vim')
        self.patch(busy, 'program', lambda t: t.program)
        self.patch(connect, 'data_file',
                   return_value=os.path.join(self.folder, 'ssh_servers.json'))
        current = self.patch(connect, 'current_terminal', return_value=vim)
        self.patch(connect, 'groups', return_value={'g': [idle, vim]})
        ask = self.patch(connect, '_ask_busy')
        ask.return_value = None
        connect.connect(None, self.session(), 'here')
        vim.vte.feed_child.assert_not_called()
        ask.return_value = connect.ALL
        connect.connect(None, self.session(), 'here')
        vim.vte.feed_child.assert_called_once()
        vim.reset_mock()
        ask.return_value = connect.IDLE
        connect.connect_group(None, self.session(), 'g')
        idle.vte.feed_child.assert_called_once()
        vim.vte.feed_child.assert_not_called()
        current.return_value = idle
        ask.reset_mock()
        connect.connect(None, self.session(), 'here')
        ask.assert_not_called()


class Foreground(helpers.TestCase):
    def test_shell_and_program(self):
        from ssh_sidebar_lib import busy
        for command, expected in ((['sh', '-c', 'read x'], None),
                                  (['sleep', '30'], 'sleep')):
            pid, master = pty.fork()
            if not pid:
                os.execvp(command[0], command)
            self.addCleanup(os.waitpid, pid, 0)
            self.addCleanup(os.kill, pid, signal.SIGKILL)
            terminal = mock.Mock(pid=pid)  # the terminal's own shell
            terminal.vte.get_pty.return_value.get_fd.return_value = master
            for _try in range(100):
                found = busy.program(terminal)
                if found == expected:
                    break
                time.sleep(0.02)
            self.assertEqual(found, expected)


if __name__ == '__main__':
    unittest.main()
