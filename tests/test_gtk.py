"""Session form and preferences page; skipped when there is no display."""

import os
import unittest
from unittest import mock

import helpers
from helpers import GtkTestCase, texts
from ssh_sidebar_lib import i18n, settings, store

if helpers.has_display():
    from gi.repository import Gtk

    from ssh_sidebar_lib import vault
    from ssh_sidebar_lib.ui import dialog, prefs_page


@helpers.needs_display
class SessionDialogTest(GtkTestCase):
    def open(self, session):
        form = dialog.SessionDialog(self.window(), session)
        self.addCleanup(form.dialog.destroy)
        return form

    def test_reading_back_keeps_every_field(self):
        session = self.session(
            port='22', user='me', x11='X', agent=True, jump='b',
            options=['A=b', 'C=d'], local_forwards='1:a:1')
        self.assertEqual(self.open(session).read(), session)

    def test_typing_a_password_marks_it_as_saved(self):
        form = self.open(self.session())
        form.widgets['password'].set_text('x')
        self.assertTrue(form.read()['has_password'])

    def test_empty_field_keeps_and_checkbox_forgets(self):
        form = self.open(self.session(has_password=True))
        self.assertTrue(form.read()['has_password'])
        form.widgets['forget_password'].set_active(True)
        self.assertFalse(form.read()['has_password'])

    def test_save_stores_the_secret_outside_the_session(self):
        stored = self.patch(vault, 'store')
        form = self.open(self.session())
        form.widgets['password'].set_text('s3cret')
        self.patch(form.dialog, 'run', return_value=Gtk.ResponseType.OK)
        saved = []
        form.run(saved.append)
        stored.assert_called_once_with(
            saved[0]['id'], 'password', 'SSH password: web', 's3cret')
        self.assertNotIn('s3cret', str(saved))

    def test_a_rejected_check_stores_nothing(self):
        stored = self.patch(vault, 'store')
        shown = self.patch(dialog, 'show_error')
        form = self.open(self.session())
        form.widgets['password'].set_text('s3cret')
        self.patch(form.dialog, 'run', side_effect=[
            Gtk.ResponseType.OK, Gtk.ResponseType.CANCEL])
        saved = []
        form.run(saved.append, lambda session: 'taken')
        shown.assert_called_once()
        stored.assert_not_called()
        self.assertEqual(saved, [])

    def test_labels_are_translated(self):
        i18n.use('es')
        form = self.open(self.session(name=''))
        self.assertEqual(form.dialog.get_title(), 'Nueva sesión SSH')
        self.assertIn('Contraseña', texts(form.dialog.get_content_area()))


@helpers.needs_display
class PreferencesPageTest(GtkTestCase):
    """The Plugins tab pane, in a fake editor."""

    def setUp(self):
        super().setUp()
        self.label = Gtk.Label(label='no options')
        self.paned = Gtk.Paned()
        self.paned.pack1(Gtk.Label(label='list'), False, False)
        self.paned.pack2(self.label, True, False)
        self.window().add(self.paned)
        self.editor = mock.Mock(spec=['builder'])
        self.editor.builder.get_object.return_value = self.label
        self.chosen = []

    def show(self, name, enabled=True, open_on_start=True):
        prefs_page.show(self.editor, name, lambda: enabled,
                        lambda *change: self.chosen.append(change),
                        lambda: dict(settings.DEFAULTS,
                                     open_on_start=open_on_start))
        shown = self.paned.get_child2()
        if isinstance(shown, Gtk.ScrolledWindow):  # around our page
            return shown.get_child().get_child()
        return shown

    def test_our_plugin_shows_the_language_choice(self):
        page = self.show('SSHSidebar')
        self.assertIn('Language', texts(page))
        self.assertEqual(len(page.language.get_model()),
                         len(i18n.available()) + 1)
        page.language.set_active_id('it')
        self.assertEqual(self.chosen, [('language', 'it')])

    def test_a_tall_page_scrolls_and_has_sections(self):
        page = self.show('SSHSidebar')
        scrolled = self.paned.get_child2()
        self.assertIsInstance(scrolled, Gtk.ScrolledWindow)
        self.assertLess(scrolled.get_preferred_height()[0], 300)
        self.assertGreater(page.get_preferred_height()[0], 300)
        for title in ('Appearance', 'Sessions', 'Files and editor',
                      'Advanced'):
            self.assertIn(title, texts(page))

    def test_startup_checkbox(self):
        page = self.show('SSHSidebar', open_on_start=False)
        self.assertFalse(page.open_on_start.get_active())
        page.open_on_start.set_active(True)
        self.assertEqual(self.chosen, [('open_on_start', True)])

    def test_refresh_interval_and_update_check(self):
        page = self.show('SSHSidebar')
        self.assertEqual(page.refresh_interval.get_value_as_int(), 5)
        page.refresh_interval.set_value(0)
        page.check_updates.set_active(False)
        self.assertEqual(self.chosen, [('refresh_interval', 0),
                                       ('check_updates', False)])

    def test_other_or_disabled_plugins_keep_the_original_notice(self):
        for name, enabled in (('Logger', True), ('SSHSidebar', False)):
            self.show('SSHSidebar')
            self.assertIs(self.show(name, enabled), self.label)

    def test_install_and_uninstall_restore_the_editor(self):
        editor = prefs_page.PrefsEditor
        before = editor.set_plugin, editor.on_plugin_toggled
        prefs_page.uninstall()
        for _ in range(2):
            prefs_page.install(lambda: True, lambda *a: None, dict)
        prefs_page.uninstall()
        self.assertEqual(
            (editor.set_plugin, editor.on_plugin_toggled), before)


if __name__ == '__main__':
    unittest.main()
