"""Session form, preferences hooks and the askpass terminal prompts."""

import io
import os
import unittest
from unittest import mock

import helpers
from helpers import GtkTestCase
from ssh_sidebar_lib import askpass

if helpers.has_display():
    from gi.repository import Gtk

    from ssh_sidebar_lib import vault
    from ssh_sidebar_lib.ui import dialog, prefs_page


class FakeTty(io.BytesIO):
    def __init__(self, typed=''):
        super().__init__()
        self.typed = typed.encode()
        self.written = b''

    def write(self, data):
        self.written += data
        return len(data)

    def readline(self):
        return self.typed


class TerminalPromptTest(helpers.TestCase):
    def ask(self, prompt, typed='', mode=''):
        self.tty = FakeTty(typed)
        with mock.patch.dict(os.environ, {'SSH_ASKPASS_PROMPT': mode}), \
                mock.patch('builtins.open', return_value=self.tty), \
                mock.patch.object(askpass.getpass, 'getpass',
                                  return_value='hidden') as hidden:
            answer = askpass.ask_on_terminal(prompt)
        self.hidden = hidden.called
        return answer

    def test_passwords_are_not_echoed(self):
        self.assertEqual(self.ask("u@h's password: "), 'hidden')
        self.assertTrue(self.hidden)

    def test_host_key_question_is_echoed(self):
        self.assertEqual(self.ask('Continue (yes/no)? ', 'yes\n'), 'yes')
        self.assertFalse(self.hidden)
        self.assertIn(b'yes/no', self.tty.written)

    def test_notice_needs_no_answer(self):
        self.assertEqual(self.ask('Touch your key', mode='none'), '')
        self.assertIn(b'Touch your key', self.tty.written)

    def test_confirmation(self):
        self.assertEqual(self.ask('Allow?', 'y\n', 'confirm'), 'yes')
        with self.assertRaises(SystemExit):
            self.ask('Allow?', 'no\n', 'confirm')


class AttemptTest(helpers.TestCase):
    def test_once_per_process_and_kind(self):
        with mock.patch.dict(os.environ, {'XDG_RUNTIME_DIR': self.folder}):
            self.assertTrue(askpass.first_attempt('password'))
            self.assertFalse(askpass.first_attempt('password'))
            self.assertTrue(askpass.first_attempt('passphrase'))

    def test_targets_with_the_real_ssh(self):
        session = self.session(host='Example.invalid', user='Me',
                               extra_args='-F /dev/null')
        self.assertEqual(askpass.targets(session),
                         {'me@example.invalid'})


@helpers.needs_display
class FormTest(GtkTestCase):
    def setUp(self):
        super().setUp()
        self.errors = self.patch(dialog, 'show_error')
        self.store = self.patch(vault, 'store')
        self.clear = self.patch(vault, 'clear')
        self.saved = []

    def open(self, **values):
        form = dialog.SessionDialog(self.window(), self.session(**values))
        self.addCleanup(form.dialog.destroy)
        return form

    def submit(self, form, save=None):
        """Press Save once and then, if the form stays open, Cancel."""
        self.patch(form.dialog, 'run', side_effect=[
            Gtk.ResponseType.OK, Gtk.ResponseType.CANCEL])
        form.run(save or self.saved.append)

    def test_preview_follows_the_fields(self):
        form = self.open()
        form.widgets['port'].set_text('2222')
        form.widgets['agent'].set_active(True)
        form.widgets['x11'].set_active_id('Y')
        self.assertEqual(form.preview.get_text(),
                         'ssh -p 2222 -Y -A -- example.com')
        form.widgets['extra_args'].set_text('"')
        self.assertEqual(form.preview.get_text(), '(incomplete arguments)')

    def test_preview_never_shows_the_password(self):
        form = self.open()
        form.widgets['password'].set_text('s3cret')
        self.assertNotIn('s3cret', form.preview.get_text())
        self.assertFalse(form.widgets['password'].get_visibility())

    def test_options_are_one_per_line(self):
        form = self.open()
        form.widgets['options'].get_buffer().set_text(' A=b \n\nC=d\n')
        self.assertEqual(form.read()['options'], ['A=b', 'C=d'])

    def test_invalid_data_is_not_saved(self):
        for key, value in (('host', ''), ('port', 'x'), ('extra_args', '"')):
            with self.subTest(key):
                self.errors.reset_mock()
                form = self.open()
                form.widgets[key].set_text(value)
                self.submit(form)
                self.errors.assert_called_once()
        self.assertEqual(self.saved, [])

    def test_cancel_saves_nothing(self):
        form = self.open()
        self.patch(form.dialog, 'run', return_value=Gtk.ResponseType.CANCEL)
        form.run(self.saved.append)
        self.assertEqual(self.saved, [])

    def test_forgetting_clears_the_keyring(self):
        form = self.open(has_password=True, has_passphrase=True)
        form.widgets['forget_passphrase'].set_active(True)
        self.submit(form)
        self.clear.assert_called_once_with(form.session['id'], 'passphrase')
        self.assertEqual((self.saved[0]['has_password'],
                          self.saved[0]['has_passphrase']), (True, False))

    def test_keyring_error_keeps_the_form_open(self):
        self.store.side_effect = RuntimeError('locked')
        form = self.open()
        form.widgets['password'].set_text('p')
        self.submit(form)
        self.assertEqual(self.saved, [])
        self.assertIn('locked', self.errors.call_args[0][2])

    def test_write_error_keeps_the_form_open(self):
        self.submit(self.open(), mock.Mock(side_effect=OSError('full')))
        self.assertEqual(self.errors.call_args[0][2], 'full')

    def test_browse_fills_the_key_file(self):
        form = self.open()
        entry = form.widgets['identity']
        with mock.patch.object(Gtk, 'FileChooserNative') as chooser:
            chooser.return_value.run.return_value = Gtk.ResponseType.ACCEPT
            chooser.return_value.get_filename.return_value = '/k'
            form._choose_file(None, entry)
        self.assertEqual(entry.get_text(), '/k')


@helpers.needs_display
class ErrorWindowTest(GtkTestCase):
    def test_shows_and_closes(self):
        with mock.patch.object(Gtk.MessageDialog, 'run') as run, \
                mock.patch.object(Gtk.MessageDialog, 'destroy') as destroy:
            dialog.show_error(None, 'title', 'detail')
        run.assert_called_once_with()
        destroy.assert_called_once_with()


@helpers.needs_display
class PreferencesHookTest(GtkTestCase):
    """The methods put in place of Terminator's, on a stand-in editor class."""

    def setUp(self):
        super().setUp()
        calls = self.calls = []

        class Editor:
            def set_plugin(self, name):
                calls.append(('set', name))

            def on_plugin_toggled(self, cell, path):
                calls.append(('toggle', path))

        self.editor_class = self.patch(prefs_page, 'PrefsEditor', new=Editor)
        self.patch(prefs_page, '_originals', new={})
        self.show = self.patch(prefs_page, 'show')
        prefs_page.install(lambda: True, lambda *a: None, dict)
        self.editor = prefs_page.PrefsEditor()

    def test_original_runs_first_then_our_page(self):
        self.editor.set_plugin('SSHSidebar')
        self.assertEqual(self.calls, [('set', 'SSHSidebar')])
        self.show.assert_called_once()

    def test_a_failing_page_does_not_break_the_preferences(self):
        self.show.side_effect = RuntimeError
        with mock.patch.object(prefs_page, 'err') as logged:
            self.editor.set_plugin('SSHSidebar')
        logged.assert_called_once()

    def test_toggling_redraws_only_our_plugin(self):
        self.editor.previous_plugin_selection = 'Logger'
        self.editor.on_plugin_toggled(None, '1')
        self.show.assert_not_called()
        self.editor.previous_plugin_selection = 'SSHSidebar'
        self.editor.on_plugin_toggled(None, '2')
        self.show.assert_called_once()


if __name__ == '__main__':
    unittest.main()
