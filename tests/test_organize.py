"""Favorites, recent sessions, several at once, duplicates and the trash."""

import os
import subprocess
import sys
import time
import unittest
from unittest import mock

import helpers
from helpers import GtkTestCase, pump, texts, walk
from ssh_sidebar_lib import folders, recent, settings, store, trash
from ssh_sidebar_lib.ui import tree

if helpers.has_display():
    from gi.repository import Gtk

    from ssh_sidebar_lib import vault
    from ssh_sidebar_lib.ui import dialog, panel, trash_ui


class Case(helpers.TestCase):
    def setUp(self):
        super().setUp()
        self.data = os.path.join(self.folder, 'ssh_servers.json')
        store.save(self.data, [
            self.session(id='1', name='a', has_password=True),
            self.session(id='2', name='b', favorite=True),
            self.session(id='3', name='c')])

    def names(self):
        return [s['name'] for s in store.load(self.data)]


class Lists(Case):
    def test_recent_is_newest_first_without_repeats(self):
        for session_id in ('1', '2', '1'):
            recent.add(self.data, session_id)
        self.assertEqual(recent.load(self.data), ['1', '2'])
        for number in range(50):
            recent.add(self.data, str(number))
        self.assertEqual(len(recent.load(self.data)), recent.KEPT)

    def test_sections(self):
        def shown(search=''):
            return [(item if isinstance(item, str) else item['name'])
                    for _kind, item, _flag in tree.rows(
                        store.load(self.data), [], search, ['3', 'gone'])]

        self.assertEqual(shown(), ['favorites', 'b', 'recent', 'c',
                                   'all_sessions', 'a', 'b', 'c'])
        self.assertEqual(shown('zz'), [])
        self.assertEqual(shown('b'), ['b'])  # no sections while searching

    def test_trash_and_back(self):
        self.assertEqual(trash.remove(self.data, ['1', '3', 'gone']), 2)
        self.assertEqual(self.names(), ['b'])
        self.assertEqual(len(trash.load(self.data)), 2)
        store.save(self.data, store.load(self.data)
                   + [self.session(name='A')])
        self.assertEqual(trash.restore(self.data, ['1']), ['a (2)'])
        restored = store.find(store.load(self.data), '1')
        self.assertFalse(restored['has_password'])
        self.assertEqual([e['session']['id']
                          for e in trash.load(self.data)], ['3'])

    def test_wrong_trash_file(self):
        with open(os.path.join(self.folder, trash.FILE), 'w') as handle:
            handle.write('[1, {"removed": "x"}]')
        self.assertEqual(trash.load(self.data), [])


class Purge(Case):
    def entries(self):
        return [e['session']['id'] for e in trash.load(self.data)]

    def aged(self, days, session_id):
        return {'removed': time.strftime(trash.TIME, time.localtime(
            time.time() - days * 86400)),
            'session': self.session(id=session_id, name=session_id)}

    def fill(self, *entries):
        store.write(os.path.join(self.folder, trash.FILE), list(entries))

    def test_off_by_default(self):
        self.fill(self.aged(999, 'x'))
        self.assertEqual(trash.purge(self.data), 0)
        self.assertEqual(self.entries(), ['x'])

    def test_only_what_is_older_than_the_days(self):
        settings.save(self.folder, trash_purge=True, trash_days=7)
        odd = dict(self.aged(0, 'odd'), removed='not a date')
        self.fill(self.aged(1, 'new'), self.aged(8, 'old'), odd)
        self.assertEqual(trash.purge(self.data), 1)
        self.assertEqual(self.entries(), ['new', 'odd'])

    def test_also_when_removing(self):
        settings.save(self.folder, trash_purge=True, trash_days=7)
        self.fill(self.aged(30, 'old'))
        trash.remove(self.data, ['3'])
        self.assertEqual(self.entries(), ['3'])


@helpers.needs_display
class Preferences(GtkTestCase):
    def test_switches_and_numbers(self):
        from ssh_sidebar_lib.ui import prefs_page
        changed = []
        page = prefs_page.build(settings.load(self.folder),
                                lambda *a: changed.append(a))
        self.assertTrue(page.recent_count.get_sensitive())
        self.assertFalse(page.trash_days.get_sensitive())
        page.show_recent.set_active(False)
        page.trash_purge.set_active(True)
        page.trash_days.set_value(15)
        self.assertFalse(page.recent_count.get_sensitive())
        self.assertTrue(page.trash_days.get_sensitive())
        self.assertEqual(changed, [('show_recent', False),
                                   ('trash_purge', True), ('trash_days', 15)])


@helpers.needs_display
class Panel(GtkTestCase):
    names = Case.names

    def setUp(self):
        super().setUp()
        self.data = os.path.join(self.folder, 'ssh_servers.json')
        store.save(self.data, [
            self.session(id='1', name='a', has_password=True),
            self.session(id='2', name='b'), self.session(id='3', name='c')])
        self.patch(panel, 'data_file', return_value=self.data)
        self.patch(panel, 'refresh_all', lambda: self.panel.refresh())
        self.patch(vault, 'clear')
        self.win = self.window()
        self.panel = panel.SessionPanel(self.win)
        self.win.add(self.panel)
        self.win.show_all()

    def select(self, *names):
        self.panel.list.unselect_all()
        for row in self.panel.list.get_children():
            if texts(row)[0] in names:
                self.panel.list.select_row(row)

    def titles(self):
        return [texts(row)[0] for row in self.panel.list.get_children()]

    def labels(self, menu):
        return [texts(i)[0] for i in menu.get_children()
                if not isinstance(i, Gtk.SeparatorMenuItem)]

    def test_several_sessions(self):
        self.select('a', 'b')
        self.assertFalse(self.panel.edit_button.get_sensitive())
        self.assertTrue(self.panel.connect_button.get_sensitive())
        row = self.panel.list.get_selected_rows()[0]
        self.assertEqual(self.labels(self.panel._menu(row)), [
            'Connect all in splits', 'Add to favorites', 'Move to folder',
            'Remove…'])
        self.panel.set_favorite(['1', '2'], True)
        self.assertEqual(self.titles()[:3], ['Favorites', 'a', 'b'])
        self.select('a', 'b')
        self.patch(Gtk.MessageDialog, 'run',
                   return_value=Gtk.ResponseType.OK)
        self.panel.remove_button.clicked()
        self.assertEqual(self.names(), ['c'])
        self.assertEqual(len(trash.load(self.data)), 2)

    def test_dragging_one_of_the_selected_moves_all(self):
        self.select('a', 'c')
        self.panel.move_session('1', 'F')
        self.assertEqual([s['folder'] for s in store.load(self.data)
                          if s['name'] != 'b'], ['F', 'F'])

    def test_recent_after_connecting_and_its_setting(self):
        recent.add(self.data, '3')
        self.panel.refresh()
        self.assertEqual(self.titles()[:3], ['Recent', 'c', 'All sessions'])
        settings.save(self.folder, show_recent=False)
        self.panel.refresh()
        self.assertEqual(self.titles(), ['a', 'b', 'c'])

    def test_connect_all_asks_when_they_are_many(self):
        opened = self.patch(panel, 'connect_many')
        single = self.patch(panel, 'connect')
        run = self.patch(Gtk.MessageDialog, 'run',
                         return_value=Gtk.ResponseType.CANCEL)
        many = [self.session(name=str(n)) for n in range(panel.MANY + 1)]
        self.panel.connect_all(many)
        opened.assert_not_called()
        run.return_value = Gtk.ResponseType.OK
        self.panel.connect_all(many)
        self.assertEqual(len(opened.call_args[0][1]), panel.MANY + 1)
        self.panel.connect_all(many[:1])
        single.assert_called_once()
        self.panel.connect_all([])

    def test_duplicate_has_no_password(self):
        answers = [Gtk.ResponseType.OK]
        original = dialog.SessionDialog.__init__

        def init(form, *args, **kwargs):
            original(form, *args, **kwargs)
            form.dialog.run = lambda: answers.pop(0)

        self.patch(dialog.SessionDialog, '__init__', new=init)
        self.panel.duplicate_session('1')
        copy = store.load(self.data)[-1]
        self.assertEqual((copy['name'], copy['has_password'], copy['host']),
                         ('a (2)', False, 'example.com'))
        self.assertNotEqual(copy['id'], '1')

    def test_restore_window(self):
        trash.remove(self.data, ['2'])
        done = mock.Mock()

        def run(window):
            for widget in walk(window):
                if isinstance(widget, Gtk.CheckButton):
                    widget.set_active(True)
            return Gtk.ResponseType.OK

        self.patch(Gtk.Dialog, 'run', new=run)
        trash_ui.restore(None, self.data, done)
        done.assert_called_once()
        self.assertEqual(sorted(self.names()), ['a', 'b', 'c'])
        self.patch(Gtk.MessageDialog, 'run', new=lambda _d: 0)
        trash_ui.restore(None, self.data, done)  # nothing left to restore
        done.assert_called_once()


def completion_of(data, *words):
    script = os.path.join(helpers.PLUGINS, 'ssh_sidebar_lib',
                          'ssh-sidebar-cli.py')
    return subprocess.run(
        [sys.executable, '-B', script, '__complete', '--', '--file', data,
         *words], capture_output=True, text=True, timeout=30).stdout


class CommandLine(Case):
    def run_cli(self, *args):
        script = os.path.join(helpers.PLUGINS, 'ssh_sidebar_lib',
                              'ssh-sidebar-cli.py')
        done = subprocess.run(
            [sys.executable, '-B', script, '--file', self.data, *args],
            capture_output=True, text=True, timeout=30)
        self.assertEqual(done.returncode, 0, done.stderr)
        return done.stdout

    def test_duplicate_remove_and_restore(self):
        self.run_cli('duplicate', 'a')
        self.run_cli('duplicate', 'a', 'other')
        self.assertEqual(self.names(), ['a', 'b', 'c', 'a (2)', 'other'])
        copy = store.load(self.data)[-1]
        self.assertFalse(copy['has_password'])
        self.run_cli('remove', 'c', '--yes')
        self.assertIn('c\texample.com\t', self.run_cli('trash', 'list'))
        self.assertEqual(completion_of(self.data, 'trash', 'restore', ''),
                         'c\texample.com\n')
        self.run_cli('trash', 'restore', 'C')
        self.assertIn('c', self.names())
        self.assertEqual(trash.load(self.data), [])

    def test_look_of_a_session_and_what_it_inherits(self):
        self.run_cli('edit', 'c', '--color', '#3584e4', '--favorite',
                     '--profile', 'prod', '--folder', 'F')
        session = store.load(self.data)[2]
        self.assertEqual(
            (session['color'], session['favorite'], session['profile']),
            ('#3584e4', True, 'prod'))
        folders.set_defaults(self.data, 'F', {'user': 'ops'})
        shown = self.run_cli('show', 'c')
        self.assertIn('ops (from the folder "F")', shown)
        self.run_cli('edit', 'c', '--no-favorite')
        self.assertFalse(store.load(self.data)[2]['favorite'])


if __name__ == '__main__':
    unittest.main()
