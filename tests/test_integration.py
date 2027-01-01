"""The plugin inside a real Terminator.

Opt-in, because Terminator windows appear on screen while the tests run:

    SSH_SIDEBAR_INTEGRATION=1 python3 -m unittest discover \\
        -s tests -p 'test_integration.py'

Each scenario gets its own temporary HOME and configuration folder. The keyring
is not used: the test session has no password and connects to a closed local
port.
"""

import json
import os
import shlex
import shutil
import subprocess
import sys
import tempfile
import unittest

import helpers
import sshd
from ssh_sidebar_lib import store

# with_terminator.py points to a downloaded release
CHOSEN = os.environ.get('SSH_SIDEBAR_TERMINATOR')
TERMINATOR = CHOSEN or shutil.which('terminator')
CONFIG = """[global_config]
  enabled_plugins = SSHSidebar, ZDriver
  ask_before_closing = never
[profiles]
  [[default]]
[layouts]
  [[default]]
    [[[window0]]]
      type = Window
      parent = ""
    [[[child1]]]
      type = Terminal
      parent = window0
[plugins]
"""


def run_scenario(name, preferences=None, fields=None, variables=None):
    """Start Terminator, run a scenario of the driver and return its report."""
    with tempfile.TemporaryDirectory() as home:
        config = os.path.join(home, 'config', 'terminator')
        plugins = os.path.join(config, 'plugins')
        shutil.copytree(
            os.path.join(helpers.PLUGINS, 'ssh_sidebar_lib'),
            os.path.join(plugins, 'ssh_sidebar_lib'),
            ignore=shutil.ignore_patterns('__pycache__'))
        shutil.copy(os.path.join(helpers.PLUGINS, 'ssh_sidebar.py'), plugins)
        shutil.copy(os.path.join(os.path.dirname(__file__),
                                 'integration_driver.py'),
                    os.path.join(plugins, 'zz_driver.py'))
        with open(os.path.join(config, 'config'), 'w') as handle:
            handle.write(CONFIG)
        session = store.new_session()
        session.update(
            name='closed port', host='127.0.0.1', port='1', user='nobody',
            extra_args='-F /dev/null')
        session.update(fields or {})
        store.save(os.path.join(config, 'ssh_servers.json'), [session])
        # Tests never ask GitHub for new releases
        preferences = dict({'check_updates': False}, **(preferences or {}))
        with open(os.path.join(config, 'ssh_sidebar.json'), 'w') as handle:
            json.dump(preferences, handle)

        result = os.path.join(home, 'result.json')
        environment = dict(
            os.environ, HOME=home, HISTFILE='/dev/null', SHELL='/bin/sh',
            XDG_CONFIG_HOME=os.path.join(home, 'config'),
            LANG='C.UTF-8', LANGUAGE='', LC_ALL='C.UTF-8',
            PYTHONDONTWRITEBYTECODE='1',
            DRIVER_RESULT=result, DRIVER_SCENARIO=name, **(variables or {}))
        command = [sys.executable, CHOSEN] if CHOSEN else [TERMINATOR]
        done = subprocess.run(
            [*command, '--no-dbus'], env=environment, cwd=home,
            capture_output=True, text=True, timeout=90)
        if not os.path.exists(result):
            raise AssertionError('no report from Terminator:\n' + done.stderr)
        with open(result) as handle:
            report = json.load(handle)
    if 'error' in report:
        raise AssertionError(report['error'])
    if CHOSEN and not report['library'].startswith(os.path.dirname(CHOSEN)):
        raise AssertionError('another Terminator ran: ' + report['library'])
    # An error in a click or timer does not stop Terminator: look for it.
    # (Tracebacks of Terminator itself are not ours to fail on.)
    ours = [block for block in done.stderr.split('Traceback ')[1:]
            if 'ssh_sidebar' in block or 'zz_driver' in block]
    if ours:
        raise AssertionError('Traceback ' + '\nTraceback '.join(ours))
    return report


@unittest.skipUnless(os.environ.get('SSH_SIDEBAR_INTEGRATION'),
                     'set SSH_SIDEBAR_INTEGRATION=1 to run')
@unittest.skipUnless(TERMINATOR and helpers.has_display(),
                     'needs Terminator and a display')
class TerminatorTest(unittest.TestCase):
    def assert_attached(self, state, child, terminals):
        self.assertEqual(
            (state['sidebar'], state['visible'], state['child'],
             state['terminals'], state['parent_is_window'],
             state['widgets_in_window']),
            (True, True, child, terminals, True, 1))

    def test_sidebar_survives_every_layout_change(self):
        report = run_scenario('layout')
        for step, child, terminals in (
                ('start', 'Terminal', 1), ('split', 'HPaned', 2),
                ('zoom', 'Terminal', 2), ('unzoom', 'HPaned', 2),
                ('tab', 'Notebook', 3), ('enabled', 'Notebook', 3),
                ('closed_tab', 'HPaned', 2)):
            with self.subTest(step):
                self.assert_attached(report[step], child, terminals)
        disabled = report['disabled']
        self.assertEqual(
            (disabled['sidebar'], disabled['terminals'],
             disabled['parent_is_window'], disabled['widgets_in_window']),
            (False, 3, True, 1))

    def test_the_four_ways_to_connect(self):
        report = run_scenario('connect')
        self.assertEqual(report['connect_here'], {
            'terminals': 1, 'new_terminal_ran_ssh': False,
            'terminals_that_ran_ssh': 1})
        for mode, terminals in (('tab', 2), ('right', 3), ('below', 4)):
            with self.subTest(mode):
                seen = report['connect_' + mode]
                self.assertEqual(seen['terminals'], terminals)
                self.assertTrue(seen['new_terminal_ran_ssh'])
        self.assertEqual(report['tab_labels'][-1], 'closed port')
        # Only the two terminals of the group connected again
        self.assertEqual(sorted(report['group']), [0, 0, 1, 1])

    def test_reload_keeps_terminals_and_survives_a_broken_file(self):
        report = run_scenario('reload')
        before, after = report['before'], report['reloaded']
        self.assertEqual(after['title'], 'RELOADED')
        self.assertTrue(after['new_panel'])
        self.assertEqual(after['pids'], before['pids'])
        self.assert_attached(after, 'HPaned', 2)
        broken = report['broken']
        self.assertFalse(broken['new_panel'])
        self.assertEqual(broken['pids'], before['pids'])
        self.assertEqual(report['error_shown'],
                         'Could not reload the SSH sidebar')

    def test_reload_keeps_a_hidden_sidebar_hidden_and_its_width(self):
        seen = run_scenario('hidden_reload')['hidden_reload']
        self.assertEqual((seen['visible'], seen['position']), (False, 300))

    def test_accepted_update_is_installed_and_reloaded(self):
        report = run_scenario('update')
        after = report['updated']
        self.assertEqual(
            (after['title'], after['new_panel'], report['version']),
            ('UPDATED', True, '9.0.0'))
        self.assertEqual(after['pids'], report['before']['pids'])
        self.assert_attached(after, 'HPaned', 2)

    def test_uninstall_removes_the_plugin_and_keeps_the_terminals(self):
        report = run_scenario('uninstall')
        after = report['uninstalled']
        self.assertEqual(after['files'], [])
        self.assertNotIn('SSHSidebar', after['enabled'])
        self.assertEqual(
            (after['sidebar'], after['child'], after['parent_is_window']),
            (False, 'HPaned', True))
        self.assertEqual(after['pids'], report['pids'])
        self.assertEqual(report['split_after']['terminals'], 3)

    def test_sessions_added_by_the_cli_appear_by_themselves(self):
        report = run_scenario('watch', {'refresh_interval': 1})
        self.assertEqual(report['before'], ['closed port'])
        self.assertEqual(report['after'], ['closed port', 'from cli'])

    def test_menu_shortcut_to_the_preferences(self):
        report = run_scenario('preferences')
        self.assertEqual(report['preferences'],
                         {'selected': 'SSHSidebar', 'our_options': True})

    @unittest.skipUnless(sshd.AVAILABLE, 'needs sshd and sftp-server')
    def test_the_files_panel_follows_cd(self):
        server = sshd.Server()
        self.addCleanup(server.close)
        there = os.path.join(server.home, 'sp é')
        os.mkdir(there)
        options = server.options()
        report = run_scenario('follow', fields={
            'host': '127.0.0.1', 'port': str(server.port), 'user': '',
            'follow': 'on',
            'extra_args': shlex.join(options[:-2])},
            variables={'DRIVER_FOLDER': there})
        self.assertNotEqual(report['start'], there)
        self.assertTrue(report['start'])
        self.assertEqual(report['followed'], there)
        # A split of a connection starts in a folder of this computer
        self.assertNotEqual(report['split_folder'], there)

    def test_startup_setting(self):
        for preference, visible in ((True, True), (False, False)):
            with self.subTest(open_on_start=preference):
                report = run_scenario(
                    'startup', {'open_on_start': preference})
                self.assertEqual(report['start']['visible'], visible)


if __name__ == '__main__':
    unittest.main()
