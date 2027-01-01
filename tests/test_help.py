"""Every field of the session form has a tooltip."""

import json
import os
import unittest

import helpers
from helpers import GtkTestCase, walk
from ssh_sidebar_lib import i18n

if helpers.has_display():
    from gi.repository import Gtk

    from ssh_sidebar_lib.ui import dialog


@helpers.needs_display
class FieldHelp(GtkTestCase):
    def form(self):
        form = dialog.SessionDialog(self.window(), self.session(
            has_password=True, has_passphrase=True))
        self.addCleanup(form.dialog.destroy)
        return form

    def test_every_field_and_label_in_every_language(self):
        for code in i18n.available():
            with self.subTest(code):
                i18n.use(code)
                with open(os.path.join(i18n.FOLDER, code + '.json'),
                          encoding='utf-8') as handle:
                    texts = json.load(handle)
                form = self.form()
                self.assertEqual(len(form.widgets), 29)
                for key, widget in form.widgets.items():
                    name = 'forget' if key.startswith('forget_') else key
                    self.assertEqual(widget.get_tooltip_text(),
                                     texts['help_' + name], key)
                for label in form.labels.values():
                    self.assertTrue(label.get_tooltip_text(),
                                    label.get_text())
                self.assertTrue(form.preview.get_tooltip_text())

    def test_the_browse_button_too(self):
        buttons = [w for w in walk(self.form().dialog)
                   if type(w) is Gtk.Button and w.get_label() == 'Browse…']
        self.assertTrue(buttons[0].get_tooltip_text())


if __name__ == '__main__':
    unittest.main()
