"""Groups and sizes of the list of sessions."""

import time
import unittest

import helpers
from helpers import GtkTestCase, pump, walk

if helpers.has_display():
    from gi.repository import Gtk

    from ssh_sidebar_lib.ui import fonts, sidebar, tree


def listed(sessions, folders, search='', recent=()):
    """The list box built as the panel does."""
    box = Gtk.ListBox()
    tree.separate_groups(box)
    group = None
    for kind, item, flag in tree.rows(sessions, folders, search, recent):
        row = (tree.folder_row(item, flag, None) if kind == 'folder'
               else tree.section_row(item) if kind == 'section'
               else tree.shortcut_row(item) if kind == 'shortcut'
               else tree.session_row(item, flag))
        group = row.group = tree.group_of(kind, item, group)
        box.add(row)
    return box


@helpers.needs_display
class Look(GtkTestCase):
    FOLDERS = [{'name': 'F', 'collapsed': False, 'defaults': {}}]

    def sessions(self):
        return [self.session(id='1', name='fav', favorite=True),
                self.session(id='2', name='inside', folder='F'),
                self.session(id='3', name='loose')]

    def show(self, box):
        window = self.window()
        window.add(box)
        window.show_all()
        pump(50)
        return window

    def lines(self, box):
        """The groups that have a line above them."""
        return [row.group for row in box.get_children()
                if isinstance(row.get_header(), Gtk.Separator)]

    def test_a_line_between_groups_and_none_before_the_first(self):
        box = listed(self.sessions(), self.FOLDERS, recent=['3'])
        self.show(box)
        self.assertEqual(self.lines(box), ['recent', 'folders', 'loose'])

    def test_empty_groups_have_no_line(self):
        box = listed(self.sessions()[1:], self.FOLDERS)
        self.show(box)
        self.assertEqual(self.lines(box), ['loose'])

    def test_a_search_separates_only_what_it_lists(self):
        for search, expected in (('inside', []), ('o', ['loose']), ('', [
                'folders', 'loose'])):
            box = listed(self.sessions(), self.FOLDERS, search)
            self.show(box)
            if not search:  # Favorites comes first, so it has no line
                self.assertEqual(box.get_children()[0].group, 'favorites')
            self.assertEqual(self.lines(box), expected, search)

    def test_names_are_smaller_and_still_follow_the_preference(self):
        provider = Gtk.CssProvider()
        provider.load_from_data(sidebar.CSS)
        box = listed(self.sessions(), self.FOLDERS)
        box.get_style_context().add_class('ssh-sidebar')
        window = self.window()
        screen = window.get_screen()
        Gtk.StyleContext.add_provider_for_screen(
            screen, provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
        self.addCleanup(Gtk.StyleContext.remove_provider_for_screen, screen,
                        provider)
        self.addCleanup(fonts.apply, screen, 0)
        window.add(box)
        window.show_all()

        def sizes():
            found = {}
            for label in walk(box):
                if isinstance(label, Gtk.Label):
                    for name in ('ssh-name', 'ssh-title'):
                        if label.get_style_context().has_class(name):
                            found[name] = label.get_style_context() \
                                .get_property('font', Gtk.StateFlags.NORMAL) \
                                .get_size()
            return found

        def wait(done):
            end = time.monotonic() + 10
            while not done(sizes()) and time.monotonic() < end:
                pump(20)
            return sizes()

        normal = wait(lambda s: s['ssh-name'] < s['ssh-title'])
        self.assertLess(normal['ssh-name'], normal['ssh-title'])
        fonts.apply(screen, 28)
        large = wait(lambda s: s['ssh-name'] > normal['ssh-title'])
        self.assertGreater(large['ssh-name'], normal['ssh-title'])
        self.assertLess(large['ssh-name'], large['ssh-title'])


if __name__ == '__main__':
    unittest.main()
