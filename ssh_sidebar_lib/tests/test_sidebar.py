"""Fitting the sidebar into a window, without running Terminator."""

import os
import unittest
from unittest import mock

import helpers
from helpers import GtkTestCase, texts, walk

if helpers.has_display():
    from gi.repository import Gtk

    import ssh_sidebar
    from ssh_sidebar_lib import panel, settings


class SidebarCase(GtkTestCase):
    def setUp(self):
        super().setUp()
        self.patch(panel, 'data_file', return_value=os.path.join(
            self.folder, 'ssh_servers.json'))
        self.patch(ssh_sidebar, 'get_config_dir', return_value=self.folder)
        patcher = mock.patch.dict(ssh_sidebar._original, {
            'add_gtk': Gtk.Window.add, 'remove_gtk': Gtk.Window.remove})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.patch(ssh_sidebar, '_enabled', new=True)
        self.terminator = self.patch(ssh_sidebar, 'Terminator').return_value
        self.terminator.windows = []

    def filled(self):
        window = self.window()
        child = Gtk.Label(label='terminal')
        window.add(child)
        self.terminator.windows.append(window)
        return window, child

    def box(self, window):
        return window._ssh_paned.get_child1()


@helpers.needs_display
class AttachTest(SidebarCase):
    def setUp(self):
        super().setUp()
        self.top, self.child = self.filled()
        ssh_sidebar._attach(self.top)

    def test_child_still_sees_the_window_as_parent(self):
        self.assertIs(ssh_sidebar._window_get_child(self.top), self.child)
        self.assertIs(self.child.get_parent(), self.top)

    def test_attaching_twice_keeps_one_sidebar(self):
        paned = self.top._ssh_paned
        ssh_sidebar._attach(self.top)
        self.assertIs(self.top._ssh_paned, paned)

    def test_detach_restores_the_window(self):
        ssh_sidebar._detach(self.top)
        ssh_sidebar._detach(self.top)
        self.assertIs(Gtk.Bin.get_child(self.top), self.child)
        self.assertNotIn('get_parent', self.child.__dict__)
        self.assertIsNone(self.top._ssh_panel)

    def test_window_without_a_child(self):
        empty = self.window()
        ssh_sidebar._attach(empty)
        self.assertIsNone(ssh_sidebar._window_get_child(empty))
        ssh_sidebar._detach(empty)
        self.assertIsNone(Gtk.Bin.get_child(empty))

    def test_close_button_hides_and_menu_shows_again(self):
        close = [w for w in walk(self.box(self.top))
                 if isinstance(w, Gtk.Button) and w.get_tooltip_text()
                 and w.get_tooltip_text().startswith('Hide')][0]
        close.clicked()
        self.assertFalse(self.box(self.top).get_visible())
        with mock.patch.object(self.child, 'get_toplevel',
                               return_value=self.top):
            items = []
            ssh_sidebar.SSHSidebar.callback(None, items, None, self.child)
        self.assertEqual(len(items), 1)
        self.assertFalse(items[0].get_active())
        items[0].set_active(True)
        self.assertTrue(self.box(self.top).get_visible())


@helpers.needs_display
class AddRemoveTest(SidebarCase):
    """The replacements of Window.add and Window.remove."""

    def setUp(self):
        super().setUp()
        self.win = self.window()
        self.win.disconnect_child = mock.Mock()
        # What Terminator's Window.add does, as far as we care
        self.patch(ssh_sidebar, '_original', new=dict(
            ssh_sidebar._original,
            add=lambda window, widget, metadata=None:
                Gtk.Window.add(window, widget),
            remove=mock.Mock(return_value=True)))

    def test_add_puts_the_child_beside_the_sidebar(self):
        before = Gtk.Window.add
        child = Gtk.Label()
        ssh_sidebar._window_add(self.win, child)
        self.assertIs(self.win._ssh_paned.get_child2(), child)
        self.assertIs(child.get_parent(), self.win)
        self.assertIs(Gtk.Window.add, before)

    def test_gtk_add_is_restored_after_an_error(self):
        before = Gtk.Window.add
        ssh_sidebar._original['add'] = mock.Mock(side_effect=RuntimeError)
        with self.assertRaises(RuntimeError):
            ssh_sidebar._window_add(self.win, Gtk.Label())
        self.assertIs(Gtk.Window.add, before)

    def test_disabled_plugin_adds_directly(self):
        child = Gtk.Label()
        with mock.patch.object(ssh_sidebar, '_enabled', False):
            ssh_sidebar._window_add(self.win, child)
        self.assertIs(Gtk.Bin.get_child(self.win), child)

    def test_remove_takes_only_the_child(self):
        child = Gtk.Label()
        ssh_sidebar._window_add(self.win, child)
        self.assertTrue(ssh_sidebar._window_remove(self.win, child))
        self.assertIsNone(self.win._ssh_paned.get_child2())
        self.assertNotIn('get_parent', child.__dict__)
        self.win.disconnect_child.assert_called_once_with(child)

    def test_remove_of_anything_else_is_forwarded(self):
        other = Gtk.Label()
        ssh_sidebar._window_remove(self.win, other)
        ssh_sidebar._original['remove'].assert_called_once_with(
            self.win, other)


@helpers.needs_display
class PatchTest(GtkTestCase):
    def test_unpatch_restores_terminator_window(self):
        window = ssh_sidebar.Window
        before = window.add, window.remove, window.get_child
        with mock.patch.object(ssh_sidebar, '_original', {}):
            ssh_sidebar._patch_window()
            ssh_sidebar._patch_window()
            self.assertIs(window.add, ssh_sidebar._window_add)
            ssh_sidebar._unpatch_window()
            ssh_sidebar._unpatch_window()
        self.assertEqual(
            (window.add, window.remove, window.get_child), before)


@helpers.needs_display
class LifecycleTest(SidebarCase):
    def test_open_on_start_setting(self):
        first, _ = self.filled()
        ssh_sidebar._attach(first)
        ssh_sidebar._save_setting('open_on_start', False)
        second, _ = self.filled()
        ssh_sidebar._attach(second)
        second.show_all()
        self.assertTrue(self.box(first).get_visible())
        self.assertFalse(self.box(second).get_visible())

    def test_changing_language_rebuilds_keeping_the_layout(self):
        window, child = self.filled()
        ssh_sidebar._attach(window)
        self.terminator.windows.append(self.window())  # without a sidebar
        paned = window._ssh_paned
        paned.set_position(300)
        ssh_sidebar._set_visible(window, False)
        ssh_sidebar._save_setting('language', 'fr')
        self.assertIn('Sessions SSH', texts(paned.get_child1()))
        self.assertFalse(paned.get_child1().get_visible())
        self.assertEqual(paned.get_position(), 300)
        self.assertIs(paned.get_child2(), child)

    def test_setting_write_error_is_reported(self):
        with mock.patch.object(settings, 'save', side_effect=OSError('ro')), \
                mock.patch.object(ssh_sidebar, 'show_error') as shown:
            ssh_sidebar._save_setting('open_on_start', False)
        shown.assert_called_once()

    def test_open_windows_get_a_sidebar(self):
        window, _ = self.filled()
        empty = self.window()
        self.terminator.windows.append(empty)
        ssh_sidebar._attach_open_windows()
        self.assertIsNotNone(ssh_sidebar._paned(window))
        self.assertIsNone(ssh_sidebar._paned(empty))

    def test_one_failing_window_does_not_stop_the_others(self):
        self.filled()
        self.filled()
        with mock.patch.object(ssh_sidebar, '_attach',
                               side_effect=RuntimeError) as attach, \
                mock.patch.object(ssh_sidebar, 'err'):
            ssh_sidebar._attach_open_windows()
        self.assertEqual(attach.call_count, 2)

    def test_disabling_removes_but_a_reload_does_not(self):
        window, child = self.filled()
        ssh_sidebar._attach(window)
        registry = self.patch(ssh_sidebar.plugin, 'PluginRegistry')
        registry.return_value.instances = {'SSHSidebar': object()}
        ssh_sidebar._detach_if_disabled()
        self.assertIsNotNone(ssh_sidebar._paned(window))
        registry.return_value.instances = {}
        ssh_sidebar._detach_if_disabled()
        self.assertIsNone(ssh_sidebar._paned(window))
        self.assertIs(Gtk.Bin.get_child(window), child)


if __name__ == '__main__':
    unittest.main()
