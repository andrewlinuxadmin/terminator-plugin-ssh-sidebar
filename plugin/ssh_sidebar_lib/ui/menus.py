"""Popup menus whose entries have an icon."""

from gi.repository import Gtk

from ssh_sidebar_lib.ui import icons


def item(label, icon, action):
    """An entry with one of the plugin's icons."""
    box = Gtk.Box(spacing=8)
    box.pack_start(icons.image(icon), False, False, 0)
    box.pack_start(Gtk.Label(label=label, xalign=0), True, True, 0)
    entry = Gtk.MenuItem()
    entry.add(box)
    if isinstance(action, Gtk.Menu):
        entry.set_submenu(action)
    else:
        entry.connect('activate', lambda _item: action())
    return entry


def build(entries):
    """A menu from (label, icon, action) entries; None is a separator.

    The action is a function, or a Gtk.Menu to be shown as a submenu.
    """
    menu = Gtk.Menu()
    for entry in entries:
        menu.append(Gtk.SeparatorMenuItem() if entry is None
                    else item(*entry))
    menu.show_all()
    return menu
