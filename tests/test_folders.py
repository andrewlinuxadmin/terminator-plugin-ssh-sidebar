"""Folders, search and drag and drop."""

import json
import os
import time
import unittest
from unittest import mock

import helpers
from helpers import GtkTestCase, pump, texts, walk
from ssh_sidebar_lib import folders, settings, store, transfer
from ssh_sidebar_lib.ui import tree

if helpers.has_display():
    from gi.repository import Gdk, Gtk

    from ssh_sidebar_lib.ui import dialog, panel


class Files(helpers.TestCase):
    def setUp(self):
        super().setUp()
        self.data = os.path.join(self.folder, 'ssh_servers.json')
        store.save(self.data, [self.session(id='1', name='a'),
                               self.session(id='2', name='b', folder='Web')])

    def names(self):
        return [f['name'] for f in folders.load(self.data,
                                                store.load(self.data))]

    def folder_of(self, session_id):
        return store.find(store.load(self.data), session_id)['folder']

    def test_folders_of_sessions_and_of_the_file(self):
        self.assertTrue(folders.create(self.data, ' db '))
        self.assertEqual(self.names(), ['db', 'Web'])

    def test_names_are_unique_ignoring_case(self):
        self.assertFalse(folders.create(self.data, 'WEB'))
        self.assertFalse(folders.create(self.data, '  '))
        folders.create(self.data, 'db')
        self.assertFalse(folders.rename(self.data, 'db', 'web'))
        self.assertFalse(folders.rename(self.data, 'db', ''))

    def test_rename_keeps_sessions_and_state(self):
        folders.set_collapsed(self.data, 'Web', True)
        self.assertTrue(folders.rename(self.data, 'Web', 'Sites'))
        self.assertEqual((self.names(), self.folder_of('2')),
                         (['Sites'], 'Sites'))
        self.assertTrue(folders.load(self.data, [])[0]['collapsed'])
        self.assertTrue(folders.rename(self.data, 'Sites', 'SITES'))
        self.assertEqual(self.folder_of('2'), 'SITES')

    def test_delete_keeps_the_sessions(self):
        folders.create(self.data, 'Web2')
        folders.delete(self.data, 'web')
        folders.delete(self.data, 'Web2')
        self.assertEqual((self.names(), self.folder_of('2')), ([], ''))
        self.assertEqual(len(store.load(self.data)), 2)

    def test_move(self):
        self.assertTrue(folders.move(self.data, '1', 'Web'))
        self.assertFalse(folders.move(self.data, '1', 'web'))
        self.assertFalse(folders.move(self.data, 'gone', 'Web'))
        self.assertTrue(folders.move(self.data, '1', ''))
        self.assertEqual(self.folder_of('1'), '')

    def test_wrong_folders_file_is_tolerated(self):
        for text in ('{', '{"a": 1}', '[1, {"name": 2}, {"name": " "}]'):
            with open(folders.path_for(self.data), 'w') as handle:
                handle.write(text)
            self.assertEqual(self.names(), ['Web'])


class Rows(helpers.TestCase):
    def rows(self, search='', collapsed=False):
        sessions = [self.session(name='alpha', host='h1'),
                    self.session(name='beta', host='db.lan', user='root',
                                 folder='web')]
        listed = tree.rows(sessions,
                           [{'name': 'Web', 'collapsed': collapsed},
                            {'name': 'empty', 'collapsed': False}], search)
        return [item['name'] if kind == 'session' else item
                for kind, item, _flag in listed]

    def test_folders_then_loose_sessions(self):
        self.assertEqual(self.rows(), ['Web', 'beta', 'empty', None, 'alpha'])
        self.assertEqual(self.rows(collapsed=True),
                         ['Web', 'empty', None, 'alpha'])

    def test_search(self):
        self.assertEqual(self.rows('ROOT db', collapsed=True), ['Web', 'beta'])
        self.assertEqual(self.rows('web'), ['Web', 'beta'])
        self.assertEqual(self.rows('alp'), [None, 'alpha'])
        self.assertEqual(self.rows('nothing'), [])

    def test_without_folders_the_list_is_flat(self):
        listed = tree.rows([self.session()], [], '')
        self.assertEqual([r[0] for r in listed], ['session'])


class Import(helpers.TestCase):
    def test_replacing_keeps_the_folder_unless_the_file_has_one(self):
        old = self.session(id='1', name='a', folder='Mine')
        for new, expected in (('', 'Mine'), ('Theirs', 'Theirs')):
            item = (self.session(name='a', folder=new), {})
            actions, _ = transfer.plan([old], [item], lambda n: 'replace')
            self.assertEqual(actions[0][0]['folder'], expected)


@helpers.needs_display
class Sidebar(GtkTestCase):
    def setUp(self):
        super().setUp()
        self.data = os.path.join(self.folder, 'ssh_servers.json')
        store.save(self.data, [self.session(id='1', name='a', host='alone'),
                               self.session(id='2', name='b', folder='Web')])
        self.patch(panel, 'data_file', return_value=self.data)
        self.patch(panel, 'refresh_all', lambda: self.panel.refresh())
        self.errors = self.patch(panel, 'show_error')
        self.win = self.window()
        self.panel = panel.SessionPanel(self.win)
        self.win.add(self.panel)
        self.win.set_default_size(250, 500)
        self.win.show_all()
        pump(200)

    def titles(self):
        return [texts(row)[0] for row in self.panel.list.get_children()]

    def row(self, title):
        titles = self.titles()
        self.assertIn(title, titles)
        return self.panel.list.get_children()[titles.index(title)]

    def folder_of(self, session_id):
        return store.find(store.load(self.data), session_id)['folder']

    def test_search_field(self):
        self.assertEqual(self.titles(), ['Web', 'b', 'No folder', 'a'])
        self.panel.search.set_text('alone')
        self.assertEqual(self.titles(), ['No folder', 'a'])
        connect = self.patch(panel, 'connect')
        self.panel.search.emit('activate')
        self.assertEqual(connect.call_args[0][1]['name'], 'a')
        self.panel.search.set_text('zzz')
        self.assertEqual(self.titles(), [])
        self.assertEqual(self.panel.empty.get_text(), 'No session found.')
        self.panel._clear_search(self.panel.search,
                                 Gtk.EntryIconPosition.SECONDARY)
        self.assertEqual(len(self.titles()), 4)

    def test_collapse_is_remembered(self):
        self.panel.list.emit('row-activated', self.row('Web'))
        self.assertEqual(self.titles(), ['Web', 'No folder', 'a'])
        button = [w for w in walk(self.row('Web'))
                  if isinstance(w, Gtk.Button)][0]
        button.clicked()
        self.assertEqual(len(self.titles()), 4)

    def test_drop_moves_the_session(self):
        captured = {}
        listbox = Gtk.ListBox()
        with mock.patch.object(listbox, 'connect',
                               lambda name, handler: captured.update(
                                   {name: handler})):
            tree.accept_drops(listbox, self.panel.move_session)
        pump()

        def middle(title):
            # A rebuilt list is laid out at the next frame, which a busy
            # machine delays
            end = time.monotonic() + 10
            while True:
                area = self.row(title).get_allocation()
                if area.height > 1 or time.monotonic() > end:
                    break
                pump(20)
            return area.y + area.height // 2

        def drop(session_id, y):
            with mock.patch.object(listbox, 'get_row_at_y',
                                   self.panel.list.get_row_at_y):
                selection = mock.Mock()
                selection.get_data.return_value = session_id.encode()
                with mock.patch.object(Gtk, 'drag_finish'):
                    captured['drag-data-received'](listbox, None, 5, y,
                                                   selection, 0, 0)
            pump(200)

        drop('1', middle('Web'))
        self.assertEqual(self.folder_of('1'), 'Web')
        drop('1', middle('No folder'))
        self.assertEqual(self.folder_of('1'), '')
        drop('1', middle('b'))  # a session inside the folder
        self.assertEqual(self.folder_of('1'), 'Web')
        drop('1', 5000)  # below the list
        self.assertEqual(self.folder_of('1'), '')

    def test_create_rename_delete(self):
        self.patch(panel.SessionPanel, '_ask_name', side_effect=[
            'db', 'DB', None, 'data'])
        self.assertEqual(self.panel.add_folder(), 'db')
        self.assertIsNone(self.panel.add_folder())
        self.errors.assert_called_once()
        self.assertIsNone(self.panel.add_folder())
        self.panel.list.select_row(self.row('db'))
        self.assertFalse(self.panel.connect_button.get_sensitive())
        self.panel.edit_button.clicked()
        self.assertEqual(self.titles()[0], 'data')
        with mock.patch.object(Gtk.MessageDialog, 'run',
                               return_value=Gtk.ResponseType.OK):
            self.panel.list.select_row(self.row('Web'))
            self.panel.remove_button.clicked()
        self.assertEqual(self.folder_of('2'), '')

    def ask(self, response, typed):
        """The real name window, with the user's answer."""
        def run(dialog):
            entry = [w for w in walk(dialog) if isinstance(w, Gtk.Entry)][0]
            entry.set_text(typed)
            return response

        with mock.patch.object(Gtk.Dialog, 'run', run):
            return self.panel._ask_name('New folder…', 'old')

    def test_the_name_window(self):
        self.assertEqual(self.ask(Gtk.ResponseType.OK, ' db '), 'db')
        self.assertIsNone(self.ask(Gtk.ResponseType.CANCEL, 'db'))

    def test_the_new_folder_button(self):
        button = [w for w in walk(self.panel) if isinstance(w, Gtk.Button)
                  and w.get_tooltip_text() == 'New folder…'][0]
        with mock.patch.object(Gtk.Dialog, 'run',
                               return_value=Gtk.ResponseType.CANCEL):
            button.clicked()
        with mock.patch.object(Gtk.Dialog, 'run', lambda dialog: (
                [w for w in walk(dialog) if isinstance(w, Gtk.Entry)][0]
                .set_text('db') or Gtk.ResponseType.OK)):
            button.clicked()
        self.assertEqual(self.titles()[0], 'db')

    def test_menus(self):
        def labels(menu):
            return [w.get_text() for i in menu.get_children()
                    for w in walk(i) if isinstance(w, Gtk.Label)]

        folder_menu = self.panel._menu(self.row('Web'))
        self.assertEqual(labels(folder_menu), [
            'New session here…', 'New folder inside…', 'Connect all in splits',
        'Folder defaults…',
        'Rename folder…', 'Delete folder…'])
        move = self.panel._move_menu(self.row('a'))
        self.assertEqual(labels(move), ['Web', 'New folder…'])
        move.get_children()[0].activate()
        self.assertEqual(self.folder_of('1'), 'Web')
        out = self.panel._move_menu(self.row('a'))
        self.assertEqual(labels(out), ['No folder', 'New folder…'])

    def test_the_form_keeps_and_changes_the_folder(self):
        form = dialog.SessionDialog(self.win, self.session(folder='web'),
                                    ['Web', 'db'])
        self.assertEqual(form.read()['folder'], 'Web')
        form.widgets['folder'].set_active_id('')
        self.assertEqual(form.read()['folder'], '')
        form.dialog.destroy()


@helpers.needs_display
class RightClick(GtkTestCase):
    def setUp(self):
        super().setUp()
        data = os.path.join(self.folder, 's.json')
        store.save(data, [self.session(name='a'),
                          self.session(name='b', folder='Web')])
        self.patch(panel, 'data_file', return_value=data)
        self.panel = panel.SessionPanel(self.window())
        self.opened = []
        self.patch(self.panel, '_menu', side_effect=lambda row: (
            self.opened.append(texts(row)[0]) or mock.Mock()))

    def click(self, widget, y):
        """A right click that Gtk received on widget, y counted from it."""
        with mock.patch.object(Gtk, 'get_event_widget', return_value=widget):
            return self.panel._on_button_press(
                self.panel.list, mock.Mock(button=3, y=y))

    def test_the_menu_is_of_the_row_that_was_clicked(self):
        for row in self.panel.list.get_children():
            if row.session_id:
                self.assertTrue(self.click(row.get_child(), 3))
        self.assertEqual(self.opened, ['b', 'a'])


@helpers.needs_display
class DragAndKeys(GtkTestCase):
    """The handlers Gtk calls while the mouse drags or a key is pressed."""

    def handlers(self):
        connected = {}
        listbox = mock.Mock()
        listbox.connect.side_effect = connected.__setitem__
        listbox.get_ancestor.return_value = None  # not in a scrolled window
        tree.accept_drops(listbox, mock.Mock())
        return listbox, connected

    def test_motion_highlights_the_row_under_the_pointer(self):
        listbox, connected = self.handlers()
        status = self.patch(Gdk, 'drag_status')
        self.assertTrue(connected['drag-motion'](listbox, None, 0, 1, 0))
        listbox.drag_highlight_row.assert_called_once()
        listbox.get_row_at_y.return_value = None
        connected['drag-motion'](listbox, None, 0, 900, 0)
        connected['drag-leave']()
        self.assertEqual(listbox.drag_unhighlight_row.call_count, 2)
        self.assertEqual(status.call_count, 2)

    def test_drop_asks_for_the_data(self):
        listbox, connected = self.handlers()
        widget = mock.Mock()
        self.assertTrue(connected['drag-drop'](widget, None, 0, 0, 0))
        widget.drag_get_data.assert_called_once()

    def test_the_dragged_row_gives_its_id_and_an_icon(self):
        row = tree.session_row(self.session(id='7'), True)
        selection = mock.Mock()
        tree._drag_data_get(None, None, selection, 0, 0, row)
        self.assertEqual(selection.set.call_args[0][2], b'7')
        self.patch(Gtk, 'drag_set_icon_widget')
        widget = mock.Mock()
        tree._drag_begin(widget, None, 'web')
        self.assertEqual(texts(widget.drag_icon), ['web'])
        widget.drag_icon.destroy()

    def test_escape_clears_the_search(self):
        self.patch(panel, 'data_file',
                   return_value=os.path.join(self.folder, 's.json'))
        sidebar_panel = panel.SessionPanel(self.window())
        escape = mock.Mock(keyval=Gdk.KEY_Escape)
        search = sidebar_panel.search
        search.set_text('x')
        self.assertFalse(sidebar_panel._on_search_key(
            search, mock.Mock(keyval=Gdk.KEY_a)))
        self.assertTrue(sidebar_panel._on_search_key(search, escape))
        self.assertEqual(search.get_text(), '')
        self.assertFalse(sidebar_panel._on_search_key(search, escape))

    def test_move_to_a_new_folder(self):
        data = os.path.join(self.folder, 's.json')
        store.save(data, [self.session(id='1')])
        self.patch(panel, 'data_file', return_value=data)
        self.patch(panel, 'refresh_all')
        sidebar_panel = panel.SessionPanel(self.window())
        self.patch(sidebar_panel, '_ask_name', side_effect=['new', None])
        sidebar_panel._move_to_new_folder('1')
        sidebar_panel._move_to_new_folder('1')  # cancelled
        self.assertEqual(store.load(data)[0]['folder'], 'new')


class AllFolders(helpers.TestCase):
    def setUp(self):
        super().setUp()
        self.data = os.path.join(self.folder, 'ssh_servers.json')
        store.save(self.data, [self.session(name='a', folder='A'),
                               self.session(name='b', folder='B')])
        folders.create(self.data, 'C')

    def opened(self):
        return [f['name'] for f in folders.load(self.data,
                                                store.load(self.data))
                if not f['collapsed']]

    def test_close_and_open_all(self):
        folders.set_all_collapsed(self.data, True)
        self.assertEqual(self.opened(), [])
        folders.set_all_collapsed(self.data, False)
        self.assertEqual(self.opened(), ['A', 'B', 'C'])
        folders.set_all_collapsed(self.data, True, 'b')
        self.assertEqual(self.opened(), ['B'])

    def test_keep_one_open(self):
        folders.keep_one_open(self.data)
        self.assertEqual(self.opened(), ['A'])
        folders.set_all_collapsed(self.data, True)
        folders.keep_one_open(self.data)
        self.assertEqual(self.opened(), [])


@helpers.needs_display
class ManySessions(GtkTestCase):
    def setUp(self):
        super().setUp()
        self.data = os.path.join(self.folder, 'ssh_servers.json')
        store.save(self.data, [self.session(name='s%03d' % i,
                                            folder='f%d' % (i % 8))
                               for i in range(120)])
        self.patch(panel, 'data_file', return_value=self.data)
        self.patch(panel, 'refresh_all', lambda: self.panel.refresh())
        self.win = self.window()
        self.panel = panel.SessionPanel(self.win)
        self.win.add(self.panel)
        self.win.set_default_size(250, 400)
        self.win.show_all()
        pump(400)
        self.adjustment = self.panel.scroll.get_vadjustment()

    def folder_row(self, name):
        return next(r for r in self.panel.list.get_children()
                    if not r.session_id and r.folder == name)

    def opened(self):
        return [f['name'] for f in folders.load(self.data,
                                                store.load(self.data))
                if not f['collapsed']]

    def scroll_to(self, value):
        self.adjustment.set_value(value)
        pump(100)

    def test_the_list_scrolls_with_a_bar_in_sight(self):
        self.assertGreater(self.adjustment.get_upper(),
                           self.adjustment.get_page_size() * 5)
        self.assertFalse(self.panel.scroll.get_overlay_scrolling())
        self.assertTrue(self.panel.scroll.get_vscrollbar().get_mapped())
        self.scroll_to(10 ** 6)
        last = self.panel.list.get_children()[-1].get_allocation()
        self.assertAlmostEqual(
            self.adjustment.get_value() + self.adjustment.get_page_size(),
            last.y + last.height, delta=2)

    def test_reloading_keeps_the_position(self):
        self.scroll_to(900)
        self.panel.refresh()
        pump(200)
        self.assertEqual(self.adjustment.get_value(), 900)

    def test_dragging_to_an_edge_scrolls(self):
        scrolling = tree._AutoScroll(self.panel.list)
        self.addCleanup(scrolling.stop)
        self.scroll_to(500)
        page = self.adjustment.get_page_size()
        scrolling.pointer(500 + page - 5)
        pump(200)
        lower = self.adjustment.get_value()
        self.assertGreater(lower, 500)
        scrolling.pointer(lower + 5)
        pump(200)
        self.assertLess(self.adjustment.get_value(), lower)
        scrolling.pointer(self.adjustment.get_value() + page / 2)
        stopped = self.adjustment.get_value()
        pump(150)
        self.assertEqual(self.adjustment.get_value(), stopped)

    def test_buttons_close_and_open_all(self):
        self.panel.collapse_button.clicked()
        self.assertEqual(self.opened(), [])
        self.assertEqual(len(self.panel.list.get_children()), 9)  # + heading
        self.panel.expand_button.clicked()
        self.assertEqual(len(self.opened()), 8)
        self.panel.search.set_text('s00')
        self.assertFalse(self.panel.collapse_button.get_sensitive())
        self.assertFalse(self.panel.expand_button.get_sensitive())

    def test_one_folder_open_at_a_time(self):
        settings.save(self.folder, single_folder=True)
        self.panel.collapse_button.clicked()
        self.assertFalse(self.panel.expand_button.get_sensitive())
        for name in ('f2', 'f5'):
            self.panel.list.emit('row-activated', self.folder_row(name))
            self.assertEqual(self.opened(), [name])
        self.panel.list.emit('row-activated', self.folder_row('f5'))
        self.assertEqual(self.opened(), [])
        self.panel.list.emit('row-activated', self.folder_row('f1'))
        self.patch(panel.SessionPanel, '_ask_name', return_value='new')
        self.panel.add_folder()
        self.assertEqual(self.opened(), ['new'])

    def test_without_the_option_folders_stay_open(self):
        self.panel.collapse_button.clicked()
        for name in ('f2', 'f5'):
            self.panel.list.emit('row-activated', self.folder_row(name))
        self.assertEqual(self.opened(), ['f2', 'f5'])

    def test_no_folder_no_buttons(self):
        os.unlink(folders.path_for(self.data)) if os.path.exists(
            folders.path_for(self.data)) else None
        store.save(self.data, [self.session()])
        self.panel.refresh()
        self.assertFalse(self.panel.collapse_button.get_visible())
        self.assertFalse(self.panel.expand_button.get_visible())


@helpers.needs_display
class SingleFolderPreference(GtkTestCase):
    def test_turning_it_on_leaves_one_folder_open(self):
        from ssh_sidebar_lib.ui import prefs_page, sidebar
        data = os.path.join(self.folder, 'ssh_servers.json')
        store.save(data, [self.session(name='a', folder='A'),
                          self.session(name='b', folder='B')])
        self.patch(sidebar, 'data_file', return_value=data)
        self.patch(sidebar, 'get_config_dir', return_value=self.folder)
        refreshed = self.patch(sidebar, 'refresh_all')
        changed = []
        page = prefs_page.build(settings.load(self.folder),
                                lambda *a: changed.append(a))
        self.assertFalse(page.single_folder.get_active())
        page.single_folder.set_active(True)
        self.assertEqual(changed, [('single_folder', True)])
        sidebar._save_setting(*changed[0])
        self.assertTrue(settings.load(self.folder)['single_folder'])
        self.assertEqual([f['collapsed'] for f in
                          folders.load(data, store.load(data))],
                         [False, True])
        refreshed.assert_called()


if __name__ == '__main__':
    unittest.main()
