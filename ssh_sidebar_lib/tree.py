"""The list of the sidebar: folders, sessions, search and drag and drop."""

from gi.repository import Gdk, GLib, Gtk, Pango

from ssh_sidebar_lib import icons, store
from ssh_sidebar_lib.i18n import tr

DRAG = 'ssh-sidebar-session'
INDENT = 16
address, matches = store.address, store.matches


def _targets():
    return [Gtk.TargetEntry.new(DRAG, Gtk.TargetFlags.SAME_APP, 0)]


def rows(sessions, folders, search):
    """What to list: ('folder', folder or None, open) and ('session', s, inside).

    None is the heading of the sessions without a folder, shown only when there
    are folders. A search hides what does not match and opens the folders.
    """
    words = search.casefold().split()
    by_folder = {}
    for session in sorted(sessions, key=lambda s: s['name'].lower()):
        if matches(session, words):
            key = store.name_key(session['folder'])
            by_folder.setdefault(key, []).append(session)
    listed = []
    for folder in folders:
        inside = by_folder.get(store.name_key(folder['name']), [])
        if words and not inside:
            continue
        opened = bool(words) or not folder['collapsed']
        listed.append(('folder', folder['name'], opened))
        if opened:
            listed += [('session', session, True) for session in inside]
    loose = by_folder.get('', [])
    if folders and (loose or not words):
        listed.append(('folder', None, True))
    listed += [('session', session, False) for session in loose]
    return listed


def _label(markup):
    label = Gtk.Label(xalign=0)
    label.set_markup(markup)
    label.set_ellipsize(Pango.EllipsizeMode.END)
    return label


def session_row(session, inside):
    row = Gtk.ListBoxRow()
    row.session_id = session['id']
    row.folder = session['folder']
    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
    box.set_border_width(4)
    if inside:
        box.set_margin_start(INDENT)
    box.pack_start(_label('<b>%s</b>'
                          % GLib.markup_escape_text(session['name'])),
                   False, False, 0)
    box.pack_start(_label('<small>%s</small>'
                          % GLib.markup_escape_text(address(session))),
                   False, False, 0)
    handle = Gtk.EventBox(visible_window=False)
    handle.add(box)
    handle.drag_source_set(Gdk.ModifierType.BUTTON1_MASK, _targets(),
                           Gdk.DragAction.MOVE)
    handle.connect('drag-data-get', _drag_data_get, row)
    handle.connect('drag-begin', _drag_begin, session['name'])
    row.add(handle)
    row.set_tooltip_text('\n\n'.join(filter(None, (address(session),
                                                   session['description']))))
    return row


def folder_row(name, opened, toggle):
    """A heading; name None is the one of the sessions without folder."""
    row = Gtk.ListBoxRow()
    row.session_id = None
    row.folder = name or ''
    row.heading = True
    box = Gtk.Box(spacing=4)
    box.set_border_width(4)
    if name is None:
        row.set_selectable(False)
        row.set_activatable(False)
        box.pack_start(_label('<small>%s</small>'
                              % GLib.markup_escape_text(tr('no_folder'))),
                       True, True, 0)
    else:
        button = icons.button('folder-open' if opened else 'folder',
                              Gtk.IconSize.MENU)
        button.set_relief(Gtk.ReliefStyle.NONE)
        button.set_focus_on_click(False)
        button.connect('clicked', lambda _button: toggle(name))
        box.pack_start(button, False, False, 0)
        box.pack_start(_label('<b>%s</b>' % GLib.markup_escape_text(name)),
                       True, True, 0)
    row.add(box)
    return row


def _drag_data_get(_widget, _context, selection, _info, _time, row):
    selection.set(selection.get_target(), 8, row.session_id.encode())


def _drag_begin(widget, context, name):
    label = Gtk.Label(label=name)
    label.set_padding(8, 4)
    window = Gtk.Window(type=Gtk.WindowType.POPUP)
    window.add(label)
    window.show_all()
    Gtk.drag_set_icon_widget(context, window, 0, 0)
    widget.drag_icon = window  # keep it while dragging


EDGE = 32  # pixels from the top or bottom that scroll while dragging
STEP = 12


class _AutoScroll:
    """Scroll the list while something is dragged near its top or bottom."""

    def __init__(self, listbox):
        self.listbox = listbox
        self.direction = 0
        self.timer = None

    def _adjustment(self):
        scroll = self.listbox.get_ancestor(Gtk.ScrolledWindow)
        return scroll.get_vadjustment() if scroll else None

    def pointer(self, y):
        """y is in the list's own coordinates."""
        adjustment = self._adjustment()
        if not adjustment:
            return
        seen = y - adjustment.get_value()
        if seen < EDGE:
            self.direction = -1
        elif seen > adjustment.get_page_size() - EDGE:
            self.direction = 1
        else:
            self.stop()
            return
        if not self.timer:
            self.timer = GLib.timeout_add(30, self._tick)

    def _tick(self):
        adjustment = self._adjustment()
        if not adjustment:
            self.timer = None
            return False
        adjustment.set_value(adjustment.get_value() + self.direction * STEP)
        return True

    def stop(self):
        if self.timer:
            GLib.source_remove(self.timer)
            self.timer = None


def accept_drops(listbox, move):
    """Call move(session_id, folder) when a session is dropped on the list.

    Dropping on a folder or on one of its sessions moves it there; anywhere
    else takes it out of its folder.
    """
    def folder_at(y):
        row = listbox.get_row_at_y(y)
        return row, (row.folder if row else '')

    scrolling = _AutoScroll(listbox)

    def motion(_list, context, _x, y, time):
        scrolling.pointer(y)
        row, _folder = folder_at(y)
        if row:
            listbox.drag_highlight_row(row)
        else:
            listbox.drag_unhighlight_row()
        Gdk.drag_status(context, Gdk.DragAction.MOVE, time)
        return True

    def received(_list, context, _x, y, selection, _info, time):
        data = selection.get_data()
        Gtk.drag_finish(context, bool(data), False, time)
        if data:
            folder = folder_at(y)[1]
            # Later: moving rebuilds the list while Gtk still uses the row
            GLib.idle_add(lambda: move(data.decode(), folder) and False)

    listbox.drag_dest_set(Gtk.DestDefaults.DROP, _targets(),
                          Gdk.DragAction.MOVE)
    listbox.connect('drag-motion', motion)
    def leave(*_args):  # also just before a drop
        scrolling.stop()
        listbox.drag_unhighlight_row()

    listbox.connect('drag-leave', leave)
    listbox.connect('destroy', lambda *_args: scrolling.stop())
    listbox.connect('drag-drop', lambda widget, context, _x, _y, time: (
        widget.drag_get_data(context, Gdk.Atom.intern(DRAG, False), time)
        or True))
    listbox.connect('drag-data-received', received)
