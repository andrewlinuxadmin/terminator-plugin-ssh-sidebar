"""The external editor chosen in the preferences."""

import os
import time
import unittest
from unittest import mock

import helpers
from helpers import GtkTestCase, pump

if helpers.has_display():
    from gi.repository import Gio, Gtk
    from ssh_sidebar_lib.ui import files_edit, prefs_page


@helpers.needs_display
class Chosen(GtkTestCase):
    def program(self, name='my editor', mode=0o700):
        """A program that writes down the arguments it got."""
        path = os.path.join(self.folder, name)
        with open(path, 'w') as handle:
            handle.write('#!/bin/sh\nprintf "%%s\\n" "$@" > "%s/got.new"\n'
                         'mv "%s/got.new" "%s/got"\n' % ((self.folder,) * 3))
        os.chmod(path, mode)
        return path

    def got(self):
        path = os.path.join(self.folder, 'got')
        end = time.monotonic() + 10
        while not os.path.exists(path) and time.monotonic() < end:
            pump(20)
        with open(path) as handle:
            return handle.read().splitlines()

    def app(self, exec_line):
        path = os.path.join(self.folder, 'x.desktop')
        with open(path, 'w') as handle:
            handle.write('[Desktop Entry]\nType=Application\nName=X\n'
                         'Exec=%s\n' % exec_line)
        return files_edit.DesktopAppInfo.new_from_filename(path)

    def test_what_is_wrong_with_a_path_is_said(self):
        good = self.program()
        plain = self.program('notes', 0o600)
        for value in ('', good, '"%s" -n %%f' % good, 'sh -c x'):
            self.assertEqual(files_edit.problem_of(value), '', value)
        for value, word in ((plain, 'not an executable'),
                            (self.folder, 'not an executable'),
                            (good + '-gone', 'No program'),
                            ('./relative/editor', 'No program'),
                            ('no-such-program-here', 'No program'),
                            ('"open', 'quotes'),
                            ('desktop:no.such.entry.desktop', 'no longer')):
            self.assertIn(word, files_edit.problem_of(value), value)
            with self.assertRaisesRegex(files_edit.Refused, word):
                files_edit.open_editor('/tmp/x', value)

    def test_a_path_with_spaces_runs_without_a_shell(self):
        files_edit.open_editor('/tmp/a b $(x)', self.program())
        self.assertEqual(self.got(), ['/tmp/a b $(x)'])

    def test_an_installed_program_gets_its_own_placeholders(self):
        app = self.app('"%s" --title %%c %%F' % self.program('editor'))
        self.patch(files_edit, 'app_of', return_value=app)
        files_edit.open_editor('/tmp/a b;$(x)', 'desktop:x.desktop')
        self.assertEqual(self.got(), ['--title', 'X', '/tmp/a b;$(x)'])

    def test_the_programs_listed_open_plain_text(self):
        app = self.app('true %f')
        hidden = mock.Mock()
        hidden.should_show.return_value = False
        named = mock.Mock(wraps=app)
        named.get_id.return_value = 'x.desktop'
        named.should_show.return_value = True
        listed = self.patch(Gio.AppInfo, 'get_all_for_type',
                            return_value=[named, hidden, named])
        self.assertEqual([e[:2] for e in files_edit.installed_editors()],
                         [('desktop:x.desktop', 'X')])
        listed.assert_called_with('text/plain')

    def choice(self, value):
        saved = []
        self.patch(files_edit, 'installed_editors', return_value=[
            ('desktop:a.desktop', 'Alpha', None)])
        found = prefs_page.EditorChoice(value, saved.append)
        window = self.window()
        window.add(found)
        window.show_all()
        return found, saved

    def test_saved_values_are_shown_as_they_were(self):
        for value, active, typed in (
                ('', '', False), ('code -w %f', 'other', True),
                ('desktop:a.desktop', 'desktop:a.desktop', False),
                ('desktop:gone.desktop', 'desktop:gone.desktop', False)):
            found, saved = self.choice(value)
            self.assertEqual(found.combo.get_active_id(), active, value)
            self.assertEqual(found.command.get_visible(), typed, value)
            self.assertEqual(found.value(), value)
            self.assertEqual(saved, [])

    def test_choosing_typing_and_browsing(self):
        found, saved = self.choice('')
        found.combo.set_active_id('desktop:a.desktop')
        found.combo.set_active_id('other')
        self.assertTrue(found.command.get_visible())
        found.entry.set_text('/no/such/editor')
        self.assertIn('No program', found.problem.get_text())
        self.assertTrue(found.problem.get_visible())
        program = self.program()
        chooser = self.patch(Gtk, 'FileChooserNative').return_value
        chooser.run.return_value = Gtk.ResponseType.ACCEPT
        chooser.get_filename.return_value = program
        found.browse.clicked()
        self.assertFalse(found.problem.get_visible())
        self.assertEqual(files_edit.editor_command(saved[-1], '/f'),
                         [program, '/f'])
        found.combo.set_active_id('')
        self.assertEqual(saved[0], 'desktop:a.desktop')
        self.assertEqual(saved[-1], '')


if __name__ == '__main__':
    unittest.main()
