"""Folders inside folders, and the defaults they give to their sessions."""

import json
import os
import unittest

import helpers
from helpers import GtkTestCase, pump, texts
from ssh_sidebar_lib import command, folders, store, transfer
from ssh_sidebar_lib.ui import tree


class Case(helpers.TestCase):
    def setUp(self):
        super().setUp()
        self.data = os.path.join(self.folder, 'ssh_servers.json')
        store.save(self.data, [
            self.session(id='1', name='web', folder='Prod/Web'),
            self.session(id='2', name='db', folder='Prod'),
            self.session(id='3', name='other', folder='Prod2')])

    def listed(self):
        return folders.load(self.data, store.load(self.data))

    def names(self):
        return [f['name'] for f in self.listed()]

    def folder_of(self, session_id):
        return store.find(store.load(self.data), session_id)['folder']

    def opened(self):
        return [f['name'] for f in self.listed() if not f['collapsed']]


class Paths(Case):
    def test_parents_exist_and_come_first(self):
        folders.create(self.data, ' Prod / Web / Eu ')
        self.assertEqual(self.names(),
                         ['Prod', 'Prod/Web', 'Prod/Web/Eu', 'Prod2'])

    def test_a_new_folder_takes_the_parent_as_written(self):
        folders.create(self.data, 'PROD/api')
        self.assertIn('Prod/api', self.names())

    def test_rename_moves_what_is_inside(self):
        self.assertFalse(folders.rename(self.data, 'Prod', 'Prod/Web/x'))
        self.assertFalse(folders.rename(self.data, 'Prod', 'prod2'))
        self.assertTrue(folders.rename(self.data, 'Prod', 'Sites/Live'))
        self.assertEqual(self.folder_of('1'), 'Sites/Live/Web')
        self.assertEqual(self.folder_of('3'), 'Prod2')  # only a prefix
        self.assertIn('Sites', self.names())

    def test_delete_sends_everything_up(self):
        folders.create(self.data, 'Prod/Web/Eu')
        folders.delete(self.data, 'Prod/Web')
        self.assertEqual(self.folder_of('1'), 'Prod')
        self.assertEqual(self.names(), ['Prod', 'Prod/Eu', 'Prod2'])
        folders.delete(self.data, 'Prod')
        self.assertEqual((self.folder_of('1'), self.folder_of('2')), ('', ''))
        self.assertEqual(self.names(), ['Eu', 'Prod2'])

    def test_one_branch_open(self):
        folders.keep_one_open(self.data)
        self.assertEqual(self.opened(), ['Prod', 'Prod/Web'])
        folders.set_all_collapsed(self.data, True, 'Prod2')
        self.assertEqual(self.opened(), ['Prod2'])

    def test_rows(self):
        def shown(search=''):
            return [(item['name'] if kind == 'session' else item)
                    for kind, item, _flag in tree.rows(
                        store.load(self.data), self.listed(), search)]

        self.assertEqual(shown(), ['Prod', 'db', 'Prod/Web', 'web', 'Prod2',
                                   'other', None])
        folders.set_collapsed(self.data, 'Prod', True)
        self.assertEqual(shown(), ['Prod', 'Prod2', 'other', None])
        self.assertEqual(shown('web'), ['Prod', 'Prod/Web', 'web'])


class Defaults(Case):
    def test_nearest_folder_wins_and_own_values_stay(self):
        folders.set_defaults(self.data, 'Prod', {
            'user': 'ops', 'port': '2200', 'jump': 'j.example.com'})
        folders.set_defaults(self.data, 'Prod/Web', {'user': 'www'})
        session = store.find(store.load(self.data), '1')
        result = folders.effective(self.data, session)
        self.assertEqual((result['user'], result['port']), ('www', '2200'))
        args = command.build_args(dict(result, port='22'))
        self.assertIn('www@example.com', args)
        jump = folders.effective(self.data,
                                 dict(session, host='j.example.com'))
        self.assertEqual(jump['jump'], '')

    def test_kept_by_rename_and_collapse(self):
        folders.set_defaults(self.data, 'Prod', {'user': 'ops'})
        folders.set_collapsed(self.data, 'Prod', True)
        folders.rename(self.data, 'Prod', 'Live')
        self.assertEqual(folders.own_defaults(self.data, 'Live'),
                         {'user': 'ops'})

    def test_checked(self):
        self.assertIsNone(folders.check_defaults({'port': '22'}))
        self.assertTrue(folders.check_defaults({'port': 'x'}))
        self.assertTrue(folders.check_defaults({'user': '-oProxyCommand=x'}))
        self.assertTrue(folders.check_defaults({'color': 'red'}))

    def test_export_and_import(self):
        folders.set_defaults(self.data, 'Prod', {'user': 'ops'})
        sessions = store.load(self.data)
        data, _missing = transfer.build(
            sessions, folder_list=transfer.folder_defaults(self.data,
                                                           sessions))
        source = os.path.join(self.folder, 'export.json')
        with open(source, 'w') as handle:
            json.dump(data, handle)
        other = os.path.join(self.folder, 'new', 'ssh_servers.json')
        items, _invalid = transfer.read(source)
        transfer.apply(other, transfer.plan([], items, None)[0], None)
        transfer.apply(other, [], None, transfer.new_defaults(
            transfer.read_folder_defaults(source), other))
        self.assertEqual(folders.own_defaults(other, 'Prod'), {'user': 'ops'})


@helpers.needs_display
class Windows(GtkTestCase):
    def test_folder_defaults_window(self):
        from gi.repository import Gtk
        from ssh_sidebar_lib.ui import folder_dialog
        window = folder_dialog.FolderDialog(None, 'Prod', {'user': 'ops',
                                                           'color': '#3584e4'})
        self.addCleanup(window.dialog.destroy)
        saved = []
        errors = self.patch(folder_dialog, 'show_error')
        window.widgets['port'].set_text('nope')
        answers = [Gtk.ResponseType.OK, Gtk.ResponseType.OK]

        def answer():
            if len(answers) == 1:
                window.widgets['port'].set_text('2222')
            return answers.pop()

        self.patch(window.dialog, 'run', side_effect=answer)
        window.run(saved.append)
        errors.assert_called_once()
        self.assertEqual((saved[0]['user'], saved[0]['port'],
                          saved[0]['color']), ('ops', '2222', '#3584e4'))

    def test_menu_entries_work(self):
        from ssh_sidebar_lib.ui import panel
        data = os.path.join(self.folder, 'ssh_servers.json')
        store.save(data, [self.session(name='a', folder='A')])
        self.patch(panel, 'data_file', return_value=data)
        self.patch(panel, 'refresh_all')
        side = panel.SessionPanel(self.window())
        self.patch(panel.SessionPanel, '_ask_name',
                   side_effect=['A/B', 'A', None])
        errors = self.patch(panel, 'show_error')
        side.add_subfolder('A')
        side.add_subfolder('A')
        side.add_subfolder('A')
        errors.assert_called_once()
        dialog = self.patch(panel, 'FolderDialog')
        side.folder_defaults('A')
        dialog.return_value.run.call_args[0][0]({'user': 'x'})
        self.assertEqual(folders.own_defaults(data, 'A'), {'user': 'x'})


@helpers.needs_display
class Inherited(GtkTestCase):
    """The form shows what the folders give, and from which one."""

    def setUp(self):
        super().setUp()
        self.data = os.path.join(self.folder, 'ssh_servers.json')
        store.save(self.data, [self.session(folder='Prod/Web'),
                               self.session(name='b', folder='Lab')])
        folders.set_defaults(self.data, 'Prod', {'user': 'ops',
                                                 'color': '#3584e4'})
        folders.set_defaults(self.data, 'Prod/Web', {'port': '2200'})

    def form(self, **fields):
        from ssh_sidebar_lib.ui import dialog
        form = dialog.SessionDialog(
            None, self.session(**fields), ['Lab', 'Prod', 'Prod/Web'],
            lambda folder, host: folders.inherited(self.data, folder, host))
        self.addCleanup(form.dialog.destroy)
        return form

    def shown(self, form):
        return {field: note.get_text()
                for field, note in form.notes.items() if note.get_visible()}

    def test_notes_summary_and_preview(self):
        form = self.form(folder='Prod/Web')
        self.assertEqual(self.shown(form), {
            'user': '↳ From the folder “Prod”: ops',
            'color': '↳ From the folder “Prod”: Blue',
            'port': '↳ From the folder “Prod/Web”: 2200'})
        self.assertIn('User (Prod)', form.summary.get_text())
        self.assertIn('-p 2200', form.preview.get_text())
        self.assertIn('ops@example.com', form.preview.get_text())
        self.assertEqual(form.read()['user'], '')  # not copied into it

    def test_own_value_and_changing_folder(self):
        form = self.form(folder='Prod/Web')
        form.widgets['user'].set_text('me')
        self.assertEqual(self.shown(form)['user'],
                         'Replaces “ops” of the folder “Prod”')
        self.assertNotIn('User', form.summary.get_text())
        self.assertIn('me@example.com', form.preview.get_text())
        form.widgets['folder'].set_active_id('Lab')
        self.assertEqual(self.shown(form), {})
        self.assertFalse(form.summary.get_visible())


class Options(helpers.TestCase):
    """The -o options add up along the folders; the nearest wins."""

    def setUp(self):
        super().setUp()
        self.data = os.path.join(self.folder, 'ssh_servers.json')
        store.save(self.data, [self.session(folder='A/B')])
        folders.set_defaults(self.data, 'A', {'options': [
            'Compression=yes', 'ConnectTimeout=5', 'SendEnv=LANG',
            'ProxyJump=far', 'Port=1111']})
        folders.set_defaults(self.data, 'A/B', {
            'port': '2200', 'options': ['ConnectTimeout=9', 'SendEnv=TZ']})

    def effective(self, **fields):
        return folders.effective(self.data,
                                 self.session(folder='A/B', **fields))

    def test_added_up_and_nearest_wins(self):
        result = self.effective()
        # The port of the nearer folder replaces the -o Port of the farther
        self.assertEqual(result['port'], '2200')
        self.assertEqual(result['options'], [
            'ConnectTimeout=9', 'SendEnv=TZ', 'Compression=yes',
            'SendEnv=LANG', 'ProxyJump=far'])

    def test_the_session_is_the_nearest(self):
        result = self.effective(
            jump='near', options=['compression=no', 'Port=22'])
        self.assertEqual(result['port'], '')
        self.assertEqual(result['options'], [
            'compression=no', 'Port=22', 'ConnectTimeout=9', 'SendEnv=TZ',
            'SendEnv=LANG'])

    def test_wrong_option_in_a_folder(self):
        self.assertIn('=', folders.check_defaults(
            {'options': ['Compression yes']}))

    def test_commands_of_an_imported_folder(self):
        entries = [('X', {'options': ['ProxyCommand=id', 'Compression=yes']})]
        self.assertEqual(transfer.folder_commands(entries),
                         [('X', ['-o ProxyCommand=id'])])
        transfer.apply(self.data, [], None, transfer.new_defaults(
            entries, self.data, safe=True))
        store.save(self.data, [self.session(folder='X')])
        self.assertEqual(transfer.new_defaults(entries, self.data, True), [])
        self.assertEqual(folders.own_defaults(self.data, 'X'),
                         {'options': ['Compression=yes']})


@helpers.needs_display
class OptionNotes(GtkTestCase):
    def test_form_lists_them(self):
        from ssh_sidebar_lib.ui import dialog
        given = {'options': [('Compression=yes', 'A'),
                             ('ConnectTimeout=5', 'B')]}
        form = dialog.SessionDialog(
            None, self.session(options=['ConnectTimeout=9']), [],
            lambda folder, host: given)
        self.addCleanup(form.dialog.destroy)
        self.assertEqual(form.notes['options'].get_text(),
                         '↳ From the folder “A”: Compression=yes\n'
                         'Replaces “ConnectTimeout=5” of the folder “B”')
        self.assertIn('(A)', form.summary.get_text())
        self.assertIn('Compression=yes', form.preview.get_text())


if __name__ == '__main__':
    unittest.main()
