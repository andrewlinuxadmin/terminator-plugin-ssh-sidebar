"""One test for each problem found by the interface review."""

import json
import os
import re
import unittest
from unittest import mock

import helpers
from helpers import walk

from ssh_sidebar_lib import folders, store, transfer, update
from test_cli_commands import Base
from test_panel import PanelCase

if helpers.has_display():
    from gi.repository import Gdk, Gtk

    from ssh_sidebar_lib import i18n
    from ssh_sidebar_lib.ui import (
        connect, shortcuts, transfer_ui, trash_ui, tree, update_ui)


def widgets(root, kind):
    return [w for w in walk(root) if isinstance(w, kind)]


def seen(run_of=Gtk.Dialog if helpers.has_display() else None,
         answer=None, look=None):
    """Patch dialog.run: look(dialog) and answer."""
    def run(dialog):
        if look:
            look(dialog)
        return Gtk.ResponseType.CANCEL if answer is None else answer
    return mock.patch.object(run_of, 'run', autospec=True, side_effect=run)


def labels_of(dialog):
    return [b.get_label() for b in dialog.get_action_area().get_children()]


class Panel(PanelCase):
    def setUp(self):
        super().setUp()
        self.web = self.session(
            name='web', host='web.example.com', folder='Prod', color='#3584e4')
        self.build(self.web, self.session(name='db', host='db.example.com'))

    def row(self, name):
        for row in self.panel.list.get_children():
            if row.session_id and name in helpers.texts(row)[0]:
                return row
        return None

    def folder_row(self):
        return next(r for r in self.panel.list.get_children()
                    if not r.session_id and r.folder == 'Prod')

    def select(self, row):
        self.panel.list.unselect_all()
        self.panel.list.select_row(row)

    def damage(self):
        with open(folders.path_for(self.data), 'w') as handle:
            handle.write('{broken')

    def test_unreadable_folder_settings_ask_before_connecting(self):
        self.damage()
        self.panel.refresh()
        self.assertIn('folder settings are not being used',
                      self.panel.warning.get_text())
        asked = []
        with mock.patch.object(connect, 'data_file', return_value=self.data), \
                seen(Gtk.MessageDialog,
                     look=lambda d: asked.append(d.props.text)):
            self.assertFalse(
                connect.confirm_unreliable(self.win, [self.web]))
        self.assertEqual(asked, ['Folder settings cannot be read'])
        with mock.patch.object(connect, 'data_file', return_value=self.data):
            loose = self.session(name='x')
            self.assertTrue(connect.confirm_unreliable(self.win, [loose]))

    def test_buttons_with_only_an_icon_have_a_name(self):
        for button in widgets(self.panel, Gtk.Button):
            if isinstance(button.get_child(), Gtk.Image):
                self.assertTrue(button.get_accessible().get_name(), button)
        self.assertEqual(self.panel.search.get_accessible().get_name(),
                         'Search sessions')

    def test_a_selected_folder_renames_the_buttons_and_connects_all(self):
        self.select(self.folder_row())
        self.assertEqual(self.panel.edit_button.get_tooltip_text(),
                         'Rename folder')
        self.assertEqual(self.panel.remove_button.get_tooltip_text(),
                         'Delete folder')
        self.assertTrue(self.panel.connect_button.get_sensitive())
        with mock.patch.object(self.panel, 'connect_folder') as called:
            self.panel.connect_button.clicked()
        called.assert_called_once_with('Prod')
        self.select(self.row('db'))
        self.assertEqual(self.panel.edit_button.get_tooltip_text(), 'Edit')

    def test_delete_and_f2_work_on_the_list(self):
        self.select(self.row('db'))
        event = Gdk.Event.new(Gdk.EventType.KEY_PRESS)
        for key, method in ((Gdk.KEY_Delete, '_remove_selected'),
                            (Gdk.KEY_F2, '_edit_selected')):
            event.key.keyval, event.key.state = key, 0
            with mock.patch.object(self.panel, method) as called:
                button = (self.panel.remove_button if key == Gdk.KEY_Delete
                          else self.panel.edit_button)
                with mock.patch.object(button, 'clicked') as clicked:
                    self.assertTrue(self.panel._on_list_key(None, event.key))
                clicked.assert_called_once_with()
                del called

    def test_search_selects_what_enter_will_open(self):
        self.panel.search.set_text('db')
        self.assertEqual(self.panel._selected_ids(),
                         [self.row('db').session_id])

    def test_color_is_also_said_in_words(self):
        self.assertIn('Color: Blue', self.row('web').get_tooltip_text())

    def test_a_folder_name_is_checked_with_the_window_open(self):
        states = []

        def look(dialog):
            entry = widgets(dialog, Gtk.Entry)[0]
            button = dialog.get_widget_for_response(Gtk.ResponseType.OK)
            for text in ('', 'prod', 'New'):
                entry.set_text(text)
                states.append(button.get_sensitive())
            states.append(button.get_label())

        with seen(look=look):
            self.assertIsNone(self.panel.add_folder())
        self.assertEqual(states, [False, False, True, 'Create'])

    def test_the_password_question_says_where_and_what(self):
        shown = []

        def look(dialog):
            shown.append((dialog.props.text, dialog.props.secondary_text,
                          labels_of(dialog)))

        with seen(Gtk.MessageDialog, look=look):
            self.assertIsNone(self.panel._keep_or_forget(
                [{'name': 'web', 'was': 'a@old', 'goes': 'a@new'}]))
        text, detail, buttons = shown[0]
        self.assertEqual(text, 'Use the saved password at the new destination?')
        self.assertIn('web: a@old → a@new', detail)
        self.assertIn('Delete saved password', buttons)
        self.assertIn('Use it there', buttons)

    def test_removing_says_how_to_get_it_back(self):
        shown = []
        with seen(Gtk.MessageDialog, look=lambda d: shown.append(
                d.props.secondary_text)):
            self.panel.remove_sessions([self.row('db').session_id])
        self.assertIn('Restore removed sessions.', shown[0])

    def test_the_form_starts_in_the_name_and_shows_what_folders_give(self):
        folders.set_defaults(self.data, 'Prod',
                             {'port': '2222', 'color': '#e01b24'})
        form = self.panel._form(dict(store.new_session(), folder='Prod'))
        self.addCleanup(form.dialog.destroy)
        self.assertIs(form.dialog.get_focus(), form.widgets['name'])
        self.assertEqual(form.widgets['port'].get_placeholder_text(), '2222')
        self.assertEqual(form.widgets['color'].get_active_text(),
                         'From the folder (Red)')
        self.assertIn('Fill in the host', form.preview.get_text())
        self.assertIs(form.labels[form.widgets['host']].get_mnemonic_widget(),
                      form.widgets['host'])
        for page in range(form.tabs.get_n_pages()):
            self.assertIsInstance(form.tabs.get_nth_page(page),
                                  Gtk.ScrolledWindow)

    def test_a_refused_form_goes_to_the_field(self):
        form = self.panel._form(dict(store.new_session(), name='n', host='h'))
        self.addCleanup(form.dialog.destroy)
        form.widgets['extra_args'].set_text('"open')
        form.dialog.show_all()
        form._go_to_problem()
        self.assertEqual(form.tabs.get_current_page(), 3)
        self.assertIs(form.dialog.get_focus(), form.widgets['extra_args'])

    def test_empty_trash_explains_itself(self):
        shown = []
        with seen(Gtk.MessageDialog, look=lambda d: shown.append(
                (d.props.text, d.props.secondary_text))):
            trash_ui.restore(self.win, self.data, lambda: None)
        self.assertEqual(shown[0][0], 'No removed sessions')
        self.assertIn('can be restored', shown[0][1])

    def test_nothing_ticked_cannot_be_restored_or_deleted(self):
        states = []

        def look(dialog):
            ok = dialog.get_widget_for_response(Gtk.ResponseType.OK)
            states.append(ok.get_sensitive())
            widgets(dialog.get_content_area(), Gtk.CheckButton)[0].set_active(
                True)
            states.append(ok.get_sensitive())

        with seen(look=look):
            trash_ui.choose(self.win, [
                {'removed': '2026-01-01', 'session': self.web}])
        self.assertEqual(states, [False, True])

    def test_one_session_is_deleted_by_name(self):
        shown = []
        with seen(Gtk.MessageDialog, look=lambda d: shown.append(
                (d.props.text, d.props.secondary_text))):
            trash_ui._confirm_delete(self.win, 1, 'web')
        self.assertEqual(shown, [
            ('Delete “web” permanently?', 'This cannot be undone.')])

    def test_the_dangerous_import_recommends_leaving_it_out(self):
        marked = []

        def look(dialog):
            for button in dialog.get_action_area().get_children():
                marked.append((button.get_label(),
                               button.get_style_context().has_class(
                                   'suggested-action')))

        with seen(Gtk.MessageDialog, look=look):
            transfer_ui._check_commands(
                self.win, [(self.session(
                    name='z', options=['ForwardAgent=yes']), {})], {}, [])
        self.assertIn(('Import without these settings', True), marked)
        self.assertIn(('Import everything', False), marked)


@helpers.needs_display
class Windows(helpers.GtkTestCase):
    def test_update_shows_progress_and_no_v(self):
        with mock.patch.object(update_ui, '_in_background') as work:
            update_ui.start_install(None, 'v9.9.9', None)
        titles = [w.get_title() for w in Gtk.Window.list_toplevels()]
        self.assertIn('Downloading version 9.9.9…', titles)
        update_ui._installing.clear()

    def test_the_new_version_window_does_not_start_on_the_link(self):
        dialog = update_ui._show(None, 'New', 'x', 'https://example.com',
                                 lambda: None)
        self.addCleanup(dialog.destroy)
        self.assertIs(dialog.get_focus(), dialog.get_widget_for_response(
            Gtk.ResponseType.CLOSE))

    def test_shortcut_conflicts_have_a_name(self):
        box = shortcuts.field('', lambda _text: None,
                              [lambda: '<Control><Shift>F9'])
        entry = next(w for w in walk(box) if isinstance(w, Gtk.Entry))
        event = Gdk.Event.new(Gdk.EventType.KEY_PRESS)
        with mock.patch.object(shortcuts, 'taken_by_terminator',
                               return_value=''):
            for keyval, state, said in (
                    (Gdk.KEY_F9, Gdk.ModifierType.CONTROL_MASK
                     | Gdk.ModifierType.SHIFT_MASK,
                     'the other sidebar shortcut'),
                    (Gdk.KEY_a, 0, 'Use Ctrl+Shift')):
                with mock.patch.object(shortcuts, 'pressed',
                                       return_value=(keyval, state)):
                    entry.emit('key-press-event', event)
                self.assertIn(said, entry.get_text())

    def test_the_address_is_cut_in_the_middle(self):
        row = tree.session_row(dict(store.new_session(), name='n',
                                    host='h.example.com'), 0)
        cuts = [w.get_ellipsize().value_nick for w in walk(row)
                if isinstance(w, Gtk.Label)]
        self.assertEqual(cuts, ['end', 'middle'])

    def test_arabic_keeps_paths_in_one_piece(self):
        before = i18n.preference()
        self.addCleanup(i18n.use, before)
        i18n.use('ar')
        self.assertIn('\u2068/a/b\u2069',
                      i18n.tr('read_error', path='/a/b', reason='x'))


class Keys(helpers.TestCase):
    def test_every_text_asked_for_by_name_exists(self):
        library = os.path.join(helpers.PLUGINS, 'ssh_sidebar_lib')
        with open(os.path.join(library, 'translations', 'en.json'),
                  encoding='utf-8') as handle:
            texts = json.load(handle)
        # tr('key') and the helpers that hand a key on to it
        asked = re.compile(
            r"""(?:\btr\(|\bsay\([^,()]*(?:\([^()]*\))?[^,()]*, )'(\w+)'""")
        missing = set()
        for root, _folders, names in os.walk(library):
            for name in (n for n in names if n.endswith('.py')):
                with open(os.path.join(root, name),
                          encoding='utf-8') as handle:
                    missing.update(
                        key for key in asked.findall(handle.read())
                        if key not in texts and not key.endswith('_'))
        self.assertEqual(sorted(missing), [])


class CommandLine(Base):
    def test_speaks_english_whatever_the_preference(self):
        from ssh_sidebar_lib import i18n
        before = i18n.preference()
        self.addCleanup(i18n.use, before)
        i18n.use('pt_BR')
        _code, _out, err = self.run_cli('add', 'x', 'bad host')
        self.assertNotIn('Informe', err)
        self.assertEqual(i18n.preference(), 'pt_BR')

    def test_remove_wording_and_empty_trash(self):
        self.assertEqual(self.run_cli('trash', 'list')[2].strip(),
                         'No removed sessions.')
        self.assertIn('removed', self.run_cli('remove', 'db', '--yes')[1])

    def test_folder_name_errors_say_which(self):
        self.assertIn('already exists',
                      self.run_cli('folder', 'add', 'Prod')[2])
        self.assertIn('name is empty', self.run_cli('folder', 'add', ' / ')[2])

    def test_missing_file_names_it(self):
        err = self.run_cli('import', os.path.join(self.folder, 'no.json'))[2]
        self.assertIn('no.json', err)
        self.assertNotIn('Errno', err)

    def test_every_argument_has_help(self):
        from test_cli_commands import cli

        def check(parser, name):
            for action in parser._actions:
                if hasattr(action, 'choices') and isinstance(
                        action.choices, dict):
                    for sub, child in action.choices.items():
                        check(child, '%s %s' % (name, sub))
                elif action.dest != 'help':
                    if name.split()[-1] in ('add', 'edit', 'defaults',
                                            'show', 'remove', 'rename'):
                        self.assertTrue(action.help, (name, action.dest))

        check(cli.parser(), 'cli')


if __name__ == '__main__':
    unittest.main()
