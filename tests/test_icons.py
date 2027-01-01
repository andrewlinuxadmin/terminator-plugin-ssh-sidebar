"""Every icon comes with the plugin, whatever the system's theme has."""

import glob
import os
import re
import unittest
import xml.etree.ElementTree as ElementTree

import helpers

LIB = os.path.join(helpers.PLUGINS, 'ssh_sidebar_lib')

if helpers.has_display():
    from gi.repository import Gdk, Gtk

    from ssh_sidebar_lib.ui import icons


def sources():
    for path in glob.glob(os.path.join(LIB, '**', '*.py'), recursive=True):
        with open(path) as handle:
            yield os.path.basename(path), handle.read()


class Files(unittest.TestCase):
    def test_every_icon_used_exists(self):
        used = set()
        for _name, code in sources():
            used.update(re.findall(
                r"(?:tr\('menu_\w+'\),\s+|icons\.button\(|"
                r"\bbar, )'([a-z-]+)'", code))
        self.assertGreaterEqual(len(used), 15)
        for name in used:
            self.assertTrue(os.path.isfile(os.path.join(
                LIB, 'ui', 'icons', name + '-symbolic.svg')), name)

    def test_the_system_theme_is_not_used(self):
        for name, code in sources():
            self.assertNotRegex(code, r'from_icon_name|icon_name=|ThemedIcon',
                                name)

    def test_symbolic_icons_use_only_fills(self):
        """Gtk recolors the fill; strokes would keep their color."""
        for path in glob.glob(os.path.join(LIB, 'ui', 'icons', '*.svg')):
            for element in ElementTree.parse(path).iter():
                self.assertNotIn('stroke', element.attrib, path)


@helpers.needs_display
class Rendering(unittest.TestCase):
    def test_icons_take_the_text_color(self):
        red = Gdk.RGBA(1, 0, 0, 1)
        for path in glob.glob(os.path.join(LIB, 'ui', 'icons', '*-symbolic.svg')):
            with self.subTest(os.path.basename(path)):
                info = Gtk.IconTheme.get_default().lookup_by_gicon(
                    icons.Gio.FileIcon.new(
                        icons.Gio.File.new_for_path(path)), 16, 0)
                pixbuf, recolored = info.load_symbolic(red, None, None, None)
                self.assertTrue(recolored)
                data = pixbuf.get_pixels()
                solid = [data[i:i + 3] for i in range(0, len(data) - 3, 4)
                         if data[i + 3] == 255]
                self.assertTrue(solid)
                self.assertTrue(all(p[0] > 200 and p[1] < 60 for p in solid))

    def test_logo_loads(self):
        self.assertEqual(icons.logo().get_width(), 64)


if __name__ == '__main__':
    unittest.main()
