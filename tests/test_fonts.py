"""Font size of the sidebar."""

import time
import unittest

import helpers
from helpers import GtkTestCase, pump, walk
from ssh_sidebar_lib import settings

if helpers.has_display():
    from gi.repository import Gdk, Gtk

    from ssh_sidebar_lib.ui import fonts, prefs_page


class Setting(helpers.TestCase):
    def test_saved_and_limited(self):
        self.assertEqual(settings.load(self.folder)['font_size'], 0)
        for saved, loaded in ((14, 14), (6, 6), (32, 32), (5, 0), (33, 0),
                              (-1, 0), ('12', 0)):
            settings.save(self.folder, font_size=saved)
            self.assertEqual(settings.load(self.folder)['font_size'], loaded)


@helpers.needs_display
class Applied(GtkTestCase):
    def heights(self, size, settled=None):
        """Heights after applying a size. Gtk restyles when the window draws
        its next frame, which a busy machine delays: wait for "settled"."""
        fonts.apply(self.screen, size)
        end = time.monotonic() + 10
        while True:
            pump(20)
            found = [w.get_preferred_height()[1] for w in self.sized]
            if not settled or settled(found) or time.monotonic() > end:
                return found

    def test_texts_grow_and_return_to_the_system_size(self):
        window = self.window()
        self.screen = window.get_screen()
        self.addCleanup(fonts.apply, self.screen, 0)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        box.get_style_context().add_class('ssh-sidebar')
        small = Gtk.Label()
        small.set_markup('<small>host</small>')
        self.sized = [Gtk.Label(label='name'), small, Gtk.Entry()]
        outside = Gtk.Label(label='terminal')
        for widget in self.sized:
            box.pack_start(widget, False, False, 0)
        both = Gtk.Box()
        both.add(box)
        both.add(outside)
        window.add(both)
        window.show_all()
        pump(200)
        normal = self.heights(0)
        other = outside.get_preferred_height()[1]
        large = self.heights(28, lambda found: all(
            b > a for a, b in zip(normal, found)))
        self.assertTrue(all(b > a for a, b in zip(normal, large)))
        self.assertLess(large[1], large[0])  # <small> stays smaller
        self.assertEqual(outside.get_preferred_height()[1], other)
        self.assertEqual(self.heights(0, normal.__eq__), normal)

    def test_the_provider_is_reused(self):
        screen = Gdk.Screen.get_default()
        fonts.apply(screen, 10)
        first = screen._ssh_font
        fonts.apply(screen, 0)
        self.assertIs(screen._ssh_font, first)

    def test_preferences_skip_unreadable_sizes(self):
        chosen = []
        page = prefs_page.build(
            settings.load(self.folder),
            lambda key, value: chosen.append((key, value)))
        self.addCleanup(page.destroy)
        page.font_size.set_value(1)    # up from the system default
        page.font_size.set_value(14)
        page.font_size.set_value(6)
        page.font_size.set_value(5)    # down below the smallest
        self.assertEqual(chosen, [('font_size', v) for v in (6, 14, 6, 0)])


if __name__ == '__main__':
    unittest.main()
