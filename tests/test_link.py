"""What the terminal's ssh is given for the files panel, and how it is set."""

import io
import json
import os
import shlex
import shutil
import subprocess
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from unittest import mock

import helpers
from ssh_sidebar_lib import askpass, command, folders, link, private, settings
from ssh_sidebar_lib import store, transfer

LINK = {'control': '/run/x/c-1', 'token': 'ab' * 8, 'follow': True}


def session(**values):
    return dict(store.DEFAULTS, name='a', host='example.com', id='i', **values)


class Command(helpers.TestCase):
    def test_the_connection_is_shared_and_followed(self):
        args = command.build_args(session(), LINK)
        self.assertEqual(args[:3], ['ssh', '-o', 'ControlMaster=yes'])
        self.assertIn('ControlPath=/run/x/c-1', args)
        self.assertIn('-t', args)
        self.assertEqual(args[-2], 'example.com')
        self.assertTrue(args[-1].startswith(command.WITHOUT_SH + 'sh -c \''))
        self.assertNotIn('\n', args[-1])

    def test_a_remote_command_is_kept_as_it_is(self):
        args = command.build_args(session(remote_command='uptime'), LINK)
        self.assertEqual(args[-1], 'uptime')

    def test_follow_off_runs_nothing_on_the_server(self):
        args = command.build_args(session(), dict(LINK, follow=False))
        self.assertEqual(args[-2:], ['--', 'example.com'])
        self.assertIn('ControlMaster=yes', args)
        self.assertNotIn('-t', args)

    def adapted(self, found, **values):
        settings.save(self.folder, follow=True)
        return link.adapt(dict(LINK), session(**values), self.folder, found)

    def test_a_remote_command_of_the_configuration_is_not_covered(self):
        # Real ssh -G, and nothing of the user's configuration
        values = dict(extra_args='-F /dev/null',
                      options=['RemoteCommand=tmux'])
        found = link.inspect(session(**values))
        self.assertEqual(found['remotecommand'], 'tmux')
        self.assertFalse(self.adapted(found, **values)['follow'])
        self.assertTrue(self.adapted({})['follow'])

    def test_a_control_path_of_the_user_is_kept(self):
        values = dict(extra_args='-F /dev/null -S /mine/%C')
        found = self.adapted(link.inspect(session(**values)), **values)
        self.assertFalse(found['mux'])
        self.assertTrue(found['control'].startswith('/mine/'))
        args = command.build_args(session(**values), found)
        self.assertNotIn('ControlMaster=yes', args)
        self.assertNotIn('ControlPersist=no', args)

    def test_master_asked_by_the_user_is_not_doubled(self):
        args = command.build_args(session(extra_args='-M'), dict(LINK))
        self.assertNotIn('ControlMaster=yes', args)
        self.assertIn('ControlPath=/run/x/c-1', args)

    def test_logout_works_in_the_followed_bash(self):
        with open(os.path.join(self.folder, '.bash_logout'), 'w') as handle:
            handle.write('echo bye\n')
        done = subprocess.run(
            ['bash', '--norc', '--noprofile', '-c',
             command.BASH_HOOK + 'logout 3\necho still'],
            capture_output=True, text=True,
            env={'HOME': self.folder, 'PATH': os.environ['PATH']})
        self.assertEqual((done.stdout, done.returncode), ('bye\n', 3))

    def test_without_a_link_nothing_changes(self):
        self.assertEqual(command.build_args(session()),
                         ['ssh', '--', 'example.com'])

    def test_the_line_typed_goes_through_the_launcher(self):
        for remote_command in ('', 'uptime'):
            line = command.shell_line(
                session(remote_command=remote_command), '/x/s.json', LINK)
            self.assertEqual(shlex.split(line)[1:], [
                '--file', '/x/s.json', '--link', LINK['control'],
                LINK['token'], '--run', 'i'])

    def test_a_new_terminal_says_only_where_it_connects(self):
        target = session(user='deploy', port='2222')
        line = command.shell_line(target, '/x/s.json', LINK, new=True)
        self.assertEqual(shlex.split(line)[1], '--new')
        self.assertNotIn('--new', command.shell_line(session(), '/x/s.json',
                                                     new=True))
        data = os.path.join(self.folder, 's.json')
        store.save(data, [target])
        for tty, said in ((True, '\033[H\033[2Jssh -p 2222 '
                                 'deploy@example.com\r\n'), (False, '')):
            output = io.StringIO()
            output.isatty = lambda tty=tty: tty
            with mock.patch.object(os, 'execvp') as run, \
                    mock.patch.dict(os.environ), redirect_stdout(output):
                askpass.launch(['--new', '--file', data, '--run', 'i'])
            self.assertEqual(output.getvalue(), said)
            self.assertEqual(run.call_args[0][1][-1], 'deploy@example.com')

    def test_the_script_for_the_server_is_valid_shell(self):
        script = command.follow_script('echo "a\'b"', 'cd' * 8)
        subprocess.run(['sh', '-n'], input=script, text=True, check=True)

    def test_the_launcher_restores_the_socket_folder_or_drops_the_link(self):
        store.save(os.path.join(self.folder, 's.json'), [session()])
        self.addCleanup(mock.patch.stopall)
        mock.patch.object(link, 'inspect', return_value={}).start()
        gone = os.path.join(self.folder, 'after', 'reboot')
        blocked = os.path.join(self.folder, 's.json', 'no')
        for folder, shared in ((gone, True), (blocked, False)):
            with mock.patch.object(os, 'execvp') as run, \
                    mock.patch.dict(os.environ), redirect_stderr(io.StringIO()):
                askpass.launch([
                    '--file', os.path.join(self.folder, 's.json'), '--link',
                    folder + '/c-1', 'ab' * 8, '--run', 'i'])
            self.assertEqual('ControlMaster=yes' in run.call_args[0][1],
                             shared)
        self.assertEqual(os.stat(gone).st_mode & 0o777, 0o700)


class Asked(helpers.TestCase):
    def test_the_configuration_is_read_once_for_a_while(self):
        done = mock.Mock(returncode=0, stdout='user a\n')
        link._answers.clear()
        self.addCleanup(link._answers.clear)
        with mock.patch.object(subprocess, 'run', return_value=done) as run:
            for _ in range(3):
                self.assertEqual(link.inspect(session())['user'], 'a')
        run.assert_called_once()


class Folders(helpers.TestCase):
    def test_a_folder_others_can_write_to_is_refused(self):
        found = private.folder(os.path.join(self.folder, 'p'))
        os.chmod(found, 0o770)
        with self.assertRaises(OSError):
            private.folder(found)
        os.symlink(self.folder, os.path.join(self.folder, 'l'))
        with self.assertRaises(OSError):
            private.folder(os.path.join(self.folder, 'l'))

    def test_the_socket_path_is_short_enough(self):
        long = os.path.join(self.folder, 'x' * 100)
        with mock.patch.dict(os.environ, XDG_RUNTIME_DIR=long):
            control = link.new()['control']
        self.assertLessEqual(len(os.fsencode(control)), link.MAX_PATH)

    def test_only_a_socket_is_used(self):
        folder = tempfile.mkdtemp(dir='/tmp')
        self.addCleanup(shutil.rmtree, folder)
        path = os.path.join(folder, 'c')
        self.assertFalse(link.usable({'control': path}))
        with open(path, 'w'):
            pass
        self.assertFalse(link.usable({'control': path}))

    def test_only_the_folders_of_this_connection_count(self):
        mine = {'token': 'aa'}
        self.assertEqual(
            link.folder_of(mine, 'file://aa.ssh_sidebar/a%20b/%C3%A9'),
            '/a b/é')
        self.assertEqual(
            link.folder_of(mine, 'file://aa.ssh_sidebar/%FF'), '/\udcff')
        for uri in (None, '', 'file://host/tmp', 'file:///tmp',
                    'file://bb.ssh_sidebar/tmp', 'file://aa.ssh_sidebar/%00'):
            self.assertIsNone(link.folder_of(mine, uri), uri)


class Setting(helpers.TestCase):
    def setUp(self):
        super().setUp()
        self.file = os.path.join(self.folder, 'ssh_servers.json')
        patcher = mock.patch.object(link, 'inspect', return_value={})
        patcher.start()
        self.addCleanup(patcher.stop)

    def effective(self, **values):
        return folders.effective(self.file, session(**values))

    def test_the_nearest_setting_wins(self):
        self.assertTrue(link.for_session(self.effective(), self.folder)
                        ['token'])
        settings.save(self.folder, sftp=False)
        self.assertEqual(link.for_session(self.effective(), self.folder),
                         {'off': True})
        folders.create(self.file, 'F')
        folders.set_defaults(self.file, 'F', {'sftp': 'on'})
        found = self.effective(folder='F')
        self.assertIn('control', link.for_session(found, self.folder))
        found = self.effective(folder='F', sftp='off')
        self.assertEqual(link.for_session(found, self.folder), {'off': True})

    def test_servers_with_the_same_address_are_told_apart(self):
        answer = {'user': 'u', 'hostname': '192.0.2.1', 'port': '22'}

        def identity(session_id='i', **values):
            link.inspect.return_value = dict(answer, **values)
            found = dict(self.effective(), id=session_id)
            return link.identity(link.for_session(found, self.folder))

        plain = identity()
        self.assertEqual(identity(), plain)
        for values in ({'port': '2222'}, {'proxyjump': 'bastion.example.com'},
                       {'session_id': 'another'}):
            self.assertNotEqual(identity(**values), plain, values)

    def test_follow_is_off_until_asked_and_inherited(self):
        def follows(**values):
            return link.for_session(self.effective(**values),
                                    self.folder)['follow']

        self.assertFalse(follows())
        self.assertTrue(follows(follow='on'))
        settings.save(self.folder, follow=True)
        self.assertTrue(follows())
        folders.create(self.file, 'F')
        folders.set_defaults(self.file, 'F', {'follow': 'off'})
        self.assertFalse(follows(folder='F'))
        self.assertTrue(follows(folder='F', follow='on'))
        with open(os.path.join(self.folder, 'ssh_folders.json')) as handle:
            self.assertNotIn('defaults', json.load(handle)[0])
        self.cli('add', 'a', 'example.com', '--follow', 'on')
        self.assertEqual(store.load(self.file)[0]['follow'], 'on')
        self.assertIn('--follow', self.complete('edit', 'a', '--f'))

    def test_a_wrong_value_is_refused(self):
        store.save(self.file, [session(sftp='yes')])
        self.assertEqual(store.load(self.file), [])
        self.assertIsNone(transfer.parse_item(
            {'name': 'a', 'host': 'example.com', 'sftp': 'yes'}))

    def test_the_folder_file_stays_readable_by_0_6(self):
        folders.create(self.file, 'F')
        folders.set_defaults(self.file, 'F', {'sftp': 'off', 'user': 'u'})
        with open(os.path.join(self.folder, 'ssh_folders.json')) as handle:
            item = json.load(handle)[0]
        self.assertEqual(item['defaults'], {'user': 'u'})
        self.assertEqual(item['sftp'], 'off')
        self.assertFalse(folders.unreliable(self.file))

    def cli(self, *args):
        out = io.StringIO()
        with redirect_stdout(out), redirect_stderr(out):
            code = helpers.load_cli().main(['--file', self.file, *args])
        self.assertIn(code, (None, 0), out.getvalue())
        return out.getvalue()

    def test_command_line_and_completion(self):
        self.cli('add', 'a', 'example.com', '--sftp', 'off')
        self.assertEqual(store.load(self.file)[0]['sftp'], 'off')
        self.cli('edit', 'a', '--sftp', 'inherit')
        self.assertEqual(store.load(self.file)[0]['sftp'], '')
        self.cli('folder', 'add', 'F')
        self.cli('folder', 'defaults', 'F', '--sftp', 'on')
        self.assertEqual(folders.own_defaults(self.file, 'F')['sftp'], 'on')
        self.assertIn('--sftp', self.complete('edit', 'a', '--s'))
        values = self.complete('edit', 'a', '--sftp', '')
        for value in ('on', 'off', 'inherit'):
            self.assertIn(value, values)

    def complete(self, *words):
        out = io.StringIO()
        with redirect_stdout(out):
            helpers.load_cli().main(['__complete', '--', *words])
        return out.getvalue()


if __name__ == '__main__':
    unittest.main()
