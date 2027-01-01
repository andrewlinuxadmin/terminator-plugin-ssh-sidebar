"""Uninstalling, always on temporary folders."""

import os
import unittest
from unittest import mock

import helpers
from helpers import GtkTestCase
from ssh_sidebar_lib import install, uninstall

if helpers.has_display():
    from gi.repository import Gtk

    from ssh_sidebar_lib.ui import sidebar


class Files(helpers.TestCase):
    def setUp(self):
        super().setUp()
        self.plugins = self.path('plugins')
        for name in ('plugins/ssh_sidebar.py', 'plugins/ssh_sidebar_lib/a.py',
                     'plugins/other.py', 'plugins/__pycache__/other.x.pyc',
                     'plugins/__pycache__/ssh_sidebar.x.pyc',
                     install.BACKUP + '/old', 'ssh_servers.json',
                     'ssh_sidebar.json'):
            os.makedirs(os.path.dirname(self.path(name)), exist_ok=True)
            open(self.path(name), 'w').close()

    def path(self, name):
        return os.path.join(self.folder, name)

    def test_removes_the_plugin_and_keeps_the_rest(self):
        uninstall.remove(self.plugins)
        uninstall.remove(self.plugins)  # twice is harmless
        self.assertEqual(sorted(os.listdir(self.folder)),
                         ['plugins', 'ssh_servers.json', 'ssh_sidebar.json'])
        self.assertEqual(sorted(os.listdir(self.plugins)),
                         ['__pycache__', 'other.py'])
        self.assertEqual(os.listdir(self.path('plugins/__pycache__')),
                         ['other.x.pyc'])

    def test_a_linked_library_keeps_its_target(self):
        os.rename(self.path('plugins/ssh_sidebar_lib'), self.path('real'))
        os.symlink(self.path('real'), self.path('plugins/ssh_sidebar_lib'))
        uninstall.remove(self.plugins)
        self.assertEqual(os.listdir(self.path('real')), ['a.py'])

    def test_a_git_checkout_is_not_deleted(self):
        os.mkdir(self.path('plugins/.git'))
        with self.assertRaises(install.UpdateError):
            uninstall.remove(self.plugins)
        self.assertTrue(os.path.exists(self.path('plugins/ssh_sidebar.py')))


@helpers.needs_display
class Confirmation(GtkTestCase):
    def setUp(self):
        super().setUp()
        self.remove = self.patch(uninstall, 'remove')
        self.disable = self.patch(sidebar, '_disable_plugin')
        self.error = self.patch(sidebar, 'show_error')
        self.patch(sidebar.prefs_page, 'uninstall')
        self.shown = self.patch(Gtk.MessageDialog, 'show')

    def answer(self, response):
        with mock.patch.object(Gtk.MessageDialog, 'run',
                               return_value=response):
            sidebar._uninstall(None)

    def test_nothing_happens_without_confirmation(self):
        for response in (Gtk.ResponseType.CANCEL,
                         Gtk.ResponseType.DELETE_EVENT):
            self.answer(response)
        self.remove.assert_not_called()
        self.disable.assert_not_called()

    def test_confirmed(self):
        self.answer(Gtk.ResponseType.OK)
        self.remove.assert_called_once_with(install.plugins_folder())
        self.disable.assert_called_once_with()
        self.shown.assert_called_once()

    def test_it_warns_about_what_is_not_done(self):
        self.patch(sidebar, '_pending', return_value=['still running'])
        detail = self.patch(Gtk.MessageDialog, 'format_secondary_text')
        self.answer(Gtk.ResponseType.CANCEL)
        self.assertIn('still running', detail.call_args[0][0])

    def test_disabling_says_what_goes_on(self):
        self.patch(sidebar, '_pending', return_value=['still running'])
        self.patch(sidebar.plugin.PluginRegistry(), 'instances', {})
        self.patch(sidebar, '_stop_watching')
        sidebar._detach_if_disabled()
        self.shown.assert_called_once()

    def test_failure_leaves_the_plugin_enabled(self):
        self.remove.side_effect = OSError('read only')
        self.answer(Gtk.ResponseType.OK)
        self.disable.assert_not_called()
        self.assertEqual(self.error.call_args[0][2], 'read only')


if __name__ == '__main__':
    unittest.main()
