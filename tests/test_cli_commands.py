"""The other commands of the command line, and the shell completion."""

import io
import json
import os
import shutil
import subprocess
import sys
import unittest
from unittest import mock

import helpers
from ssh_sidebar_lib import askpass, completion, folders, store, vault

cli = helpers.load_cli()

RUN = subprocess.run


class Base(helpers.TestCase):
    def setUp(self):
        super().setUp()
        self.file = os.path.join(self.folder, 'ssh_servers.json')
        self.keyring = {}
        for name, fake in (
                ('store', lambda i, kind, _label, value:
                    self.keyring.__setitem__((i, kind), value)),
                ('lookup', lambda i, kind: self.keyring.get((i, kind))),
                ('clear', lambda i, kind: self.keyring.pop((i, kind), None))):
            patcher = mock.patch.object(vault, name, side_effect=fake)
            patcher.start()
            self.addCleanup(patcher.stop)
        store.save(self.file, [
            self.session(id='1', name='Web server', host='web.lan',
                         user='me', folder='Prod', description='Main\nsite'),
            self.session(id='2', name='db', host='db.lan', port='2222')])

    def run_cli(self, *args, stdin='', tty=False):
        out, err = io.StringIO(), io.StringIO()
        out.isatty = lambda: tty
        source = io.StringIO(stdin)
        source.isatty = lambda: tty
        with mock.patch('sys.stdout', out), mock.patch('sys.stderr', err), \
                mock.patch('sys.stdin', source):
            try:
                code = cli.main(['--file', self.file, *args])
            except SystemExit as ex:
                code = ex.code
        return code, out.getvalue(), err.getvalue()

    def saved(self, name):
        return next(s for s in store.load(self.file) if s['name'] == name)


class Listing(Base):
    def test_search_folder_and_json(self):
        self.assertEqual(self.run_cli('list', 'WEB', 'me')[1],
                         'Web server\tme@web.lan\tProd\n')
        self.assertEqual(self.run_cli('list', '--folder', '')[1],
                         'db\tdb.lan:2222\n')
        data = json.loads(self.run_cli('list', '--folder', 'prod',
                                       '--json')[1])
        self.assertEqual([s['name'] for s in data], ['Web server'])

    def table(self, *args):
        with mock.patch.dict(os.environ, {'COLUMNS': '80', 'NO_COLOR': '1'}):
            return self.run_cli('list', *args, tty=True)[1].splitlines()

    def test_table_grouped_by_folder(self):
        folders.create(self.file, 'Empty')
        lines = self.table()
        self.assertEqual(lines[0].split(),
                         ['NAME', 'ADDRESS', 'DESCRIPTION'])
        self.assertEqual(
            [line.split()[0] for line in lines[1:]],
            ['Empty/', 'Prod/', 'Web', 'No', 'db'])
        self.assertTrue(lines[3].startswith('  Web server  me@web.lan'))
        self.assertTrue(lines[3].endswith('Main'))
        self.assertEqual(lines[5], '  db          db.lan:2222')

    def test_table_filtered(self):
        folders.create(self.file, 'Empty')
        self.assertEqual([row.strip().split()[0] for row in self.table('web')[1:]],
                         ['Prod/', 'Web'])
        self.assertEqual(self.table('--folder', 'empty')[1:], ['Empty/'])
        self.assertEqual(self.table('--folder', '')[1:],
                         ['db    db.lan:2222'])
        self.assertEqual(self.table('zzz'), ['No session found.'])

    def test_folder_show(self):
        self.assertEqual(self.run_cli('folder', 'show', 'prod'),
                         self.run_cli('list', '--folder', 'Prod'))
        self.assertIn('Web server', self.run_cli('folder', 'show', 'prod')[1])
        code, _out, err = self.run_cli('folder', 'show', 'nothing')
        self.assertNotEqual(code, 0)
        self.assertIn('no folder named', err)

    def test_table_without_folders_is_flat(self):
        store.write(self.file, [self.session(name='a')])
        self.assertEqual(self.table()[1:], ['a     example.com'])

    def test_names_cannot_send_escape_sequences(self):
        store.write(self.file, [self.session(name='a', description='\x1b[2J')])
        self.assertNotIn('\x1b[2J', self.run_cli('show', 'a', tty=False)[1])

    def test_show(self):
        out = self.run_cli('show', 'web SERVER')[1]
        self.assertIn('command      ssh -- me@web.lan', out)
        data = json.loads(self.run_cli('show', 'db', '--json')[1])
        self.assertEqual((data['port'], data['command']),
                         ('2222', 'ssh -p 2222 -- db.lan'))

    def test_unknown_name_suggests(self):
        code, _, err = self.run_cli('show', 'dbx')
        self.assertEqual(code, 1)
        self.assertIn('Did you mean: db?', err)

    def test_connect_starts_the_session(self):
        with mock.patch.object(askpass, 'launch') as launch:
            self.assertEqual(self.run_cli('connect', 'db')[0], 0)
        launch.assert_called_once_with(['--file', self.file, '--run', '2'])


class Changing(Base):
    def test_edit_changes_only_what_is_given(self):
        self.assertEqual(self.run_cli(
            'edit', 'db', '--name', 'base', '-C', '-X', '-H', 'root@h',
            '--folder', 'PROD', '-L', '1:a:1')[0], 0)
        session = self.saved('base')
        self.assertEqual(
            [session[k] for k in ('id', 'port', 'user', 'host', 'folder',
                                  'compress', 'x11', 'local_forwards')],
            ['2', '2222', 'root', 'h', 'Prod', True, 'X', '1:a:1'])
        self.run_cli('edit', 'base', '--no-compress', '--no-x11', '-L', '',
                     '--folder', '')
        session = self.saved('base')
        self.assertEqual((session['compress'], session['x11'],
                          session['local_forwards'], session['folder']),
                         (False, '', '', ''))

    def test_edit_refuses(self):
        for args in (('edit', 'db'), ('edit', 'db', '--name', 'web SERVER'),
                     ('edit', 'db', '-p', 'x')):
            with self.subTest(args):
                self.assertEqual(self.run_cli(*args)[0], 1)
        self.assertEqual(self.saved('db')['port'], '2222')

    def test_password_set_and_forgotten(self):
        self.run_cli('edit', 'db', '--password-stdin', stdin='p\n')
        self.assertEqual(self.keyring, {('2', 'password'): 'p'})
        self.assertTrue(self.saved('db')['has_password'])
        self.run_cli('edit', 'db', '--forget-password')
        self.assertEqual(self.keyring, {})
        self.assertFalse(self.saved('db')['has_password'])

    def test_remove(self):
        self.run_cli('edit', 'db', '--password-stdin', stdin='p\n')
        self.assertEqual(self.run_cli('remove', 'db')[0], 1)  # no terminal
        with mock.patch('builtins.input', return_value='n'):
            self.assertIn('Kept', self.run_cli('remove', 'db', tty=True)[1])
        self.assertEqual(self.run_cli('remove', 'db', '--yes')[0], 0)
        self.assertEqual((len(store.load(self.file)), self.keyring), (1, {}))

    def test_folders(self):
        self.assertEqual(self.run_cli('folder', 'add', 'Lab')[0], 0)
        self.assertEqual(self.run_cli('folder', 'add', 'lab')[0], 1)
        self.assertEqual(self.run_cli('folder', 'list')[1], 'Lab\t0\nProd\t1\n')
        self.run_cli('folder', 'rename', 'prod', 'Live')
        self.assertEqual(self.saved('Web server')['folder'], 'Live')
        self.run_cli('folder', 'remove', 'Live')
        self.assertEqual(self.saved('Web server')['folder'], '')
        self.assertEqual(self.run_cli('folder', 'remove', 'none')[0], 1)

    def test_export_and_import(self):
        self.run_cli('edit', 'db', '--password-stdin', stdin='p\n')
        plain = self.run_cli('export')[1]
        self.assertNotIn('"password"', plain)
        path = os.path.join(self.folder, 'out.json')
        code, _, err = self.run_cli('export', path, '--with-passwords')
        self.assertIn('plain text', err)
        self.assertEqual(os.stat(path).st_mode & 0o777, 0o600)
        store.write(self.file, [])
        self.keyring.clear()
        out = self.run_cli('import', path, '--dry-run')[1]
        self.assertIn('add db', out)
        self.assertEqual(store.load(self.file), [])
        self.assertIn('Added: 2', self.run_cli('import', path)[1])
        self.assertEqual(list(self.keyring.values()), ['p'])
        self.assertIn('kept: 2', self.run_cli('import', path)[1])
        self.assertIn('replaced: 2',
                      self.run_cli('import', path, '--replace')[1])
        self.assertEqual(self.run_cli('import')[0], 1)

    @unittest.skipUnless(shutil.which('ssh'), 'needs ssh')
    def test_import_from_ssh_config(self):
        config = os.path.join(self.folder, 'config')
        with open(config, 'w') as handle:
            handle.write('Host db\n HostName x\nHost new\n HostName n\n')
        self.run_cli('import', '--ssh-config', config, '--allow-commands')
        self.assertEqual(self.saved('new')['host'], 'new')
        self.assertEqual(self.saved('db')['host'], 'db.lan')


class NoArguments(Base):
    def test_shows_the_same_as_help(self):
        out = io.StringIO()
        with mock.patch('sys.stdout', out):
            self.assertEqual(cli.main([]), 0)
        helped = io.StringIO()
        with mock.patch('sys.stdout', helped), self.assertRaises(SystemExit):
            cli.main(['--help'])
        self.assertEqual(out.getvalue(), helped.getvalue())
        self.assertIn('connect', out.getvalue())


class Completion(Base):
    def complete(self, *words):
        found = completion.candidates(['--file', self.file, *words],
                                      cli.parser(), '/none')
        return found if found == completion.FILES else [v for v, _ in found]

    def test_commands_options_and_values(self):
        self.assertIn('connect', self.complete(''))
        self.assertEqual(self.complete('ed'), ['edit'])
        self.assertEqual(self.complete('show', 'we'), ['Web server'])
        self.assertEqual(self.complete('show', '"Web ser'), ['Web server'])
        self.assertEqual(self.complete('add', 'x', 'h', '--folder', ''),
                         ['Prod'])
        self.assertEqual(self.complete('add', 'x', 'h', '--folder=P'),
                         ['--folder=Prod'])
        self.assertEqual(self.complete('add', 'x', 'h', '--folder', '=', ''),
                         ['Prod'])
        self.assertEqual(self.complete('add', 'x', 'h', '-o', 'Stri'),
                         ['StrictHostKeyChecking='])
        self.assertEqual(self.complete('edit', 'db', '--forget-'),
                         ['--forget-password', '--forget-passphrase'])
        self.assertEqual(self.complete('folder', 're'), ['rename', 'remove'])
        self.assertEqual(self.complete('folder', 'remove', ''), ['Prod'])
        self.assertIn('nushell', self.complete('completion', ''))
        self.assertEqual(self.complete('import', ''), completion.FILES)
        self.assertEqual(self.complete('add', 'x', 'h', '-i', ''),
                         completion.FILES)
        with mock.patch.object(completion, '_hosts',
                               lambda: [('gate', '')]):
            self.assertEqual(self.complete('add', 'new name', ''), ['gate'])

    def test_every_shell_has_a_script(self):
        for shell in completion.SHELLS:
            code, out, _ = self.run_cli('completion', shell)
            self.assertEqual(code, 0)
            self.assertIn('__complete', out)
            self.assertIn('ssh-sidebar-cli.py', out)
            self.assertNotIn('@SCRIPT@', out)

    def test_paths_with_quotes_and_spaces(self):
        for shell in completion.SHELLS:
            self.assertIn('cli', completion.script(shell, "/a b/it's/ssh-sidebar-cli.py"))

    def test_points_to_the_installed_plugin(self):
        home = os.path.join(self.folder, 'home')
        installed = os.path.join(home, '.config', 'terminator', 'plugins',
                                 'ssh_sidebar_lib', 'ssh-sidebar-cli.py')
        environment = {'HOME': home, 'XDG_CONFIG_HOME': ''}
        with mock.patch.dict(os.environ, environment):
            self.assertIn(cli.__file__, self.run_cli('completion', 'nushell')[1])
            os.makedirs(os.path.dirname(installed))
            with open(installed, 'w'):
                pass
            out = self.run_cli('completion', 'bash')[1]
            nushell = self.run_cli('completion', 'nushell')[1]
        self.assertIn('$("$HOME"/.config/terminator/plugins/ssh_sidebar_lib/'
                      'ssh-sidebar-cli.py __complete', out)
        self.assertIn(installed, nushell)

    def raw_completion(self, *words):
        out = io.StringIO()
        with mock.patch('sys.stdout', out), \
                mock.patch.object(cli, 'default_file', lambda: self.file):
            cli.main(['__complete', '--', *words])
        return out.getvalue()

    def test_options_show_without_typing_a_dash(self):
        def offered(*words):
            return [line.split('\t')[0] for line in
                    self.raw_completion(*words).splitlines()]
        self.assertIn('--folder', offered('list', ''))
        self.assertNotIn('--folder', offered('list', 'x'))
        self.assertNotIn('--help', offered(''))  # the commands come first

    @unittest.skipUnless(shutil.which('bash'), 'needs bash')
    def test_bash_registers_the_paths_too(self):
        cli_path = os.path.join(self.folder, 'a b', 'ssh-sidebar-cli.py')
        text = completion.script('bash', cli_path, self.folder)
        done = RUN(['bash', '-c', text + 'complete -p'], capture_output=True,
                   text=True, env=dict(os.environ, HOME=self.folder))
        for name in ('ssh-sidebar-cli.py', cli_path,
                     '~/a b/ssh-sidebar-cli.py'):
            self.assertRegex(done.stdout, r"_complete '?%s'?\n" % name,
                             done.stderr)

    @unittest.skipUnless(shutil.which('bash'), 'needs bash')
    def test_in_a_real_bash(self):
        script = '''source <("$PY" -B "$CLI" completion bash)
COMP_WORDS=(ssh-sidebar-cli.py --file "$F" connect We); COMP_CWORD=4
_ssh_sidebar_complete; printf '%s' "${COMPREPLY[0]}"'''
        done = RUN(['bash', '-c', script], capture_output=True, text=True,
                   env=dict(os.environ, PY=sys.executable, CLI=cli.__file__,
                            F=self.file, PYTHONDONTWRITEBYTECODE='1'))
        self.assertEqual(done.stdout, 'Web\\ server', done.stderr)

    @unittest.skipUnless(shutil.which('nu'), 'needs nushell')
    def test_in_a_real_nushell(self):
        path = os.path.join(self.folder, 'c.nu')
        with open(path, 'w') as handle:
            handle.write(completion.script('nushell', cli.__file__))
        with open(path + '.t', 'w') as handle:
            handle.write('source %s\nprint (nu-complete ssh-sidebar-cli '
                         '"ssh-sidebar-cli.py --file %s connect " | get value '
                         '| to json -r)\n' % (path, self.file))
        done = RUN([shutil.which('nu'), '-n', path + '.t'],
                   capture_output=True, text=True,
                   env=dict(os.environ, PYTHONDONTWRITEBYTECODE='1'))
        self.assertEqual(json.loads(done.stdout), ['db', '"Web server"'],
                         done.stderr)


class Script(helpers.TestCase):
    def test_runs_without_gtk_and_through_a_link(self):
        link = os.path.join(self.folder, 'ssh-sidebar')
        os.symlink(cli.__file__, link)
        code = ('import runpy, sys\nsys.argv = [sys.argv[1], "--help"]\n'
                'try: runpy.run_path(sys.argv[0], run_name="__main__")\n'
                'except SystemExit: pass\n'
                'print("gi" in sys.modules)')
        done = RUN([sys.executable, '-B', '-c', code, link],
                   capture_output=True, text=True, cwd=self.folder)
        self.assertIn('usage: ssh-sidebar', done.stdout, done.stderr)
        self.assertTrue(done.stdout.endswith('False\n'), done.stdout[-200:])

    def test_piped_to_a_program_that_stops_reading(self):
        path = os.path.join(self.folder, 's.json')
        store.save(path, [self.session(id=str(n), name='n%d' % n)
                          for n in range(3000)])
        done = RUN('"%s" -B "%s" --file "%s" list | head -n1' % (
            sys.executable, cli.__file__, path), shell=True,
            capture_output=True, text=True)
        self.assertNotIn('Traceback', done.stderr)


if __name__ == '__main__':
    unittest.main()
