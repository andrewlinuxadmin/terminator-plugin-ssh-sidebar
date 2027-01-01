"""How a session looks: its color in the list and its Terminator profile."""

from gi.repository import GLib, Gtk, Pango

from terminatorlib.config import Config

from ssh_sidebar_lib.i18n import tr

# The marks a user can give to a session; data of theirs, not theme colors
COLORS = (('#e01b24', 'color_red'), ('#ff7800', 'color_orange'),
          ('#f6d32d', 'color_yellow'), ('#33d17a', 'color_green'),
          ('#3584e4', 'color_blue'), ('#9141ac', 'color_purple'))


def profile_combo(current):
    combo = Gtk.ComboBoxText(hexpand=True)
    combo.append('', tr('profile_default'))
    names = list(Config().list_profiles())
    if current and current not in names:
        names.append(current)
    for name in names:
        combo.append(name, name)
    combo.set_active_id(current)
    return combo


def sftp_combo(current):
    """The first entry says what inheriting gives; the caller may change it."""
    combo = Gtk.ComboBoxText(hexpand=True)
    for value, key in (('', 'sftp_inherit'), ('on', 'sftp_on'),
                       ('off', 'sftp_off')):
        combo.append(value, tr(key))
    combo.set_active_id(current)
    return combo


def color_name(value):
    """The name of a color of the list, else the value itself."""
    return next((tr(key) for color, key in COLORS if color == value), value)


def dot(color):
    """The mark of a color, as markup; '' without one that can be drawn."""
    if not color or not Pango.Color().parse(color):
        return ''
    return '<span foreground="%s">●</span> ' % GLib.markup_escape_text(color)


def color_combo(current):
    combo = Gtk.ComboBoxText(hexpand=True)
    combo.append('', tr('color_none'))
    for value, key in COLORS:
        combo.append(value, tr(key))
    if not combo.set_active_id(current) and current:
        combo.append(current, current)
        combo.set_active_id(current)
    return combo
