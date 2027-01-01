"""Running a command on the server and staying connected.

The script sent to the server is executed here by real shells, with a temporary
home, the way sshd would: <login shell> -c <remote command>.
"""

import os
import shutil
import subprocess
import unittest
from unittest import mock

import helpers
from ssh_sidebar_lib import askpass, command, store

RUN = subprocess.run


class Arguments(helpers.TestCase):
    def test_forces_a_terminal_and_comes_after_the_destination(self):
        args = command.build_args(self.session(after_command='export abc=1'))
        self.assertIn('-t', args)
        self.assertEqual(args[-2], 'example.com')
        self.assertTrue(args[-1].startswith(command.WITHOUT_SH + 'sh -c '))

    def test_the_typed_line_stays_short(self):
        session = self.session(after_command='export abc=1')
        line = command.shell_line(session, command.default_data_file())
        self.assertEqual(line, '%s --run %s' % (command.ASKPASS,
                                                session['id']))

    def test_preview_is_readable(self):
        self.assertEqual(
            command.preview(self.session(after_command='export abc=1')),
            "ssh -t -- example.com 'export abc=1; exec $SHELL'")

    def test_not_together_with_a_remote_command(self):
        self.assertIn('not both', store.validate(
            self.session(after_command='a', remote_command='b')))


class Launcher(helpers.TestCase):
    def launch(self, **values):
        path = os.path.join(self.folder, 's.json')
        session = self.session(after_command='export abc=1', **values)
        store.save(path, [session])
        with mock.patch.dict(os.environ, {}, clear=True), \
                mock.patch.object(askpass.os, 'execvp') as execvp:
            askpass.launch(['--file', path, '--run', session['id']])
            environment = dict(os.environ)
        self.assertEqual(execvp.call_args[0][1], command.build_args(session))
        return environment

    def test_without_a_password_ssh_asks_as_usual(self):
        self.assertNotIn('SSH_ASKPASS', self.launch())

    def test_with_a_password_askpass_is_set(self):
        self.assertEqual(self.launch(has_password=True)['SSH_ASKPASS'],
                         command.ASKPASS)

    def test_removed_session(self):
        with self.assertRaises(SystemExit):
            askpass.launch(['--file', os.path.join(self.folder, 'none'),
                            '--run', 'x'])


class OnTheServer(helpers.TestCase):
    def connect(self, shell, line, typed):
        with open(os.path.join(self.folder, '.profile'), 'w') as handle:
            handle.write('from_profile=yes\nexport from_profile\n')
        environment = {'HOME': self.folder, 'SHELL': shell,
                       'PATH': os.environ['PATH'], 'TMPDIR': self.folder}
        done = RUN([shell, '-c', command.after_connecting(line)],
                   input=typed, env=environment, capture_output=True,
                   text=True, timeout=20, cwd=self.folder,
                   start_new_session=True)
        return done.stdout

    @unittest.skipUnless(shutil.which('bash'), 'needs bash')
    def test_bash_keeps_everything_and_stays_open(self):
        out = self.connect(
            shutil.which('bash'),
            "export abc=1; local_var=\"it's\"; alias hi='echo alias'; cd /",
            'shopt -s expand_aliases\n'
            'echo "$abc $local_var $from_profile $PWD"\nhi\n')
        self.assertEqual(out.splitlines(), ["1 it's yes /", 'alias'])
        left = [n for n in os.listdir(self.folder) if n.startswith('tmp')]
        self.assertEqual(left, [])  # the temporary startup file

    def test_other_shells_keep_exported_variables(self):
        out = self.connect(shutil.which('sh'), 'export abc=1; cd /',
                           'echo "$abc $PWD"\n')
        if os.path.basename(os.path.realpath(shutil.which('sh'))) != 'bash':
            self.assertIn('1 /', out)
        else:
            self.assertIn('1 ', out)

    def test_a_failing_command_does_not_disconnect(self):
        for line in ('false', 'no-such-command', 'echo ('):
            with self.subTest(line):
                self.assertIn('still here', self.connect(
                    shutil.which('sh'), line, 'echo still here\n'))


if __name__ == '__main__':
    unittest.main()
