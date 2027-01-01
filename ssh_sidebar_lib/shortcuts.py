"""The sidebar's keyboard shortcuts, written as Gtk accelerators."""

from gi.repository import Gdk, Gtk

from terminatorlib.config import Config

from ssh_sidebar_lib.i18n import tr


def parse(text):
    """(keyval, modifiers), or None if empty or wrong."""
    key, mods = Gtk.accelerator_parse(text) if text else (0, 0)
    return (Gdk.keyval_to_lower(key), mods) if key else None


def label(text):
    """The keys as people read them; '' if there are none."""
    parsed = parse(text)
    return Gtk.accelerator_get_label(*parsed) if parsed else ''


def pressed(event):
    return (Gdk.keyval_to_lower(event.keyval),
            event.state & Gtk.accelerator_get_default_mod_mask())


def matches(event, text):
    parsed = parse(text)  # the file may have been written by hand
    return bool(parsed) and usable(*parsed) and parsed == pressed(event)


def usable(key, mods):
    """A shortcut must not take away keys that are typed in a terminal.

    Ctrl+C, Alt+B and the like are the shell's: a function key, or Ctrl
    together with Shift or Alt, is needed. A function key needs Ctrl: htop and
    mc use them alone, with Shift and with Alt.
    """
    if Gdk.KEY_F1 <= key <= Gdk.KEY_F12:
        return bool(mods & Gdk.ModifierType.CONTROL_MASK)
    control = mods & Gdk.ModifierType.CONTROL_MASK
    other = mods & (Gdk.ModifierType.SHIFT_MASK
                    | Gdk.ModifierType.MOD1_MASK)
    return bool(control and other)


def taken_by_terminator(key, mods):
    """The name of Terminator's action on these keys, or None."""
    wanted = key, mods
    for action, text in Config()['keybindings'].items():
        if text and parse(text) == wanted:
            return action
    return None


def field(current, on_change, others=()):
    """others: functions returning the shortcuts this one must differ from."""
    """An entry that takes the keys pressed in it; Backspace clears it."""
    entry = Gtk.Entry(editable=False, width_chars=18,
                      placeholder_text=tr('shortcut_none'))

    def show(text):
        parsed = Gtk.accelerator_parse(text) if text else None
        entry.set_text(Gtk.accelerator_get_label(*parsed) if parsed else '')

    def key_pressed(_entry, event):
        key, mods = pressed(event)
        if key in (Gdk.KEY_Tab, Gdk.KEY_ISO_Left_Tab, Gdk.KEY_Escape):
            return False  # moving around the window
        if key in (Gdk.KEY_BackSpace, Gdk.KEY_Delete) and not mods:
            text = ''
        elif usable(key, mods):
            used = taken_by_terminator(key, mods)
            if used:
                used = used.replace('_', ' ')
            elif any(parse(other()) == (key, mods) for other in others):
                used = tr('shortcut_other')
            if used:
                entry.set_text(tr('shortcut_taken', action=used))
                return True
            text = Gtk.accelerator_name(key, mods)
        else:
            if not Gdk.keyval_name(key).startswith(
                    ('Control', 'Shift', 'Alt', 'Super', 'Meta', 'ISO')):
                entry.set_text(tr('shortcut_invalid'))
            return True
        show(text)
        on_change(text)
        return True

    entry.connect('key-press-event', key_pressed)
    entry.set_tooltip_text(tr('shortcut_help'))
    show(current)
    return entry
