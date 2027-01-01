"""Session list: connecting, creating, editing and removing sessions."""

import os
import unittest
from unittest import mock

import helpers
from helpers import GtkTestCase, pump, texts, walk

from ssh_sidebar_lib import settings, store
from ssh_sidebar_lib.ui import connect as connecting

if helpers.has_display():
    from gi.repository import Gdk, Gtk

    from ssh_sidebar_lib import vault
    from ssh_sidebar_lib.ui import dialog, panel


class FakeVte:
    def __init__(self):
        self.typed = b''
        self.handlers = {}

    def connect(self, signal, handler):
        self.handlers[1] = handler
        return 1

    def disconnect(self, handler):
        del self.handlers[handler]

    def feed_child(self, data):
        self.typed += data

    def output(self):
        for handler in list(self.handlers.values()):
            handler(self)


class FakeTerminal:
    def __init__(self):
        self.vte = FakeVte()
        self.focused = False
        self.parent = mock.Mock()

    def grab_focus(self):
        self.focused = True

    def get_parent(self):
        return self.parent


@helpers.needs_display
class ConnectTest(GtkTestCase):
    def setUp(self):
        super().setUp()
        self.patch(connecting, 'data_file',
                   return_value=os.path.join(self.folder, 's.json'))
        # the lines with the files panel are tested in test_files_panel
        settings.save(self.folder, sftp=False)
        self.old = FakeTerminal()
        self.new = FakeTerminal()
        self.terminator = self.patch(connecting, 'Terminator').return_value
        self.terminator.terminals = [self.old]
        self.terminator.last_focused_term = self.old
        self.win = mock.Mock()
        self.win.get_visible_terminals.return_value = {self.old: None}
        self.typed = []
        self.patch(connecting, '_type_when_ready',
                   side_effect=lambda t, line: self.typed.append((t, line)))
        self.name_tab = self.patch(connecting, '_name_tab')

    def opens(self, *_args):
        self.terminator.terminals.append(self.new)

    def test_current_terminal_types_at_once(self):
        panel.connect(self.win, self.session(), 'here')
        self.assertEqual(self.old.vte.typed,
                         b'\x05\x15ssh -- example.com\n')
        self.assertTrue(self.old.focused)
        self.assertEqual(self.typed, [])

    def test_only_a_terminal_opened_for_it_has_the_long_line_cleared(self):
        session = self.session(remote_command="it's")
        panel.connect(self.win, session, 'here')
        self.assertIn(b'askpass.py --file', self.old.vte.typed)
        self.assertNotIn(b'--new', self.old.vte.typed)
        self.win.tab_new.side_effect = self.opens
        panel.connect(self.win, session, 'tab')
        self.assertIn('askpass.py --new ', self.typed[-1][1])

    def test_new_tab(self):
        self.win.tab_new.side_effect = self.opens
        panel.connect(self.win, self.session(), 'tab')
        self.win.tab_new.assert_called_once_with(self.old)
        self.name_tab.assert_called_once_with(self.win, 'web')
        self.assertEqual(self.typed, [(self.new, 'ssh -- example.com\n')])
        self.assertTrue(self.new.focused)
        self.assertEqual(self.old.vte.typed, b'')

    def test_splits(self):
        for mode, stacked in (('right', False), ('below', True)):
            with self.subTest(mode):
                self.terminator.terminals = [self.old]
                self.old.parent = mock.Mock()
                self.old.parent.split_axis.side_effect = self.opens
                panel.connect(self.win, self.session(), mode)
                self.old.parent.split_axis.assert_called_once_with(
                    self.old, stacked)
                self.assertIs(self.typed[-1][0], self.new)
        self.name_tab.assert_not_called()

    def test_nothing_is_typed_if_no_terminal_opens(self):
        with mock.patch.object(connecting, 'err') as logged:
            panel.connect(self.win, self.session(), 'tab')
        logged.assert_called_once()
        self.assertEqual((self.typed, self.old.vte.typed), ([], b''))

    def test_uses_a_visible_terminal_when_focus_is_elsewhere(self):
        self.terminator.last_focused_term = FakeTerminal()
        self.assertIs(panel.current_terminal(self.win), self.old)


@helpers.needs_display
class TypingTest(GtkTestCase):
    def test_waits_for_the_prompt_and_types_once(self):
        terminal = FakeTerminal()
        connecting._type_when_ready(terminal, 'ssh x\n')
        self.assertEqual(terminal.vte.typed, b'')
        send = terminal.vte.handlers[1]
        terminal.vte.output()
        send()  # a second signal already in flight
        pump(300)
        self.assertEqual(terminal.vte.typed, b'ssh x\n')
        self.assertEqual(terminal.vte.handlers, {})

    def test_types_even_if_the_shell_prints_nothing(self):
        terminal = FakeTerminal()
        connecting._type_when_ready(terminal, 'ssh x\n')
        pump(2400)
        self.assertEqual(terminal.vte.typed, b'ssh x\n')

    def test_names_the_current_tab(self):
        notebook = Gtk.Notebook()
        notebook.append_page(Gtk.Label(), Gtk.Label())
        label = mock.Mock()
        window = mock.Mock()
        window.get_child.return_value = notebook
        with mock.patch.object(notebook, 'get_tab_label', return_value=label):
            connecting._name_tab(window, 'web')
        label.set_custom_label.assert_called_once_with('web')

    def test_without_tabs_there_is_nothing_to_name(self):
        window = mock.Mock()
        window.get_child.return_value = Gtk.Label()
        connecting._name_tab(window, 'web')


class PanelCase(GtkTestCase):
    def setUp(self):
        super().setUp()
        self.data = os.path.join(self.folder, 'ssh_servers.json')
        self.patch(panel, 'data_file', return_value=self.data)
        self.patch(connecting, 'data_file', return_value=self.data)
        settings.save(self.folder, sftp=False)
        self.terminator = self.patch(panel, 'Terminator').return_value
        self.patch(connecting, 'Terminator', return_value=self.terminator)
        self.win = self.window()
        self.terminator.windows = [self.win]
        self.errors = self.patch(panel, 'show_error')
        self.form_errors = self.patch(dialog, 'show_error')
        self.store_secret = self.patch(vault, 'store')
        self.clear_secret = self.patch(vault, 'clear')

    def build(self, *sessions):
        if sessions:
            store.save(self.data, list(sessions))
        self.panel = panel.SessionPanel(self.win)
        self.win._ssh_panel = self.panel
        return self.panel

    def rows(self):
        return [texts(row)[0] for row in self.panel.list.get_children()]

    def select(self, index=0):
        row = self.panel.list.get_children()[index]
        self.panel.list.select_row(row)
        return row

    def saved(self):
        return store.load(self.data)

    def fill(self, **values):
        """The next form shown is filled with values and accepted once."""
        answers = [Gtk.ResponseType.OK, Gtk.ResponseType.CANCEL]
        original = dialog.SessionDialog.__init__

        def init(form, *args, **kwargs):
            original(form, *args, **kwargs)
            for key, value in values.items():
                form.widgets[key].set_text(value)
            form.dialog.run = lambda: answers.pop(0)

        self.patch(dialog.SessionDialog, '__init__', new=init)

@helpers.needs_display
class ListTest(PanelCase):
    def test_empty_and_broken_file_messages(self):
        self.build()
        self.assertEqual(self.panel.empty.get_text(), 'No sessions yet. Press + to add one, or '
                         'import from the ⚙ menu.')
        os.mkdir(self.data)
        with mock.patch.object(panel, 'err'):
            self.panel.refresh()
        self.assertIn('Cannot read %s: ' % self.data,
                      self.panel.empty.get_text())

    def test_sorted_by_name_with_address(self):
        self.build(self.session(name='b'),
                   self.session(name='A', user='u', port='2'))
        self.assertEqual(
            [texts(row) for row in self.panel.list.get_children()],
            [['A', 'u@example.com:2'], ['b', 'example.com']])

    def test_markup_in_names_is_shown_literally(self):
        self.build(self.session(name='<b>&'))
        self.assertEqual(self.rows(), ['<b>&'])

    def test_buttons_need_a_selection(self):
        self.build(self.session())
        buttons = (self.panel.edit_button, self.panel.remove_button,
                   self.panel.connect_button)
        self.assertFalse(any(b.get_sensitive() for b in buttons))
        self.select()
        self.assertTrue(all(b.get_sensitive() for b in buttons))

    def test_selection_survives_a_refresh(self):
        self.build(self.session(name='a'), self.session(name='b'))
        self.select(1)
        self.panel.refresh()
        self.assertEqual(
            texts(self.panel.list.get_selected_row())[0], 'b')

    def test_every_window_is_refreshed(self):
        self.build()
        other = panel.SessionPanel(self.win)
        window = self.window()
        window._ssh_panel = other
        self.terminator.windows = [self.win, window, self.window()]
        store.save(self.data, [self.session()])
        panel.refresh_all()
        self.assertEqual(len(self.panel.list.get_children()), 1)
        self.assertEqual(len(other.list.get_children()), 1)


@helpers.needs_display
class AddEditTest(PanelCase):
    def test_add(self):
        self.build()
        self.fill(name='new', host='h', password='s3cret')
        self.panel.add_session()
        session = self.saved()[0]
        self.assertEqual((session['name'], session['has_password']),
                         ('new', True))
        self.assertEqual(self.rows(), ['new'])
        self.store_secret.assert_called_once()
        with open(self.data) as handle:
            self.assertNotIn('s3cret', handle.read())

    def test_add_with_a_used_name_saves_nothing(self):
        self.build(self.session(name='Web'))
        self.fill(name=' web ', host='h', password='s3cret')
        self.panel.add_session()
        self.assertEqual(len(self.saved()), 1)
        self.store_secret.assert_not_called()
        self.assertIn('already exists', self.form_errors.call_args[0][2])

    def test_add_refuses_an_unreadable_file(self):
        self.build()
        os.mkdir(self.data)
        with mock.patch.object(panel, 'err'):
            self.panel.add_session()
        self.errors.assert_called_once()

    def edit_host(self, answer):
        """Change the host of a session with a password; answer the question."""
        old = self.session(has_password=True)
        self.build(old)
        self.fill(host='other')
        with mock.patch.object(Gtk.MessageDialog, 'run',
                               return_value=answer) as asked:
            if answer == Gtk.ResponseType.CANCEL:  # back to the form: give up
                asked.side_effect = [answer]
                with mock.patch.object(
                        Gtk.Dialog, 'run',
                        side_effect=[Gtk.ResponseType.OK,
                                     Gtk.ResponseType.CANCEL]):
                    self.panel.edit_session(old['id'])
            else:
                self.panel.edit_session(old['id'])
        asked.assert_called_once()
        self.store_secret.assert_not_called()
        return old

    def test_edit_keeps_id_and_password_if_told_to(self):
        old = self.edit_host(Gtk.ResponseType.NO)
        self.assertEqual(self.saved(), [dict(old, host='other')])
        self.clear_secret.assert_not_called()

    def test_edit_of_the_destination_can_forget_the_password(self):
        old = self.edit_host(Gtk.ResponseType.YES)
        self.assertEqual(self.saved(),
                         [dict(old, host='other', has_password=False)])
        self.clear_secret.assert_called_once_with(old['id'], 'password')

    def test_edit_of_the_destination_can_be_given_up(self):
        old = self.edit_host(Gtk.ResponseType.CANCEL)
        self.assertEqual(self.saved(), [old])
        self.clear_secret.assert_not_called()

    def test_rename_to_a_used_name_is_refused(self):
        first, second = self.session(name='a'), self.session(name='b')
        self.build(first, second)
        self.fill(name='A')
        self.panel.edit_session(second['id'])
        self.assertEqual([s['name'] for s in self.saved()], ['a', 'b'])

    def test_edit_of_a_vanished_session_does_nothing(self):
        self.build()
        with mock.patch.object(panel, 'SessionDialog') as form:
            self.panel.edit_session('gone')
        form.assert_not_called()


@helpers.needs_display
class RemoveTest(PanelCase):
    def setUp(self):
        super().setUp()
        self.both = self.session(
            name='a', has_password=True, has_passphrase=True)
        self.other = self.session(name='b')
        self.build(self.both, self.other)

    def remove(self, session, answer=None):
        answer = answer or Gtk.ResponseType.OK
        with mock.patch.object(Gtk.MessageDialog, 'run',
                               return_value=answer):
            self.panel.remove_session(session['id'])

    def test_removes_the_session_and_both_secrets(self):
        self.remove(self.both)
        self.assertEqual(self.saved(), [self.other])
        self.assertEqual(self.rows(), ['b'])
        self.assertEqual(self.clear_secret.call_args_list, [
            mock.call(self.both['id'], 'password'),
            mock.call(self.both['id'], 'passphrase')])

    def test_no_secret_means_no_keyring_access(self):
        self.remove(self.other)
        self.clear_secret.assert_not_called()
        self.assertEqual(self.saved(), [self.both])

    def test_cancel_changes_nothing(self):
        for answer in (Gtk.ResponseType.CANCEL,
                       Gtk.ResponseType.DELETE_EVENT):
            self.remove(self.both, answer)
        self.assertEqual(len(self.saved()), 2)
        self.clear_secret.assert_not_called()

    def test_denied_keyring_deletion_keeps_the_session(self):
        self.clear_secret.side_effect = RuntimeError('denied')
        self.remove(self.both)
        self.assertEqual(len(self.saved()), 2)
        self.assertIn('denied', self.errors.call_args[0][2])

    def test_write_error_is_reported(self):
        with mock.patch.object(store, 'save', side_effect=OSError('full')):
            self.remove(self.other)
        self.assertEqual(self.errors.call_args[0][2], 'full')

    def test_unknown_session_asks_nothing(self):
        with mock.patch.object(Gtk.MessageDialog, 'run') as run:
            self.panel.remove_session('gone')
        run.assert_not_called()


@helpers.needs_display
class ActionsTest(PanelCase):
    def setUp(self):
        super().setUp()
        self.connect = self.patch(panel, 'connect')
        self.session_ = self.session()
        self.build(self.session_)

    def test_double_click_and_button_open_a_tab(self):
        row = self.select()
        self.panel.list.emit('row-activated', row)
        self.panel.connect_button.clicked()
        self.assertEqual(self.connect.call_args_list, 2 * [
            mock.call(self.win, self.session_, 'tab')])

    def test_context_menu_entries_and_actions(self):
        items = [i for i in self.panel._menu(self.select()).get_children()
                 if not isinstance(i, Gtk.SeparatorMenuItem)]
        self.assertEqual(len(items), 10)
        for item in items:
            self.assertTrue(
                [w for w in walk(item) if isinstance(w, Gtk.Image)])
        for item in items[:4]:
            item.activate()
        self.assertEqual([c[0][2] for c in self.connect.call_args_list],
                         ['tab', 'right', 'below', 'here'])
        with mock.patch.object(self.panel, 'edit_session') as edit, \
                mock.patch.object(self.panel, 'remove_session') as remove:
            items[8].activate()
            items[9].activate()
        edit.assert_called_once_with(self.session_['id'])
        remove.assert_called_once_with(self.session_['id'])

    def test_groups_submenu_lists_only_groups_with_terminals(self):
        first, second, third, alone = (FakeTerminal() for _ in range(4))
        first.group = third.group = 'web'
        second.group = 'Db'
        alone.group = None
        self.terminator.terminals = [first, second, third, alone]
        menu = self.panel._group_menu(self.select())
        items = menu.get_children()
        self.assertEqual([texts(i)[0] for i in items], ['Db (1)', 'web (2)'])
        items[1].activate()
        line = b'\x05\x15ssh -- example.com\n'
        self.assertEqual(
            [t.vte.typed for t in (first, second, third, alone)],
            [line, b'', line, b''])

    def test_without_groups_the_submenu_says_so(self):
        self.terminator.terminals = []
        menu = self.panel._group_menu(self.select())
        items = menu.get_children()
        self.assertEqual(len(items), 1)
        self.assertFalse(items[0].get_sensitive())
        self.assertIn('No groups', items[0].get_label())

    def test_a_group_that_emptied_meanwhile_types_nothing(self):
        self.terminator.terminals = []
        self.panel._connect_group(self.select(), 'gone')
        self.errors.assert_not_called()

    def test_toolbar_edit_and_remove_use_the_selection(self):
        self.select()
        with mock.patch.object(self.panel, 'edit_session') as edit, \
                mock.patch.object(self.panel, 'remove_sessions') as remove:
            self.panel.edit_button.clicked()
            self.panel.remove_button.clicked()
        edit.assert_called_once_with(self.session_['id'])
        remove.assert_called_once_with([self.session_['id']])

    def test_invalid_arguments_are_reported(self):
        self.connect.side_effect = ValueError('No closing quotation')
        self.panel._connect(self.select(), 'tab')
        self.errors.assert_called_once()

    def test_without_a_row_nothing_happens(self):
        self.panel._connect(None, 'tab')
        self.connect.assert_not_called()

    def test_right_click_selects_and_opens_the_menu(self):
        menu = mock.Mock()
        row = self.panel.list.get_children()[0]
        with mock.patch.object(self.panel, '_menu', return_value=menu), \
                mock.patch.object(Gtk, 'get_event_widget',
                                  return_value=None), \
                mock.patch.object(self.panel.list, 'get_row_at_y',
                                  return_value=row):
            event = mock.Mock(button=3, y=1)
            self.assertTrue(self.panel._on_button_press(None, event))
        self.assertEqual(self.panel.list.get_selected_rows(), [row])
        menu.popup_at_pointer.assert_called_once_with(event)

    def test_other_clicks_are_left_alone(self):
        patcher = mock.patch.object(Gtk, 'get_event_widget',
                                    return_value=None)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.assertFalse(
            self.panel._on_button_press(None, mock.Mock(button=1)))
        with mock.patch.object(self.panel.list, 'get_row_at_y',
                               return_value=None):
            self.assertFalse(self.panel._on_button_press(
                None, mock.Mock(button=3, y=999)))

    def test_menu_key(self):
        with mock.patch.object(self.panel, '_menu') as menu:
            self.panel._on_popup_key(None)
            menu.assert_not_called()
            self.select()
            self.panel._on_popup_key(None)
        menu.return_value.popup_at_widget.assert_called_once()


if __name__ == '__main__':
    unittest.main()
