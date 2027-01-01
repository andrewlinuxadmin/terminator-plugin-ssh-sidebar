"""The -o options are checked before being saved."""

import shutil
import subprocess
import unittest
from unittest import mock

import helpers
from helpers import GtkTestCase
from ssh_sidebar_lib import command

if helpers.has_display():
    from gi.repository import Gtk

    from ssh_sidebar_lib.ui import dialog


class Format(helpers.TestCase):
    def check(self, *options):
        with mock.patch.object(command.subprocess, 'run') as run:
            run.return_value.returncode = 0
            return command.check_options(list(options))

    def test_accepted(self):
        self.assertIsNone(self.check(
            'StrictHostKeyChecking=no', 'SetEnv=A=b',
            'ProxyCommand=ncat --proxy 127.0.0.1:1080 %h %p'))

    def test_the_fix_is_suggested(self):
        for wrong in ('StrictHostKeyChecking no',
                      'StrictHostKeyChecking = no',
                      'StrictHostKeyChecking =no',
                      'StrictHostKeyChecking= no',
                      '-o StrictHostKeyChecking=no',
                      '-oStrictHostKeyChecking no'):
            with self.subTest(wrong):
                self.assertIn('Write it as StrictHostKeyChecking=no,',
                              self.check(wrong))

    def test_nothing_to_suggest(self):
        for wrong in ('StrictHostKeyChecking', 'Key=', '=no', '--x=1'):
            with self.subTest(wrong):
                self.assertIn('Invalid -o option', self.check(wrong))

    def test_without_ssh_only_the_format_is_checked(self):
        with mock.patch.object(command.subprocess, 'run',
                               side_effect=OSError):
            self.assertIsNone(command.check_options(['Anything=1']))


@unittest.skipUnless(shutil.which('ssh'), 'needs ssh')
class AskingSsh(helpers.TestCase):
    def test_unknown_option_or_value(self):
        for wrong in ('StrictHostKeyCheking=no',
                      'StrictHostKeyChecking=banana', 'Port=abc'):
            with self.subTest(wrong):
                self.assertIn('ssh does not accept',
                              command.check_options([wrong]))

    def test_nothing_is_executed(self):
        with mock.patch.object(command.subprocess, 'run',
                               wraps=subprocess.run) as run:
            self.assertIsNone(command.check_options(
                ['ProxyCommand=false', 'UserKnownHostsFile=/dev/null']))
        self.assertIn('-G', run.call_args[0][0])


@helpers.needs_display
class Form(GtkTestCase):
    def test_a_wrong_option_is_not_saved(self):
        errors = self.patch(dialog, 'show_error')
        form = dialog.SessionDialog(self.window(), self.session())
        form.widgets['options'].get_buffer().set_text(
            'StrictHostKeyChecking no')
        self.patch(form.dialog, 'run', side_effect=[
            Gtk.ResponseType.OK, Gtk.ResponseType.CANCEL])
        saved = []
        form.run(saved.append)
        self.assertEqual(saved, [])
        self.assertIn('StrictHostKeyChecking=no', errors.call_args[0][2])


if __name__ == '__main__':
    unittest.main()
