"""The plugin's own icons (icons/), so they look the same on every system.

The *-symbolic.svg ones are recolored by Gtk to match the theme's text color.
"""

import os

from gi.repository import GdkPixbuf, Gio, Gtk

FOLDER = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'icons')


def path(name):
    return os.path.join(FOLDER, name + '-symbolic.svg')


def gicon(name):
    return Gio.FileIcon.new(Gio.File.new_for_path(path(name)))


def image(name, size=Gtk.IconSize.MENU):
    return Gtk.Image.new_from_gicon(gicon(name), size)


def button(name, size=Gtk.IconSize.BUTTON, label=None):
    """label: what a screen reader says for a button that has only an icon."""
    widget = Gtk.Button()
    widget.add(image(name, size))
    if label:
        widget.get_accessible().set_name(label)
    return widget


def logo(size=64):
    return GdkPixbuf.Pixbuf.new_from_file_at_size(
        os.path.join(FOLDER, 'logo.svg'), size, size)
