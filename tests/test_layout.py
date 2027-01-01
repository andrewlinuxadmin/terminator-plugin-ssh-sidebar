"""Side, width, shortcuts, and how a connected terminal looks."""

import ast
import os
import unittest
from unittest import mock

import helpers
from helpers import GtkTestCase, pump

from ssh_sidebar_lib.ui import connect
from ssh_sidebar_lib import folders, settings, store

if helpers.has_display():
    from gi.repository import Gdk, Gtk

    from ssh_sidebar_lib.ui import dialog, panel, shortcuts, sidebar
    from test_sidebar import SidebarCase
else:
    SidebarCase = GtkTestCase


def key(keyval, state=0):
    return mock.Mock(keyval=keyval, state=Gdk.ModifierType(state))


class Layout(helpers.TestCase):
    def test_the_plugin_folder_holds_only_what_it_runs_with(self):
        """It is copied as it is by the installer and the updater."""
        library = os.path.join(helpers.PLUGINS, 'ssh_sidebar_lib')
        other = []
        for root, folders_, names in os.walk(library):
            folders_[:] = [f for f in folders_ if f != '__pycache__']
            other += [os.path.relpath(os.path.join(root, name), library)
                      for name in names
                      if not name.endswith(('.py', '.svg', '.json'))
                      and name != 'report.sh'
                      or name.startswith('test_')]
            other += [f for f in folders_ if f not in ('ui', 'icons',
                                                       'translations')]
        self.assertEqual(other, [])


    def test_only_the_interface_loads_gtk_and_terminator(self):
        """The command line and askpass.py use the rest."""
        library = os.path.join(helpers.PLUGINS, 'ssh_sidebar_lib')
        wrong = []
        for name in os.listdir(library):
            if not name.endswith('.py'):
                continue
            with open(os.path.join(library, name), encoding='utf-8') as handle:
                tree = ast.parse(handle.read())
            for node in ast.walk(tree):
                if isinstance(node, ast.ImportFrom):
                    module = node.module or ''
                    used = ['%s.%s' % (module, a.name) for a in node.names]
                elif isinstance(node, ast.Import):
                    used = [a.name for a in node.names]
                else:
                    continue
                wrong += [(name, u) for u in used if u.startswith(
                    ('terminatorlib', 'gi.repository.Gtk',
                     'gi.repository.Gdk', 'ssh_sidebar_lib.ui'))]
        self.assertEqual(wrong, [])


class Settings(helpers.TestCase):
    def test_wrong_values_fall_back(self):
        settings.save(self.folder, side='top', width=5)
        values = settings.load(self.folder)
        self.assertEqual((values['side'], values['width']), ('left', 220))


@helpers.needs_display
class Side(SidebarCase):
    def attach(self, **values):
        settings.save(self.folder, **values)
        top, child = self.filled()
        top.get_visible_terminals = lambda: {}
        sidebar._attach(top)
        top.set_default_size(900, 400)
        top.show_all()
        pump(300)
        return top, child, top._ssh_paned

    def test_right_side(self):
        top, child, paned = self.attach(side='right', width=300)
        self.assertIs(paned.get_child1(), child)
        self.assertIs(sidebar._window_get_child(top), child)
        self.assertAlmostEqual(sidebar._sidebar(paned).get_allocated_width(),
                               300, delta=8)
        sidebar._detach(top)
        self.assertIs(Gtk.Bin.get_child(top), child)

    def test_dragged_width_is_saved(self):
        _top, _child, paned = self.attach(width=250)
        self.assertEqual(paned.get_position(), 250)
        self.patch(sidebar, 'SAVE_WIDTH_AFTER', 50)
        paned.set_position(330)
        for _ in range(50):  # a loaded machine takes longer than the delay
            pump(100)
            if settings.load(self.folder)['width'] == 330:
                break
        self.assertEqual(settings.load(self.folder)['width'], 330)

    def test_changing_side_keeps_it_hidden(self):
        top, child, _paned = self.attach()
        sidebar._set_visible(top, False)
        settings.save(self.folder, side='right')
        sidebar._move_sidebars()
        paned = top._ssh_paned
        self.assertIs(paned.get_child1(), child)
        self.assertFalse(sidebar._sidebar(paned).get_visible())

    def test_shortcuts(self):
        top, _child, paned = self.attach()
        focus = self.patch(sidebar, '_focus_terminal')
        control = (Gdk.ModifierType.CONTROL_MASK
                   | Gdk.ModifierType.SHIFT_MASK)
        self.assertTrue(sidebar._on_key(top, key(Gdk.KEY_B, control)))
        self.assertFalse(sidebar._sidebar(paned).get_visible())
        focus.assert_called_once()
        self.assertTrue(sidebar._on_key(top, key(Gdk.KEY_H, control)))
        self.assertTrue(sidebar._sidebar(paned).get_visible())
        self.assertTrue(top._ssh_panel.search.is_focus())
        self.assertFalse(sidebar._on_key(top, key(Gdk.KEY_b)))
        settings.save(self.folder, shortcut_toggle='')
        self.assertFalse(sidebar._on_key(top, key(Gdk.KEY_B, control)))


@helpers.needs_display
class ShortcutField(GtkTestCase):
    def test_takes_the_keys(self):
        chosen = []
        field = shortcuts.field('<Control>k', chosen.append)
        self.assertEqual(field.get_text(), 'Ctrl+K')
        for keyval, state in ((Gdk.KEY_a, 0),  # would steal typing
                              (Gdk.KEY_Tab, 0),
                              (Gdk.KEY_F9, 0),
                              (Gdk.KEY_J, Gdk.ModifierType.MOD1_MASK),
                              (Gdk.KEY_BackSpace, 0)):
            field.emit('key-press-event', self.event(keyval, state))
        self.assertEqual(chosen, [''])  # F9 and Alt+J are the programs'

    def event(self, keyval, state):
        event = Gdk.Event.new(Gdk.EventType.KEY_PRESS)
        event.key.keyval = keyval
        event.key.state = Gdk.ModifierType(state)
        return event


@helpers.needs_display
class Search(GtkTestCase):
    def test_down_and_escape(self):
        data = os.path.join(self.folder, 'ssh_servers.json')
        store.save(data, [self.session(name='a')])
        self.patch(panel, 'data_file', return_value=data)
        current = self.patch(panel, 'current_terminal')
        owner = mock.Mock()
        owner.get_visible_terminals.return_value = {1: None}
        window = self.window()
        side = panel.SessionPanel(window)
        window.add(side)
        window.show_all()
        side.window = owner
        self.assertTrue(side._on_search_key(side.search, key(Gdk.KEY_Down)))
        self.assertEqual(len(side.list.get_selected_rows()), 1)
        side.search.set_text('x')
        side._on_search_key(side.search, key(Gdk.KEY_Escape))
        self.assertEqual(side.search.get_text(), '')
        side._on_search_key(side.search, key(Gdk.KEY_Escape))
        current.return_value.grab_focus.assert_called_once()


@helpers.needs_display
class Looks(GtkTestCase):
    def test_name_and_profile_of_the_terminal(self):
        config = self.patch(connect, 'Config')
        config.return_value.list_profiles.return_value = ['prod']
        terminal = mock.Mock()
        source = mock.Mock(_ssh_before=None)
        source.get_profile.return_value = 'default'
        connect._dress(terminal, self.session(name='db', profile='prod'),
                       source)
        terminal.titlebar.set_custom_string.assert_called_once_with('db')
        terminal.force_set_profile.assert_called_once_with(None, 'prod')
        terminal.reset_mock()
        connect._dress(terminal, self.session(profile='gone'), source)
        terminal.force_set_profile.assert_not_called()

    def test_form_fields(self):
        form = dialog.SessionDialog(None, self.session(
            color='#3584e4', favorite=True, profile='kept'))
        self.addCleanup(form.dialog.destroy)
        read = form.read()
        self.assertEqual((read['color'], read['favorite'], read['profile']),
                         ('#3584e4', True, 'kept'))

    def test_color_from_the_folder(self):
        data = os.path.join(self.folder, 'ssh_servers.json')
        store.save(data, [self.session(folder='A'),
                          self.session(folder='A', color='#111111')])
        folders.set_defaults(data, 'A', {'color': '#222222'})
        self.assertEqual([s['color'] for s in folders.displayed(
            data, store.load(data))], ['#222222', '#111111'])


if __name__ == '__main__':
    unittest.main()
