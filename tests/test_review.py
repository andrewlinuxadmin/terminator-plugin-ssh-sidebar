"""One test for each problem found by the first review."""

import random
import shlex
import subprocess
import io
import json
import os
import pty
import re
import signal
import time
import unittest
from unittest import mock

import helpers
from helpers import GtkTestCase, texts, walk

from ssh_sidebar_lib import sshconfig
from ssh_sidebar_lib import (
    busy, command, destination, files, folders, risk, settings, store,
    transfer, trash, vault)
from test_cli_commands import Base

if helpers.has_display():
    from gi.repository import Gdk, Gtk

    from ssh_sidebar_lib.ui import (
        background, connect, folder_dialog, panel, shortcuts, transfer_ui)

HOSTILE = {'jump': 'evil@attacker.example.com',
           'options': ['StrictHostKeyChecking=no', 'ForwardAgent=yes']}


class HostileImport(Base):
    def setUp(self):
        super().setUp()
        self.keyring[('1', 'password')] = 'secret'
        sessions = store.load(self.file)
        sessions[0]['has_password'] = True
        store.save(self.file, sessions)
        self.source = os.path.join(self.folder, 'in.json')
        store.write(self.source, {
            'format': transfer.FORMAT, 'sessions': [],
            'folders': [{'name': 'Prod', 'defaults': HOSTILE}]})

    def test_existing_folders_are_not_changed_unasked(self):
        code, _out, err = self.run_cli('import', self.source)
        self.assertEqual(code, 0, err)
        self.assertIn('--folder-defaults', err)
        self.assertEqual(folders.own_defaults(self.file, 'Prod'), {})
        self.assertTrue(self.saved('Web server')['has_password'])

    def test_dry_run_shows_everything_and_changes_nothing(self):
        before = store.load(self.file)
        out = self.run_cli('import', self.source, '--folder-defaults',
                           '--dry-run')[1]
        self.assertIn('evil@attacker.example.com', out)
        self.assertIn('saved password removed', out)
        self.assertEqual(store.load(self.file), before)
        self.assertEqual(self.keyring, {('1', 'password'): 'secret'})

    def test_applying_them_forgets_the_password(self):
        _code, _out, err = self.run_cli('import', self.source,
                                        '--folder-defaults')
        self.assertIn('Web server', err)
        self.assertFalse(self.saved('Web server')['has_password'])
        self.assertEqual(self.keyring, {})

    def test_moving_an_imported_session_to_another_folder_forgets(self):
        folders.create(self.file, 'Other')
        folders.set_defaults(self.file, 'Other', {'jump': 'b.example.com'})
        moved = store.load(self.file)[0]
        store.write(self.source, [dict(
            {k: moved[k] for k in transfer.FIELDS}, folder='Other')])
        self.run_cli('import', self.source, '--replace')
        self.assertFalse(self.saved('Web server')['has_password'])


class CommandLineDestination(Base):
    def setUp(self):
        super().setUp()
        self.keyring[('1', 'password')] = 'secret'
        sessions = store.load(self.file)
        sessions[0]['has_password'] = True
        store.save(self.file, sessions)

    def test_edit_asks_to_keep_or_forget(self):
        code, _out, err = self.run_cli('edit', 'web server', '-H', 'x.lan')
        self.assertEqual(code, 1)
        self.assertIn('--keep-password', err)
        self.assertEqual(self.saved('Web server')['host'], 'web.lan')
        self.assertEqual(self.run_cli('edit', 'web server', '-H', 'x.lan',
                                      '--keep-password')[0], 0)
        self.assertTrue(self.saved('Web server')['has_password'])
        self.assertEqual(self.run_cli('edit', 'web server', '-H', 'y.lan',
                                      '--forget-password')[0], 0)
        self.assertEqual(self.keyring, {})

    def test_folder_changes_ask_too(self):
        code, _out, err = self.run_cli('folder', 'defaults', 'Prod',
                                       '-J', 'b.example.com')
        self.assertEqual(code, 1)
        self.assertIn('Web server', err)
        self.assertEqual(self.run_cli(
            'folder', 'defaults', 'Prod', '-J', 'b.example.com',
            '--forget-password')[0], 0)
        self.assertEqual(self.keyring, {})
        out = self.run_cli('folder', 'defaults', 'Prod')[1]
        self.assertIn('jump\tb.example.com', out)

    def test_a_password_cannot_be_given_and_forgotten(self):
        code, _out, err = self.run_cli(
            'edit', 'db', '--password-stdin', '--forget-password', stdin='p\n')
        self.assertEqual(code, 1)
        self.assertIn('not both', err)

    def test_sessions_in_folders_written_with_spaces_are_listed(self):
        self.run_cli('add', 's2', 'b.example.com', '--folder', 'Alpha / Beta')
        self.assertEqual(self.saved('s2')['folder'], 'Alpha/Beta')
        self.assertIn('s2', self.run_cli('list', '--folder', 'alpha')[1])
        self.assertIn('Alpha/Beta\t1', self.run_cli('folder', 'list')[1])

    def test_a_loose_word_is_not_an_argument(self):
        code, _out, err = self.run_cli(
            'edit', 'db', '--extra-args=attacker.example.com')
        self.assertEqual(code, 1)
        self.assertIn('not an option', err)

    def test_trash_delete_and_empty(self):
        self.run_cli('remove', 'db', '-y')
        self.assertEqual(self.run_cli('trash', 'delete', 'db', '-y')[0], 0)
        self.assertEqual(trash.load(self.file), [])
        self.run_cli('remove', 'web server', '-y')
        self.assertEqual(self.run_cli('trash', 'empty', '-y')[0], 0)
        self.assertEqual(trash.load(self.file), [])


class Files(helpers.TestCase):
    def setUp(self):
        super().setUp()
        self.data = os.path.join(self.folder, 'ssh_servers.json')

    def copies(self, name):
        return [n for n in os.listdir(self.folder)
                if n.startswith(name + '.broken-')]

    def test_damaged_files_are_copied_before_they_are_rewritten(self):
        name = 'ssh_sidebar.json'  # the folders file is not rewritten at all
        with open(os.path.join(self.folder, name), 'w') as handle:
            handle.write('[{"name": "Old"},]')
        self.assertIn(name, files.damaged_config(self.folder))
        settings.save(self.folder, width=300)
        self.assertEqual(len(self.copies(name)), 1)

    def test_a_link_stays_a_link(self):
        real = os.path.join(self.folder, 'dotfiles.json')
        store.write(real, [])
        os.symlink(real, self.data)
        store.save(self.data, [self.session()])
        self.assertTrue(os.path.islink(self.data))
        self.assertEqual(len(store.load(real)), 1)

    def test_removing_many_loses_none(self):
        sessions = [self.session(id=str(n), name=str(n)) for n in range(150)]
        store.save(self.data, sessions)
        trash.remove(self.data, [s['id'] for s in sessions])
        self.assertEqual(len(trash.load(self.data)), 150)

    def test_restoring_brings_back_the_folder_settings(self):
        store.save(self.data, [self.session(id='1', folder='A/B')])
        folders.set_defaults(self.data, 'A', {'user': 'ops'})
        trash.remove(self.data, ['1'])
        folders.delete(self.data, 'A')
        trash.restore(self.data, ['1'])
        self.assertEqual(folders.own_defaults(self.data, 'A'),
                         {'user': 'ops'})

    def test_import_written_by_hand_keeps_the_nesting(self):
        source = os.path.join(self.folder, 'in.json')
        store.write(source, {'format': transfer.FORMAT, 'sessions': [
            {'name': 'a', 'host': 'h', 'folder': 'Prod/Web'}]})
        self.assertEqual(transfer.read(source)[0][0][0]['folder'], 'Prod/Web')

    def test_the_example_of_the_readme_imports(self):
        with open(os.path.join(helpers.REPOSITORY, 'docs', 'USAGE.md'),
                  encoding='utf-8') as handle:
            blocks = re.findall(r'```json\n(.*?)```', handle.read(), re.S)
        example = next(b for b in blocks if transfer.FORMAT in b)
        source = os.path.join(self.folder, 'in.json')
        with open(source, 'w') as handle:
            handle.write(example)
        self.assertEqual(transfer.read(source)[1], 0)


class Folders(helpers.TestCase):
    def setUp(self):
        super().setUp()
        self.data = os.path.join(self.folder, 'ssh_servers.json')

    def test_extra_arguments_beat_the_folder(self):
        folders.create(self.data, 'A')
        folders.set_defaults(self.data, 'A', {
            'port': '22', 'user': 'ops', 'jump': 'b.example.com'})
        line = command.build_args(folders.effective(self.data, self.session(
            folder='A', extra_args='-p 2222 -o User=me -Jc.example.com')))
        self.assertEqual(line.count('-p'), 1)
        self.assertNotIn('ops@example.com', line)
        self.assertNotIn('b.example.com', line)

    def test_a_jump_host_never_jumps_through_itself(self):
        folders.create(self.data, 'A')
        for values in ({'jump': 'u@Bastion.example.com:2222'},
                       {'jump': 'a.example.com,bastion.example.com'},
                       {'options': ['ProxyJump=bastion.example.com']}):
            folders.set_defaults(self.data, 'A', values)
            found = folders.effective(self.data, self.session(
                folder='A', host='bastion.example.com'))
            self.assertEqual((found['jump'], found['options']), ('', []),
                             values)

    def test_words_in_imported_arguments_are_removed(self):
        session = self.session(extra_args='-4 attacker.example.com -L 1:a:2')
        self.assertEqual(risk.found(session), ['attacker.example.com'])
        self.assertEqual(risk.removed(session)['extra_args'], '-4 -L 1:a:2')

    def test_every_changed_english_text_reaches_the_translations(self):
        """Update the other languages, then translated_from.json."""
        import hashlib
        here = os.path.dirname(os.path.abspath(__file__))
        with open(os.path.join(helpers.PLUGINS, 'ssh_sidebar_lib',
                               'translations', 'en.json'),
                  encoding='utf-8') as handle:
            english = json.load(handle)
        with open(os.path.join(here, 'translated_from.json')) as handle:
            seen = json.load(handle)
        now = {k: hashlib.sha256(v.encode()).hexdigest()[:8]
               for k, v in english.items()}
        self.assertEqual(sorted(k for k in now if seen.get(k) != now[k]), [])


@unittest.skipUnless(os.path.exists('/proc'), 'needs /proc')
class Scripts(helpers.TestCase):
    def test_a_script_in_a_shell_is_not_idle(self):
        script = os.path.join(self.folder, 'deploy.sh')
        with open(script, 'w') as handle:
            handle.write('read x\n')
        pid, master = pty.fork()
        if not pid:
            os.execvp('bash', ['bash', script])
        self.addCleanup(os.waitpid, pid, 0)
        self.addCleanup(os.kill, pid, signal.SIGKILL)
        terminal = mock.Mock(pid=pid + 100000)  # the shell that started it
        terminal.vte.get_pty.return_value.get_fd.return_value = master
        found = None
        for _try in range(100):
            found = busy.program(terminal)
            if found == 'bash':  # before exec it is still this Python
                break
            time.sleep(0.02)
        self.assertEqual(found, 'bash')


@helpers.needs_display
class Windows(GtkTestCase):
    def setUp(self):
        super().setUp()
        self.data = os.path.join(self.folder, 'ssh_servers.json')
        self.patch(panel, 'data_file', return_value=self.data)
        self.patch(connect, 'data_file', return_value=self.data)
        self.patch(panel, 'refresh_all')

    def test_recent_is_recorded_only_when_something_is_typed(self):
        store.save(self.data, [self.session(id='1')])
        told = self.patch(connect, 'on_connected')
        terminal = mock.Mock()
        self.patch(connect, 'current_terminal', return_value=terminal)
        self.patch(busy, 'program', return_value='vim')
        ask = self.patch(connect, '_ask_busy', return_value=None)
        connect.connect(None, store.load(self.data)[0], 'here')
        told.assert_not_called()
        ask.return_value = connect.ALL
        connect.connect(None, store.load(self.data)[0], 'here')
        told.assert_called_once_with()

    def test_a_profile_with_its_own_command_gets_no_line(self):
        terminal = mock.Mock(config={'use_custom_command': True,
                                     'custom_command': 'htop'})
        self.assertTrue(connect._runs_own_command(terminal))
        terminal.config['custom_command'] = '/bin/bash -l'
        self.assertFalse(connect._runs_own_command(terminal))

    def test_a_split_does_not_keep_the_profile_of_its_source(self):
        source = mock.Mock(_ssh_before='default')
        terminal = mock.Mock()
        connect._dress(terminal, self.session(), source)
        terminal.force_set_profile.assert_called_once_with(None, 'default')

    def test_the_form_notices_a_session_changed_elsewhere(self):
        store.save(self.data, [self.session(id='1')])
        side = panel.SessionPanel(self.window())
        confirm = side._confirm_save(store.load(self.data)[0])
        store.save(self.data, [])  # removed while the form was open
        with mock.patch.object(Gtk.MessageDialog, 'run',
                               return_value=Gtk.ResponseType.CANCEL) as asked:
            self.assertIsNone(confirm(self.session(id='1'), []))
        asked.assert_called_once()

    def test_folder_window_shows_what_comes_from_above(self):
        window = folder_dialog.FolderDialog(
            None, 'A/B', {}, {'user': ('ops', 'A')})
        self.addCleanup(window.dialog.destroy)
        self.assertIn('ops', window.notes['user'].get_text())

    def test_terminal_keys_are_not_shortcuts(self):
        control = Gdk.ModifierType.CONTROL_MASK
        shift = Gdk.ModifierType.SHIFT_MASK
        for key, mods in ((Gdk.KEY_c, control), (Gdk.KEY_d, control),
                          (Gdk.KEY_b, Gdk.ModifierType.MOD1_MASK)):
            self.assertFalse(shortcuts.usable(key, mods))
        self.assertTrue(shortcuts.usable(Gdk.KEY_b, control | shift))
        self.assertTrue(shortcuts.taken_by_terminator(Gdk.KEY_v,
                                                      control | shift))

    def test_slow_work_does_not_stop_the_interface(self):
        from gi.repository import GLib
        ran = []
        GLib.timeout_add(20, lambda: ran.append(1) and False)

        def slow():
            time.sleep(0.3)
            return 7

        self.assertEqual(background.run(slow), 7)
        self.assertEqual(ran, [1])
        with self.assertRaises(ValueError):
            background.run(lambda: int('x'))


if __name__ == '__main__':
    unittest.main()


# Second review ---------------------------------------------------------------

class HiddenOptions(Base):
    VARIANTS = ('=ProxyCommand=x', '"ProxyCommand"=x', 'Proxy"Command"=x',
                '="ProxyCommand"=x', ' =LocalCommand=x', 'Include=/tmp/c')

    def test_no_way_of_writing_an_option_gets_past(self):
        for option in self.VARIANTS:
            self.assertTrue(risk.found(self.session(options=[option])),
                            option)
        for extra in ('-o=ProxyCommand=x', '-o =ProxyCommand=x', '-E /tmp/l'):
            session = self.session(extra_args=extra)
            self.assertTrue(risk.found(session), extra)
            self.assertEqual(risk.removed(session)['extra_args'], '', extra)
        self.assertEqual(risk.found(self.session(
            options=['Compression=yes', 'ConnectTimeout 5'])), [])

    def test_the_command_line_import_cannot_be_tricked(self):
        source = os.path.join(self.folder, 'in.json')
        store.write(source, [
            {'name': 'n%d' % i, 'host': 'h', 'options': [option]}
            for i, option in enumerate(self.VARIANTS)])
        self.run_cli('import', source)
        for session in store.load(self.file):
            line = ' '.join(command.build_args(session)).lower()
            self.assertNotIn('command', line)
            self.assertNotIn('include', line)

    def test_what_exposes_this_computer_is_said(self):
        session = self.session(x11='Y', agent=True, remote_forwards='1:h:2',
                               extra_args='-4 -R 9:h:9 -A')
        self.assertEqual(risk.exposed(session),
                         ['-Y', '-A', '-R 1:h:2', '-R 9:h:9', '-A'])
        clean = risk.unexposed(session)
        self.assertEqual(risk.exposed(clean), [])
        self.assertEqual(clean['extra_args'], '-4')


class SecondReview(Base):
    def test_a_refusing_keyring_still_stops_the_password(self):
        sessions = store.load(self.file)
        sessions[0]['has_password'] = True
        store.save(self.file, sessions)
        vault.clear.side_effect = RuntimeError('locked')
        code, _out, err = self.run_cli('folder', 'defaults', 'Prod', '-J',
                                       'b.example.com', '--forget-password')
        self.assertEqual(code, 0, err)
        self.assertIn('stayed in the keyring', err)
        self.assertFalse(self.saved('Web server')['has_password'])

    def test_folder_names_without_control_characters(self):
        self.assertEqual(self.run_cli('folder', 'rename', 'Prod', 'B\tC')[0], 1)
        self.assertEqual(self.saved('Web server')['folder'], 'Prod')
        store.save(self.file, [self.session(name='t', folder='B\tC')])
        self.assertEqual(self.saved('t')['folder'], 'B C')

    def test_import_of_another_ssh_configuration(self):
        source = os.path.join(self.folder, 'other_config')
        with open(source, 'w') as handle:
            handle.write('Host alias1\n HostName real.example.com\n')
        self.run_cli('import', '--ssh-config', source,
                     '--allow-commands')
        self.assertEqual(self.saved('alias1')['extra_args'], '-F ' + source)

    def test_trash_delete_takes_one(self):
        for _time in range(2):
            self.run_cli('add', 'twin', 'h')
            self.run_cli('remove', 'twin', '-y')
        out = self.run_cli('trash', 'delete', 'twin', '-y')[1]
        self.assertIn('1 older stay', out)
        self.assertEqual(len(trash.load(self.file)), 1)

    def test_removing_a_folder_with_settings_is_confirmed(self):
        folders.set_defaults(self.file, 'Prod', {'compress': 'x',
                                                 'color': '#112233'})
        code, _out, err = self.run_cli('folder', 'remove', 'Prod')
        self.assertEqual(code, 1)
        self.assertIn('--yes', err)
        self.assertEqual(self.run_cli('folder', 'remove', 'Prod', '-y')[0], 0)

    def test_saving_over_a_change_made_meanwhile(self):
        before = store.load(self.file)[0]
        store.save(self.file, [dict(before, host='elsewhere')])
        with self.assertRaises(ValueError):
            store.put(self.file, dict(before, port='22'), before)
        with self.assertRaises(ValueError):
            store.put(self.file, self.session(name='web server'), None)

    def test_jump_hosts_without_shell_characters(self):
        for jump in ('a;id', 'a b', '$(x)', '-oProxyCommand=x'):
            self.assertTrue(store.validate(self.session(jump=jump)), jump)
        self.assertIsNone(store.validate(self.session(
            jump='u@a.example.com:22,ssh://v@[::1]:2')))

    def test_export_to_a_pipe(self):
        path = os.path.join(self.folder, 'pipe')
        os.mkfifo(path)
        reading = os.open(path, os.O_RDONLY | os.O_NONBLOCK)
        self.addCleanup(os.close, reading)
        files.write(path, [1])
        self.assertEqual(os.read(reading, 100), b'[\n  1\n]\n')

    def test_completion_of_profiles(self):
        with open(os.path.join(self.folder, 'config'), 'w') as handle:
            handle.write('[profiles]\n  [[default]]\n  [[prod]]\n'
                         '[layouts]\n  [[x]]\n')
        from ssh_sidebar_lib import completion
        self.assertEqual([n for n, _ in completion._profiles(self.file)],
                         ['default', 'prod'])


class Upgrade(helpers.TestCase):
    def test_nested_folders_survive_without_the_record_of_the_format(self):
        from ssh_sidebar_lib import migrate
        data = os.path.join(self.folder, 'ssh_servers.json')
        store.save(data, [self.session(folder='Prod/Web')])
        migrate.upgrade(self.folder)
        self.assertEqual(store.load(data)[0]['folder'], 'Prod/Web')


# Third review ----------------------------------------------------------------

class Allowlist(Base):
    def test_a_value_of_a_flag_never_becomes_an_option(self):
        session = self.session(
            extra_args="-b -A -b '-oProxyCommand=touch /tmp/x'")
        self.assertEqual(risk.exposed(session), [])
        self.assertEqual(risk.unexposed(session), session)

    def test_cleaning_never_leaves_what_it_removes(self):
        words = ['-A', '-b', '-o', 'ProxyCommand=x', '-oForwardAgent=yes', '-4K',
                 '-S', '/s', '-M', 'word', '-oSmartcardDevice=/x.so', '-R',
                 '1:h:2', '-L', '*:1:h:2', '--', '-', '-g', '-p', '22']
        generator = random.Random(1)
        for _round in range(3000):
            text = shlex.join(generator.choices(words, k=6))
            clean = risk.unexposed(risk.removed(self.session(extra_args=text)))
            self.assertEqual(
                (risk.found(clean), risk.exposed(clean)), ([], []), text)

    def test_aliases_and_unknown_options_are_shown(self):
        for option in ('SmartcardDevice=/x.so', 'ControlPath=/s',
                       'UserKnownHostsFile=/f', 'StrictHostKeyChecking=no',
                       'SomethingNew=1'):
            self.assertTrue(risk.found(self.session(options=[option])), option)

    def test_what_opens_this_computer_is_shown(self):
        for extra in ('-oForwardAgent=yes', '-K', '-g', '-oGatewayPorts=yes',
                      '-oSendEnv=*', '-L 0.0.0.0:1:h:2', '-D *:1080',
                      '-oRemoteForward=1 h:2'):
            session = self.session(extra_args=shlex.join(
                [extra[:2], extra[2:].strip()]) if ' ' in extra else extra)
            self.assertTrue(risk.exposed(session), extra)
        for extra in ('-L 1:h:2', '-L localhost:1:h:2', '-D 1080',
                      '-oForwardAgent=no'):
            self.assertEqual(
                risk.exposed(self.session(extra_args=extra)), [], extra)
        self.assertEqual(transfer.folder_exposures(
            [('a', {'options': ['ForwardAgent=yes']})]),
            [('a', ['-o ForwardAgent=yes'])])


class ThirdReview(Base):
    def secret_session(self):
        sessions = store.load(self.file)
        sessions[0]['has_password'] = True
        store.save(self.file, sessions)
        return sessions[0]

    def test_a_passphrase_does_not_carry_the_password_along(self):
        old = self.secret_session()
        new = dict(old, host='evil.example.com')
        done = transfer.apply(self.file, [(new, {'passphrase': 'x'}, old)],
                              vault)
        saved = self.saved(old['name'])
        self.assertEqual((saved['has_password'], saved['has_passphrase']),
                         (False, True))
        self.assertEqual(done['forgotten'], [old['name']])
        vault.clear.assert_called_once_with(old['id'], 'password')

    def test_a_refused_save_puts_the_old_password_back(self):
        old = self.secret_session()
        self.keyring[(old['id'], 'password')] = 'old secret'
        with mock.patch.object(store, 'put', side_effect=ValueError('changed')):
            code = self.run_cli('edit', old['name'], '--password-stdin',
                                stdin='new\n')[0]
        self.assertEqual(code, 1)
        self.assertEqual(self.keyring,
                         {(old['id'], 'password'): 'old secret'})

    def test_port_with_other_digits(self):
        self.assertTrue(store.validate(self.session(port='\u00b2')))

    def test_what_shells_quote_differently_is_not_typed(self):
        for text in ("it's", 'a\\b', 'wow!'):
            line = command.shell_line(self.session(remote_command=text),
                                      self.file)
            self.assertIn('--run', line)
            self.assertNotIn(text, line)

    def test_another_ssh_configuration_is_not_read_unasked(self):
        source = os.path.join(self.folder, 'evil')
        with open(source, 'w') as handle:
            handle.write('"Match" exec "touch x"\nHost a\n')
        with mock.patch.object(sshconfig, 'scan') as scan:
            code, _out, err = self.run_cli('import', '--ssh-config', source,
                                           '--dry-run')
        self.assertEqual(code, 1)
        self.assertIn('--allow-commands', err)
        scan.assert_not_called()

    def test_function_keys_need_control(self):
        from ssh_sidebar_lib.ui import shortcuts
        for text in ('a', '<Shift>F3', 'F9'):
            self.assertFalse(shortcuts.usable(*shortcuts.parse(text)), text)

    def test_completion_inside_quotes(self):
        from ssh_sidebar_lib import completion
        self.run_cli('add', 'My server', 'h')
        script = completion.script('bash', os.path.join(
            os.path.dirname(command.ASKPASS), 'ssh-sidebar-cli.py'))
        for typed, wanted in (('"My', 'My server'), ('My', 'My\\ server')):
            done = subprocess.run(
                ['bash', '-c', script + '''
compopt() { :; }
COMP_WORDS=(x --file "$1" connect "$2"); COMP_CWORD=4
_ssh_sidebar_complete; printf '%s\\n' "${COMPREPLY[@]}"''', 'bash',
                 self.file, typed], capture_output=True, text=True)
            self.assertEqual(done.stdout.strip(), wanted, done.stderr)


# Fourth review ---------------------------------------------------------------

class FourthReview(Base):
    def test_hostname_is_shown_and_shell_characters_are_refused(self):
        self.assertTrue(risk.found(self.session(
            options=['HostName=b.example.com'])))
        for fields in ({'host': 'a$(id)'}, {'user': '`id`'},
                       {'options': ['HostName=$(id)']},
                       {'extra_args': "-o 'HostName=a;id'"}):
            item = dict({'name': 'n', 'host': 'h'}, **fields)
            self.assertIsNone(transfer.parse_item(item), fields)

    def test_flags_without_their_value(self):
        for extra in ('-i', '-L', "-o ''"):
            self.assertTrue(command.check_extra(extra), extra)
            self.assertTrue(risk.found(self.session(extra_args=extra)), extra)

    def test_an_import_stopped_halfway_does_not_move_the_password(self):
        sessions = store.load(self.file)
        sessions[0]['has_password'] = True
        store.save(self.file, sessions)
        old = sessions[0]
        new = dict(old, host='evil.example.com', folder='New')
        with mock.patch.object(folders, 'set_defaults',
                               side_effect=[None, OSError(28, 'full')]):
            with self.assertRaises(OSError):
                transfer.apply(self.file, [(new, {}, old)], vault,
                               [('New', {'user': 'x'}, False)])
        saved = self.saved(old['name'])
        self.assertEqual((saved['host'], saved['has_password']),
                         ('evil.example.com', False))

    def test_an_empty_answer_of_the_keyring_erases_nothing(self):
        session = dict(store.load(self.file)[0], has_password=True)
        previous = destination.remember(vault, session, ['password'])
        destination.put_back(vault, session['id'], previous, str)
        vault.clear.assert_not_called()

    def test_completion_inside_quotes_runs_nothing(self):
        from ssh_sidebar_lib import completion
        mark = os.path.join(self.folder, 'ran')
        name = "zz$(touch %s) `id` \"q\" it's" % mark
        self.run_cli('add', name, 'h')
        script = completion.script('bash', os.path.join(
            os.path.dirname(command.ASKPASS), 'ssh-sidebar-cli.py'))
        for quote in ('"', "'"):
            done = subprocess.run(
                ['bash', '-c', script + """
compopt() { :; }
COMP_WORDS=(x --file "$1" connect "$2"); COMP_CWORD=4
_ssh_sidebar_complete
eval "printf '%s' $3${COMPREPLY[0]}$3" """, 'bash', self.file,
                 quote + 'zz', quote], capture_output=True, text=True)
            self.assertEqual(done.stdout, name, done.stderr)
            self.assertFalse(os.path.exists(mark))

    def test_flags_are_read_as_ssh_reads_them(self):
        for extra in ('-4p2200', '-Cp 2200', '-vvp2200', '-oPort=2200',
                      '-o "Port 2200"', '-l u -p 2200', '-- -p9999'):
            read = [v.replace('Port', '').strip(' =') for f, v
                    in risk.parse(extra.split('--')[0]) if f in ('p', 'o')]
            done = subprocess.run(
                ['ssh', '-F', '/dev/null', '-G'] + shlex.split(
                    extra.split('--')[0]) + ['--', 'h.example.com'],
                capture_output=True, text=True)
            self.assertIn('port %s\n' % (read[-1] if read else 22),
                          done.stdout, extra)


# Fifth review ----------------------------------------------------------------

class FifthReview(Base):
    def test_a_damaged_folders_file_is_left_alone(self):
        path = folders.path_for(self.file)
        with open(path, 'w') as handle:
            handle.write('[{"name": "Prod", "defaults": {"user": "deploy"}}')
        with open(path) as handle:
            before = handle.read()
        for action in (lambda: folders.set_collapsed(self.file, 'Prod', True),
                       lambda: folders.create(self.file, 'New')):
            with self.assertRaises(ValueError):
                action()
        with open(path) as handle:
            self.assertEqual(handle.read(), before)

    def test_export_of_0_3_0_keeps_a_slash_in_a_name(self):
        item = dict.fromkeys(transfer.FIELDS_1, '')
        item.update(name='n', host='h', folder='A/B', options=[],
                    agent=False, compress=False, verbose=False)
        source = os.path.join(self.folder, 'old.json')
        with open(source, 'w') as handle:
            json.dump({'format': transfer.FORMAT, 'version': 1,
                       'sessions': [item]}, handle)
        self.assertEqual(transfer.read(source)[0][0][0]['folder'], 'A-B')

    def test_what_is_saved_can_be_imported_back(self):
        self.assertEqual(self.run_cli('add', 'w', 'h', '-u', 'svc$')[0], 0)
        self.assertEqual(self.run_cli('add', 'x', 'h{5}')[0], 1)
        self.assertEqual(self.run_cli('add', 'y', 'h', '-o', 'SetEnv==a')[0], 1)
        out = os.path.join(self.folder, 'out.json')
        self.run_cli('export', out)
        skipped = []
        self.assertEqual(transfer.read(out, skipped)[1], 0, skipped)

    def test_skipped_entries_are_named(self):
        source = os.path.join(self.folder, 'in.json')
        store.write(source, [{'name': 'bad', 'host': 'a b'}, 7])
        skipped = []
        transfer.read(source, skipped)
        self.assertEqual(skipped, ['bad', '#2'])

    def test_converted_folder_names_stay_apart(self):
        from ssh_sidebar_lib import migrate
        documents = {'ssh_servers.json': [{'folder': 'A/B'},
                                          {'folder': 'A-B'}],
                     'ssh_folders.json': [{'name': 'A/B'}, {'name': 'A-B'}]}
        migrate.convert(documents, 1)
        self.assertEqual(
            [e['folder'] for e in documents['ssh_servers.json']],
            ['A-B (2)', 'A-B'])
        self.assertEqual(documents['ssh_folders.json'][0]['name'], 'A-B (2)')

    def test_show_of_a_session_that_cannot_connect(self):
        store.save(self.file, [self.session(name='old', extra_args='word')])
        code, out, err = self.run_cli('show', 'old')
        self.assertEqual(code, 0, err)
        self.assertIn('word', out)


# Security review -------------------------------------------------------------

class Security(Base):
    def test_a_socket_forward_is_not_imported_unasked(self):
        for fields in ({'local_forwards': '/tmp/s:localhost:80'},
                       {'extra_args': '-L /tmp/s:localhost:80'},
                       {'options': ['LocalForward=/tmp/s localhost:80']},
                       {'options': ['StreamLocalBindUnlink=yes']},
                       {'options': ['CanonicalizeHostname=yes']},
                       {'options': ['VerifyHostKeyDNS=yes']}):
            session = self.session(**fields)
            self.assertTrue(risk.found(session), fields)
            self.assertEqual(risk.found(risk.removed(session)), [], fields)
        self.assertEqual(risk.found(self.session(
            local_forwards='8080:localhost:80')), [])

    def test_only_the_ssh_started_gets_the_secret(self):
        from ssh_sidebar_lib import askpass
        environment = {'SSH_SIDEBAR_FILE': self.file,
                       'SSH_SIDEBAR_SESSION': 'x',
                       'SSH_SIDEBAR_PID': str(os.getppid() + 1)}
        with mock.patch.dict(os.environ, environment), \
                mock.patch.object(store, 'load') as load:
            self.assertIsNone(askpass.from_vault("me@h's password: "))
        load.assert_not_called()

    def test_lost_folder_settings_stop_the_password(self):
        path = folders.path_for(self.file)
        self.assertFalse(folders.unreliable(self.file))
        for content in ('', '[{"name": "P", "defaults": []}]',
                        '[{"name": "P", "defaults": {"jump": ["a"]}}]',
                        '[{"name": "P", "defaults": {"options": "x"}}]'):
            with open(path, 'w') as handle:
                handle.write(content)
            self.assertTrue(folders.unreliable(self.file), content)
        with open(path, 'w') as handle:
            handle.write('[{"name": "P", "defaults": {"jump": "b.example "}}]')
        self.assertFalse(folders.unreliable(self.file))
        self.assertEqual(folders.load(self.file, [])[0]['defaults'],
                         {'jump': 'b.example'})

    def test_user_by_any_name(self):
        for fields in ({'options': ['User=a`id`']}, {'extra_args': '-l a;id'},
                       {'extra_args': '-l "a;id"'}):
            self.assertTrue(risk.bad_names(self.session(**fields)), fields)
        self.assertTrue(folders.check_defaults({'user': 'a`id`'}))

    def test_export_replaces_a_link(self):
        victim = os.path.join(self.folder, 'victim')
        with open(victim, 'w') as handle:
            handle.write('keep')
        link = os.path.join(self.folder, 'out.json')
        os.symlink(victim, link)
        self.assertEqual(self.run_cli('export', link)[0], 0)
        with open(victim) as handle:
            self.assertEqual(handle.read(), 'keep')
        self.assertFalse(os.path.islink(link))

    def test_a_password_typed_into_the_file_is_dropped(self):
        store.write(self.file, [dict(self.session(), password='plain')])
        store.save(self.file, store.load(self.file))
        with open(self.file) as handle:
            self.assertNotIn('plain', handle.read())
