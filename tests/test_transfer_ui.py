"""Gear menu and the import and export windows."""

import json
import os
import unittest
from unittest import mock

import helpers
from helpers import GtkTestCase, texts, walk
from ssh_sidebar_lib import store, transfer, version

if helpers.has_display():
    from gi.repository import Gtk

    from ssh_sidebar_lib import vault
    from ssh_sidebar_lib.ui import transfer_ui


class UiCase(GtkTestCase):
    def setUp(self):
        super().setUp()
        self.data = os.path.join(self.folder, 'ssh_servers.json')
        self.file = os.path.join(self.folder, 'export.json')
        self.patch(transfer_ui, 'data_file', return_value=self.data)
        self.choose = self.patch(transfer_ui, 'choose_file',
                                 return_value=self.file)
        self.message = self.patch(transfer_ui, '_message')
        self.errors = self.patch(transfer_ui, 'show_error')
        self.refresh = self.patch(transfer_ui, 'refresh_all')
        self.lookup = self.patch(vault, 'lookup', return_value='s3cret')
        self.secret_store = self.patch(vault, 'store')
        self.clear = self.patch(vault, 'clear')
        store.save(self.data, [self.session(has_password=True)])

    def text(self, path):
        with open(path) as handle:
            return handle.read()

    def incoming(self, *items):
        store.save(self.file, list(items))

    def detail(self):
        return self.message.call_args[0][2]


@helpers.needs_display
class ExportTest(UiCase):
    def test_suggested_name_has_a_timestamp(self):
        self.assertRegex(
            transfer_ui.export_file_name(),
            r'^terminator-plugin-ssh-sidebar-\d{8}-\d{6}\.json$')

    def test_asks_about_passwords(self):
        self.message.return_value = transfer_ui.WITHOUT
        transfer_ui.export_sessions(None)
        self.assertNotIn('s3cret', self.text(self.file))
        self.lookup.assert_not_called()
        self.message.return_value = transfer_ui.WITH
        transfer_ui.export_sessions(None)
        self.assertIn('s3cret', self.text(self.file))

    def test_cancel_at_either_step_writes_nothing(self):
        for answer, path in ((Gtk.ResponseType.CANCEL, self.file),
                             (Gtk.ResponseType.DELETE_EVENT, self.file),
                             (transfer_ui.WITH, None)):
            self.message.return_value = answer
            self.choose.return_value = path
            transfer_ui.export_sessions(None)
        self.assertFalse(os.path.exists(self.file))
        self.lookup.assert_not_called()

    def test_reports_missing_passwords(self):
        self.message.return_value = transfer_ui.WITH
        self.lookup.return_value = None
        transfer_ui.export_sessions(None)
        self.assertIn('1 password(s) not found', self.detail())

    def test_locked_keyring_writes_nothing(self):
        self.message.return_value = transfer_ui.WITH
        self.lookup.side_effect = RuntimeError('locked')
        transfer_ui.export_sessions(None)
        self.assertFalse(os.path.exists(self.file))
        self.assertIn('locked', self.errors.call_args[0][2])

    def test_write_and_read_errors_are_reported(self):
        self.message.return_value = transfer_ui.WITHOUT
        self.choose.return_value = os.path.join(self.data, 'under-a-file')
        transfer_ui.export_sessions(None)
        self.assertEqual(self.errors.call_count, 1)
        os.remove(self.data)
        os.mkdir(self.data)
        transfer_ui.export_sessions(None)
        self.assertEqual(self.errors.call_count, 2)


@helpers.needs_display
class ImportTest(UiCase):
    def names(self):
        return {s['name']: s['host'] for s in store.load(self.data)}

    def test_replace_or_ignore(self):
        self.incoming({'name': 'web', 'host': 'other'})
        for answers, host in (
                ([transfer_ui.IGNORE, None], 'example.com'),
                # its saved password would go to the new host: ask once more
                ([transfer_ui.REPLACE, Gtk.ResponseType.CANCEL],
                 'example.com'),
                ([transfer_ui.REPLACE, transfer_ui.APPLY, None], 'other')):
            self.message.side_effect = answers
            transfer_ui.import_sessions(None)
            self.assertEqual(self.names(), {'web': host})

    def test_cancel_at_a_conflict_changes_nothing(self):
        self.incoming({'name': 'new', 'host': 'h', 'password': 'p'},
                      {'name': 'web', 'host': 'other'})
        self.message.return_value = Gtk.ResponseType.CANCEL
        before = self.text(self.data)
        transfer_ui.import_sessions(None)
        self.assertEqual(self.text(self.data), before)
        self.secret_store.assert_not_called()
        self.refresh.assert_not_called()

    def test_no_file_chosen(self):
        self.choose.return_value = None
        transfer_ui.import_sessions(None)
        self.message.assert_not_called()

    def test_passwords_go_to_the_keyring(self):
        self.incoming({'name': 'n', 'host': 'h', 'password': 'p1',
                       'passphrase': 'p2'})
        transfer_ui.import_sessions(None)
        self.assertEqual(
            [c[0][1:2:1] + c[0][3:] for c in
             self.secret_store.call_args_list],
            [('password', 'p1'), ('passphrase', 'p2')])
        self.assertNotIn('p1', self.text(self.data))
        self.refresh.assert_called_once_with()

    def test_summary(self):
        self.incoming({'name': 'n', 'host': 'h'}, {'name': 'bad'},
                      {'name': 'web', 'host': 'other'})
        self.message.side_effect = [transfer_ui.REPLACE, transfer_ui.APPLY,
                                    None]
        transfer_ui.import_sessions(None)
        self.assertIn('Added: 1. Replaced: 1. Ignored: 0. Invalid: 1.',
                      self.detail())
        self.assertIn('destination changed', self.detail())

    def test_summary_reports_keyring_failures(self):
        self.incoming({'name': 'n', 'host': 'h', 'password': 'p'})
        self.secret_store.side_effect = RuntimeError('locked')
        transfer_ui.import_sessions(None)
        self.assertIn('could not be stored', self.detail())

    def test_not_a_sessions_file(self):
        for content in ('{', '{}', '[' * 100000):
            with open(self.file, 'w') as handle:
                handle.write(content)
            self.errors.reset_mock()
            transfer_ui.import_sessions(None)
            self.errors.assert_called_once()
        self.message.assert_not_called()

    def test_unreadable_saved_file_stops_before_the_keyring(self):
        self.incoming({'name': 'n', 'host': 'h', 'password': 'p'})
        os.remove(self.data)
        os.mkdir(self.data)
        transfer_ui.import_sessions(None)
        self.secret_store.assert_not_called()
        self.errors.assert_called_once()

    def test_round_trip_with_passwords(self):
        self.message.return_value = transfer_ui.WITH
        transfer_ui.export_sessions(None)
        store.save(self.data, [])
        transfer_ui.import_sessions(None)
        session = store.load(self.data)[0]
        self.assertTrue(session['has_password'])
        self.assertEqual(self.secret_store.call_args[0][3], 's3cret')


@helpers.needs_display
class ConflictTest(UiCase):
    def setUp(self):
        super().setUp()
        store.save(self.data, [self.session(name=n) for n in 'abc'])
        self.incoming(*({'name': n, 'host': 'new'} for n in 'abc'))

    def run_import(self, for_all):
        asked = []

        def answer(parent, text, detail, buttons, extra=None):
            if extra is None:
                return Gtk.ResponseType.CLOSE
            asked.append(text)
            extra.set_active(for_all)
            return transfer_ui.REPLACE

        self.message.side_effect = answer
        transfer_ui.import_sessions(None)
        self.assertEqual({s['host'] for s in store.load(self.data)}, {'new'})
        return len(asked)

    def test_asks_for_each_repeated_name(self):
        self.assertEqual(self.run_import(for_all=False), 3)

    def test_apply_to_all_asks_once(self):
        self.assertEqual(self.run_import(for_all=True), 1)


@helpers.needs_display
class WindowsTest(GtkTestCase):
    def test_gear_menu(self):
        reload, uninstall = mock.Mock(), mock.Mock()
        menu = transfer_ui.build_menu(self.window(), reload, uninstall)
        items = [i for i in menu.get_children()
                 if not isinstance(i, Gtk.SeparatorMenuItem)]
        self.assertEqual(
            [texts(i)[0] for i in items],
            ['Save session from this terminal…', 'Import sessions…', 'Import from ~/.ssh/config…', 'Export sessions…',
             'Restore removed sessions…', 'Check for updates…',
             'Plugin preferences…', 'Reload SSH sidebar', 'Uninstall plugin…', 'About'])
        with mock.patch.object(transfer_ui.trash_ui, 'restore') as restore, \
                mock.patch.object(transfer_ui, 'save_from_terminal') as keep, \
                mock.patch.object(transfer_ui, 'import_sessions') as load, \
                mock.patch.object(transfer_ui, 'export_sessions') as dump, \
                mock.patch.object(transfer_ui.update_ui, 'check') as update, \
                mock.patch.object(transfer_ui.about, 'show') as about, \
                mock.patch.object(transfer_ui.sshconfig_ui,
                                  'import_ssh_config') as ssh_config:
            for item in items:
                item.activate()
        keep.assert_called_once()
        load.assert_called_once()
        restore.assert_called_once()
        dump.assert_called_once()
        reload.assert_called_once_with()
        about.assert_called_once()
        ssh_config.assert_called_once()
        uninstall.assert_called_once_with()
        self.assertEqual(update.call_args[0][1:], (True, reload))

    def test_every_menu_entry_has_an_icon(self):
        menu = transfer_ui.build_menu(self.window(), mock.Mock(), mock.Mock())
        for item in menu.get_children():
            if not isinstance(item, Gtk.SeparatorMenuItem):
                self.assertTrue(
                    [w for w in walk(item) if isinstance(w, Gtk.Image)])

    def test_about_window(self):
        dialog = transfer_ui.about.show(self.window())
        self.addCleanup(dialog.destroy)
        self.assertEqual(
            (dialog.get_version(), dialog.get_copyright(),
             dialog.get_license_type()),
            (version.VERSION, 'Copyright 2026 Andrew Carlos', Gtk.License.GPL_3_0))
        self.assertIn('Created with the help of AI', dialog.get_comments())
        self.assertEqual(dialog.get_website(),
                         'https://github.com/' + version.REPOSITORY)

    def test_message_returns_the_response_and_shows_the_checkbox(self):
        seen = []

        def run(dialog):
            seen.extend(walk(dialog))
            return 7

        check = Gtk.CheckButton(label='all')
        with mock.patch.object(Gtk.MessageDialog, 'run', run):
            self.assertEqual(transfer_ui._message(
                None, 'title', 'detail', (('ok', 7),), check), 7)
        self.assertIn(check, seen)

    def test_choose_file(self):
        for saving, response, expected in (
                (True, Gtk.ResponseType.ACCEPT, '/x.json'),
                (False, Gtk.ResponseType.ACCEPT, '/x.json'),
                (False, Gtk.ResponseType.CANCEL, None)):
            with mock.patch.object(Gtk, 'FileChooserNative') as chooser:
                made = chooser.return_value
                made.run.return_value = response
                made.get_filename.return_value = '/x.json'
                self.assertEqual(
                    transfer_ui.choose_file(None, saving), expected)
                self.assertEqual(made.set_current_name.called, saving)
                made.destroy.assert_called_once_with()


if __name__ == '__main__':
    unittest.main()
