"""Press every button and menu entry of the sidebar, answering every window.

It does not check what each one does (the other tests do): it fails on any
error, so that no control is left without ever being run.
"""

import os
import unittest
from unittest import mock

import helpers
from helpers import GtkTestCase, pump, walk
from ssh_sidebar_lib import folders, store

if helpers.has_display():
    from gi.repository import Gtk

    from ssh_sidebar_lib import vault
    from ssh_sidebar_lib.ui import (
        dialog, panel, sshconfig_ui, transfer_ui, update_ui)


@helpers.needs_display
class EveryControl(GtkTestCase):
    def setUp(self):
        super().setUp()
        self.data = os.path.join(self.folder, 'ssh_servers.json')
        self.restore()
        for module in (panel, transfer_ui, sshconfig_ui):
            self.patch(module, 'data_file', return_value=self.data)
        self.patch(panel, 'refresh_all', lambda: self.panel.refresh())
        # Nothing outside: no terminals, keyring, network or real ssh config
        self.patch(panel, 'connect')
        self.patch(panel, 'connect_group')
        self.patch(panel, 'groups', return_value={'g': [mock.Mock()]})
        for name in ('store', 'clear'):
            self.patch(vault, name)
        self.patch(vault, 'lookup', return_value='secret')
        self.patch(update_ui, 'check')
        self.patch(sshconfig_ui.sshconfig, 'scan', return_value=(
            [('h', 'u@h')], [('*', 'pattern')]))
        self.win = self.window()
        self.panel = panel.SessionPanel(self.win)
        self.win.add(self.panel)
        self.win.show_all()

    def restore(self):
        """The same sessions and folders before every action."""
        store.write(self.data, [
            self.session(id='1', name='a'),
            self.session(id='2', name='b', folder='Web', has_password=True)])
        store.write(folders.path_for(self.data),
                    [{'name': 'Web'}, {'name': 'Other'}])
        if hasattr(self, 'panel'):
            self.panel.search.set_text('')
            self.panel.refresh()

    def answering(self, response):
        """Every window the user would see answers with response."""
        chosen = os.path.join(self.folder, 'export.json')

        def run(window):
            for widget in walk(window):
                if type(widget) is Gtk.Entry and not widget.get_text():
                    widget.set_text('typed %s' % response)
            # A form that rejects the input would ask again for ever
            self.runs += 1
            return response if self.runs < 8 else Gtk.ResponseType.CANCEL

        self.runs = 0
        return mock.patch.multiple(Gtk.Dialog, run=run), mock.patch.multiple(
            Gtk.FileChooserNative,
            run=lambda _chooser: Gtk.ResponseType.ACCEPT
            if response == Gtk.ResponseType.OK else Gtk.ResponseType.CANCEL,
            get_filename=lambda _chooser: chosen)

    def press(self, action):
        for response in (Gtk.ResponseType.CANCEL, Gtk.ResponseType.OK):
            self.restore()
            dialogs, choosers = self.answering(response)
            with dialogs, choosers:
                action()
                pump()
            self._no_callback_errors()

    def entries(self, menu, path=()):
        """The position of every entry, submenus included."""
        for index, item in enumerate(menu.get_children()):
            if isinstance(item, Gtk.SeparatorMenuItem):
                continue
            if item.get_submenu():
                yield from self.entries(item.get_submenu(), path + (index,))
            elif item.get_sensitive():
                yield path + (index,)

    def press_menu(self, build):
        """build() makes the menu again: an entry can change the list."""
        menu = build()
        paths = list(self.entries(menu))
        self.assertTrue(paths)
        for path in paths:
            with self.subTest(path=path):
                def activate():
                    item = build()
                    for index in path:
                        item = getattr(item, 'get_submenu', lambda: None)() \
                            or item
                        item = item.get_children()[index]
                    item.activate()
                self.press(activate)

    def row(self, key):
        for row in self.panel.list.get_children():
            if (row.session_id or row.folder) == key:
                self.panel.list.select_row(row)
                return row
        self.fail('no row ' + key)

    def test_every_button(self):
        for key in ('1', 'Web'):
            count = len([w for w in walk(self.panel)
                         if isinstance(w, Gtk.Button)])
            for index in range(count):
                with self.subTest(selected=key, button=index):
                    def click():
                        self.row(key)
                        buttons = [w for w in walk(self.panel)
                                   if isinstance(w, Gtk.Button)]
                        buttons[index % len(buttons)].clicked()
                    self.press(click)

    def test_every_session_menu_entry(self):
        for key in ('1', '2'):
            self.press_menu(lambda: self.panel._menu(self.row(key)))

    def test_every_folder_menu_entry(self):
        self.press_menu(lambda: self.panel._menu(self.row('Web')))

    def test_every_options_menu_entry(self):
        self.press_menu(lambda: transfer_ui.build_menu(
            self.win, lambda: None, lambda: None))

    def test_every_form_button(self):
        session = self.session(has_password=True, has_passphrase=True)
        form = dialog.SessionDialog(self.win, session, ['Web'])
        self.addCleanup(form.dialog.destroy)
        buttons = [w for w in walk(form.dialog)
                   if type(w) is Gtk.CheckButton]
        for button in buttons:
            button.clicked()
            button.clicked()
        form.read()
        self._no_callback_errors()


if __name__ == '__main__':
    unittest.main()
