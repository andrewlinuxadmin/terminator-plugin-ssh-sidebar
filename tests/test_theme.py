"""The sidebar takes its colors from the system theme."""

import glob
import os
import re
import unittest
from unittest import mock

import helpers
from helpers import GtkTestCase, pump

LIB = os.path.join(helpers.PLUGINS, 'ssh_sidebar_lib')

if helpers.has_display():
    from gi.repository import Gtk

    from ssh_sidebar_lib import store
    from ssh_sidebar_lib.ui import panel, sidebar


class Code(unittest.TestCase):
    def test_no_fixed_colors(self):
        fixed = re.compile(
            r'#[0-9a-fA-F]{3,8}\b|rgba?\(|override_(color|background)|'
            r'modify_(fg|bg)|gtk-theme-name|prefer-dark|foreground=')
        for path in glob.glob(os.path.join(LIB, '**', '*.py'),
                              recursive=True):
            if os.path.basename(path) in ('appearance.py', 'tree.py'):
                continue  # they show the marks a user chooses
            with open(path) as handle:
                self.assertIsNone(fixed.search(handle.read()), path)


@helpers.needs_display
class Rendering(GtkTestCase):
    def setUp(self):
        super().setUp()
        data = os.path.join(self.folder, 's.json')
        store.save(data, [self.session()])
        self.patch(panel, 'data_file', return_value=data)
        settings = Gtk.Settings.get_default()
        for name in ('gtk-theme-name', 'gtk-application-prefer-dark-theme'):
            self.addCleanup(settings.set_property, name,
                            settings.get_property(name))
        settings.set_property('gtk-theme-name', 'Adwaita')
        self.settings = settings
        self.win = Gtk.OffscreenWindow()
        self.addCleanup(self.win.destroy)
        self.patch(sidebar, '_css', new=None)
        sidebar._load_css(self.win)
        self.addCleanup(Gtk.StyleContext.remove_provider_for_screen,
                        self.win.get_screen(), sidebar._css)
        self.box = sidebar._build_sidebar(self.win)
        self.box.set_size_request(220, 300)
        self.win.add(self.box)
        self.win.show()

    def brightness(self, dark):
        """(sidebar background, brightest and darkest pixel of an icon)."""
        self.settings.set_property('gtk-application-prefer-dark-theme', dark)
        pump(400)
        pixbuf = self.win.get_pixbuf()
        data, stride = pixbuf.get_pixels(), pixbuf.get_rowstride()
        channels = pixbuf.get_n_channels()

        def value(x, y):
            start = y * stride + x * channels
            return sum(data[start:start + 3]) / 3

        button = self.win._ssh_panel.connect_button
        icon = button.get_children()[0]
        x, y = icon.translate_coordinates(self.win, 0, 0)
        size = icon.get_allocation()
        pixels = [value(i, j) for i in range(x, x + size.width)
                  for j in range(y, y + size.height)]
        return value(2, 2), max(pixels), min(pixels)

    def test_follows_light_and_dark_while_open(self):
        for dark in (False, True, False):
            with self.subTest(dark=dark):
                background, brightest, darkest = self.brightness(dark)
                if dark:
                    self.assertLess(background, 90)
                    self.assertGreater(brightest, 120)  # light icon
                else:
                    self.assertGreater(background, 180)
                    self.assertLess(darkest, 190)  # dark (disabled) icon


if __name__ == '__main__':
    unittest.main()
