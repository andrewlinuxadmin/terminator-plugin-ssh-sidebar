"""The list of the sidebar: folders, sessions, search and drag and drop."""

from gi.repository import Gdk, GLib, Gtk, Pango

from ssh_sidebar_lib import folders, store
from ssh_sidebar_lib.ui import appearance, icons
from ssh_sidebar_lib.i18n import tr

DRAG = 'ssh-sidebar-session'
INDENT = 16
address, matches = store.address, store.matches


def _targets():
    return [Gtk.TargetEntry.new(DRAG, Gtk.TargetFlags.SAME_APP, 0)]


def rows(sessions, listed, search, recent=()):
    """What to list: ('folder', path or None, open) and ('session', s, depth).

    Before them, out of a search, ('section', name, True) and ('shortcut', s, 0)
    for the favorites and the sessions of the ids in "recent".

    None is the heading of the sessions without a folder, shown only when there
    are folders. A search hides what does not match and opens the folders.
    """
    words = search.casefold().split()
    by_folder = {}
    for session in sorted(sessions, key=lambda s: s['name'].lower()):
        if matches(session, words):
            by_folder.setdefault(folders.key(session['folder']), []).append(
                session)
    collapsed = {folders.key(f['name']) for f in listed if f['collapsed']}
    result = []
    if not words:
        by_id = {s['id']: s for s in sessions}
        for section, found in (
                ('favorites', [s for s in sorted(
                    sessions, key=lambda s: s['name'].lower())
                    if s['favorite']]),
                ('recent', [by_id[i] for i in recent if i in by_id])):
            if found:
                result.append(('section', section, True))
                result += [('shortcut', s, 0) for s in found]
    shortcuts = bool(result)
    for folder in listed:
        name = folder['name']
        if words and not any(k and folders.inside(k, name)
                             for k in by_folder):
            continue
        if not words and any(folders.key(above) in collapsed
                             for above in folders.chain(name)[:-1]):
            continue
        opened = bool(words) or not folder['collapsed']
        result.append(('folder', name, opened))
        if opened:
            result += [('session', session, folders.depth(name))
                       for session in by_folder.get(folders.key(name), [])]
    loose = by_folder.get('', [])
    if listed and (loose or not words):
        result.append(('folder', None, True))
    elif shortcuts:
        result.append(('section', 'all_sessions', True))
    result += [('session', session, 0) for session in loose]
    return result


def group_of(kind, item, current):
    """The group a row of rows() belongs to, after a row of "current"."""
    if kind == 'section':
        return 'loose' if item == 'all_sessions' else item
    if kind == 'folder':
        return 'loose' if item is None else 'folders'
    return current


def _separate(row, before):
    """A line above the first row of every group but the first one."""
    starts = before is not None and before.group != row.group
    if not starts:
        row.set_header(None)
    elif row.get_header() is None:
        line = Gtk.Separator()
        line.show()
        row.set_header(line)


def separate_groups(listbox):
    """Rows need a "group" before they are added."""
    listbox.set_header_func(_separate)


def _label(markup, cut=Pango.EllipsizeMode.END):
    label = Gtk.Label(xalign=0)
    label.set_markup(markup)
    label.set_ellipsize(cut)
    return label


def session_row(session, level):
    row = Gtk.ListBoxRow()
    row.session_id = session['id']
    row.folder = session['folder']
    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
    box.set_border_width(4)
    box.set_margin_start(INDENT * level)
    # Not bold: the headings of the sections stand out
    title = GLib.markup_escape_text(session['name'])
    if session['color']:
        title = '<span foreground="%s">●</span> %s' % (session['color'],
                                                      title)
    name = _label(title)
    name.get_style_context().add_class('ssh-name')
    box.pack_start(name, False, False, 0)
    box.pack_start(_label('<small>%s</small>'
                          % GLib.markup_escape_text(address(session)),
                          # host and port are at the end
                          Pango.EllipsizeMode.MIDDLE),
                   False, False, 0)
    row.shortcut = False
    handle = Gtk.EventBox(visible_window=False)
    handle.add(box)
    handle.drag_source_set(Gdk.ModifierType.BUTTON1_MASK, _targets(),
                           Gdk.DragAction.MOVE)
    handle.connect('drag-data-get', _drag_data_get, row)
    handle.connect('drag-begin', _drag_begin, session['name'])
    row.add(handle)
    mark = session['color'] and '%s: %s' % (
        tr('color'), appearance.color_name(session['color']))
    row.set_tooltip_text('\n\n'.join(filter(None, (
        address(session), mark, session['description']))))
    return row


def section_row(name):
    """The heading of the favorites, the recent ones or all sessions."""
    row = folder_row(None, True, None, name)
    row.folder = None  # nothing can be dropped here
    return row


def shortcut_row(session):
    """A session listed again, under Favorites or Recent."""
    row = session_row(session, 0)
    row.folder = None
    row.shortcut = True
    return row


def folder_row(name, opened, toggle, heading='no_folder'):
    """A heading; name None is the one of the sessions without folder."""
    row = Gtk.ListBoxRow()
    row.session_id = None
    row.folder = name or ''
    row.heading = True
    box = Gtk.Box(spacing=4)
    box.set_border_width(4)
    box.set_margin_start(INDENT * max(folders.depth(name or '') - 1, 0))
    if name is None:
        row.set_selectable(False)
        row.set_activatable(False)
        title = _label('<span weight="heavy">%s</span>'
                       % GLib.markup_escape_text(tr(heading)))
        title.get_style_context().add_class('ssh-title')
        box.pack_start(title, True, True, 0)
    else:
        button = icons.button(
            'folder-open' if opened else 'folder', Gtk.IconSize.MENU,
            tr('close_folder' if opened else 'open_folder',
               name=folders.leaf(name)))
        button.set_relief(Gtk.ReliefStyle.NONE)
        button.set_focus_on_click(False)
        button.connect('clicked', lambda _button: toggle(name))
        box.pack_start(button, False, False, 0)
        title = _label('<b>%s</b>' % GLib.markup_escape_text(
            folders.leaf(name)))
        title.get_style_context().add_class('ssh-name')
        box.pack_start(title, True, True, 0)
        row.set_tooltip_text(name)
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
        """The row and its folder; None where nothing can be dropped."""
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
            if folder is None:
                return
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
