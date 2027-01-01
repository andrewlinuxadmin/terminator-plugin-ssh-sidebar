"""The debug log and the problem report."""

import glob
import os
import subprocess
import sys
import unittest
from unittest import mock

from helpers import PLUGINS, TestCase, needs_display

from ssh_sidebar_lib import askpass, log, settings, store

REPORT = os.path.join(PLUGINS, 'ssh_sidebar_lib', 'report.sh')


class Log(TestCase):

    def setUp(self):
        super().setUp()
        self.addCleanup(log.setup, None)
        log.setup(self.folder)

    def read(self):
        try:
            with open(log.path(self.folder), encoding='utf-8') as handle:
                return handle.read()
        except FileNotFoundError:
            return ''

    def test_nothing_is_written_unless_asked(self):
        log.write('start')
        self.assertEqual(self.read(), '')

    def test_lines_are_private_to_the_user(self):
        settings.save(self.folder, debug=True)
        log.write('start', version='1.0')
        self.assertIn(' start version=1.0\n', self.read())
        self.assertEqual(os.stat(log.path(self.folder)).st_mode & 0o777, 0o600)

    def test_a_big_log_starts_over(self):
        settings.save(self.folder, debug=True)
        with mock.patch.object(log, 'MAX_BYTES', 10):
            log.write('first')
            log.write('second')
        self.assertIn('second', self.read())
        self.assertNotIn('first', self.read())
        self.assertTrue(os.path.exists(log.path(self.folder) + '.old'))

    def test_an_unwritable_log_breaks_nothing(self):
        settings.save(self.folder, debug=True)
        os.mkdir(log.path(self.folder))
        log.write('start')

    def test_errors_keep_the_place_and_not_the_message(self):
        settings.save(self.folder, debug=True)
        try:
            store.find(None, 'zorglub.example.com')
        except TypeError as ex:
            log.error('failed', ex)
        self.assertIn('error=TypeError at=', self.read())
        self.assertIn('store.py:', self.read())
        self.assertNotIn('zorglub', self.read())

    def test_errors_gtk_only_prints_are_recorded_once_per_reload(self):
        settings.save(self.folder, debug=True)
        seen = []

        def previous(*what):
            seen.append(what)

        with mock.patch.object(sys, 'excepthook', previous):
            log.watch_errors()
            log.watch_errors()
            try:
                store.find(None, 'x')
            except TypeError:
                sys.excepthook(*sys.exc_info())
        self.assertEqual(self.read().count('unexpected'), 1)
        self.assertEqual(len(seen), 1)


class Wiring(TestCase):
    """What the rest of the plugin records."""

    def setUp(self):
        super().setUp()
        self.addCleanup(log.setup, None)
        log.setup(self.folder)
        settings.save(self.folder, debug=True)

    def read(self):
        with open(log.path(self.folder), encoding='utf-8') as handle:
            return handle.read()

    @needs_display
    def test_a_connection_records_its_kind_and_not_where(self):
        from ssh_sidebar_lib.ui import connect
        connect._log_connect('tab', self.session(
            name='zorglub-box', host='zorglub.example.com', user='zorgluser',
            jump='zorglub-jump', options=['ProxyCommand=zorglub %h'],
            local_forwards=['80:zorglub:80']))
        text = self.read()
        self.assertIn('connect mode=tab', text)
        self.assertIn('jump=True', text)
        self.assertIn('tunnels=1 options=ProxyCommand', text)
        self.assertNotIn('zorg', text)

    def test_askpass_records_the_kind_of_question_only(self):
        environment = {'SSH_SIDEBAR_PID': 'not the parent'}
        with mock.patch.dict(os.environ, environment):
            self.assertIsNone(askpass.from_vault("zorglub's password: "))
        self.assertIn('askpass result=another_ssh_asks', self.read())
        self.assertNotIn('zorg', self.read())
        self.assertEqual(askpass.question("zorglub's password: "), 'password')
        self.assertEqual(askpass.question('zorglub?'), 'other')

    @needs_display
    def test_the_preference_turns_it_on_and_shows_the_report_command(self):
        from ssh_sidebar_lib.ui import prefs_page
        chosen = []
        page = prefs_page.build(
            settings.load(self.folder),
            lambda key, value: chosen.append((key, value)))
        self.assertTrue(page.debug.get_active())
        page.debug.set_active(False)
        self.assertEqual(chosen, [('debug', False)])
        self.assertRegex(prefs_page.report_command(),
                         r'^bash .*ssh_sidebar_lib/report\.sh')


class Report(TestCase):

    def run_report(self):
        out = os.path.join(self.folder, 'report.txt')
        environment = dict(os.environ, XDG_CONFIG_HOME=self.folder,
                           HOME=self.folder)
        done = subprocess.run(['bash', REPORT, out], env=environment,
                              capture_output=True, text=True, timeout=120)
        self.assertEqual(done.returncode, 0, done.stderr)
        with open(out, encoding='utf-8') as handle:
            text = handle.read()
        self.assertEqual(os.stat(out).st_mode & 0o777, 0o600)
        self.assertEqual(glob.glob(out + '.*'), [])
        return text

    def test_a_link_left_at_a_temporary_name_is_not_written_through(self):
        victim = os.path.join(self.folder, 'victim')
        with open(victim, 'w') as handle:
            handle.write('mine')
        os.symlink(victim, os.path.join(self.folder, 'report.txt.tmp'))
        os.symlink(victim, os.path.join(self.folder, 'report.txt'))
        out = os.path.join(self.folder, 'report.txt')
        subprocess.run(['bash', REPORT, out], capture_output=True,
                       check=True, timeout=120,
                       env=dict(os.environ, HOME=self.folder,
                                XDG_CONFIG_HOME=self.folder))
        with open(victim) as handle:
            self.assertEqual(handle.read(), 'mine')
        self.assertFalse(os.path.islink(out))
        self.assertEqual(glob.glob(os.path.join(self.folder, '.ssh-*')), [])

    def test_counts_the_sessions_without_telling_them(self):
        config = os.path.join(self.folder, 'terminator')
        os.mkdir(config)
        store.save(os.path.join(config, 'ssh_servers.json'), [self.session(
            name='zorglub-box', host='zorglub.example.com',
            user='zorgluser')])
        settings.save(config, debug=True, edit_with='external',
                      editor='/opt/zorgedit --wait')
        with open(log.path(config), 'w', encoding='utf-8') as handle:
            handle.write('something about zorgluser@zorglub.example.com, '
                         'zorglub-box and 192.0.2.77 in %s\n' % self.folder)
        text = self.run_report()
        self.assertIn('1 sessions', text)
        self.assertIn('debug = True', text)
        self.assertIn('GtkSourceView (editor): ', text)
        self.assertIn("edit_with = 'external'", text)
        self.assertIn('external editor: path or command', text)
        self.assertIn('something about <hidden>', text)
        self.assertIn('Python files:', text)
        for secret in ('zorg', '192.0.2.77', self.folder):
            self.assertNotIn(secret, text)

    def test_works_with_nothing_configured_and_with_a_damaged_file(self):
        text = self.run_report()
        self.assertIn('ssh_servers.json: absent', text)
        self.assertIn('turn on "Debug mode"', text)
        os.makedirs(os.path.join(self.folder, 'terminator'), exist_ok=True)
        with open(os.path.join(self.folder, 'terminator',
                               'ssh_servers.json'), 'w') as handle:
            handle.write('{ zorglub')
        text = self.run_report()
        self.assertIn('NOT READABLE', text)
        self.assertNotIn('zorglub', text)


if __name__ == '__main__':
    unittest.main()
