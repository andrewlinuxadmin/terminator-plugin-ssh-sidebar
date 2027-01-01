"""The free text description of a session."""

import os
import unittest

import helpers
from helpers import GtkTestCase
from ssh_sidebar_lib import command, store, transfer
from ssh_sidebar_lib.ui import tree

if helpers.has_display():
    from ssh_sidebar_lib.ui import dialog

TEXT = 'Production database\n\tcall before restarting; $(reboot)'


class Data(helpers.TestCase):
    def test_lines_and_tabs_are_accepted_only_there(self):
        self.assertIsNone(store.validate(self.session(description=TEXT)))
        self.assertIsNotNone(store.validate(self.session(description='a\x1b')))
        self.assertIsNotNone(store.validate(self.session(host='a\nb')))

    def test_saved_exported_and_searched(self):
        session = self.session(description=TEXT)
        path = os.path.join(self.folder, 's.json')
        store.save(path, [session])
        self.assertEqual(store.load(path)[0]['description'], TEXT)
        item = transfer.build([session])[0]['sessions'][0]
        self.assertEqual(transfer.parse_item(item)[0]['description'], TEXT)
        self.assertTrue(tree.matches(session, ['database']))

    def test_it_never_reaches_the_shell(self):
        session = self.session(description=TEXT)
        for line in (command.preview(session),
                     command.shell_line(session, '/x')):
            self.assertNotIn('reboot', line)


@helpers.needs_display
class Widgets(GtkTestCase):
    def test_form_and_tooltip(self):
        form = dialog.SessionDialog(self.window(),
                                    self.session(description=TEXT))
        self.addCleanup(form.dialog.destroy)
        self.assertEqual(form.read()['description'], TEXT)
        form.widgets['description'].get_buffer().set_text('  new\nnotes \n')
        self.assertEqual(form.read()['description'], 'new\nnotes')
        row = tree.session_row(self.session(description=TEXT), False)
        self.assertIn(TEXT, row.get_tooltip_text())


if __name__ == '__main__':
    unittest.main()
