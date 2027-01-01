"""The "Files" tab: the files of the server of the terminal.

It works on the terminal that has the focus or, while "Follow terminal" is on, on
the one that had it then. Every action keeps the server and folder it was
started with, even if the focus moves while a window is open. Nothing that talks
to the server runs on the interface's thread.
"""

import os
import posixpath
import stat
import threading
import time

from gi.repository import Gdk, Gio, GLib, GObject, Gtk, Pango

from terminatorlib.terminator import Terminator
from terminatorlib.util import get_config_dir

from ssh_sidebar_lib import (
    busy, fileops, link, log, names, pipes, progress, remote, settings,
    store)
from ssh_sidebar_lib.ui import (
    appearance,
    connect, editor, files_dialogs, files_edit, files_jobs, icons, menus)
from ssh_sidebar_lib.ui.dialog import show_error
from ssh_sidebar_lib.i18n import tr

TICK = 400  # ms between looks at the terminal
ICON, SHOWN, SIZE, PATH, ENTRY, TIP = range(6)
ROWS = 'SSH_SIDEBAR_FILES'
FROM_ROWS, FROM_URIS = 1, 2
REPLACE, SKIP, RESUME = 1, 2, 3
SORTS = {  # folders first, then as chosen
    'name': lambda e: (not e.is_dir, e.name.casefold(), e.name),
    'size': lambda e: (not e.is_dir, -e.size, e.name.casefold()),
    'date': lambda e: (not e.is_dir, -e.mtime, e.name.casefold()),
}


def local_paths(uris):
    """The files of this computer in a list of dropped URIs."""
    found = []
    for uri in uris:
        try:
            path, host = GLib.filename_from_uri(uri)
        except GLib.Error:
            continue
        if host in (None, '', 'localhost'):
            found.append(path)
    return found


def server_of(connection):
    """"session (user@host)" of a connection, or ''."""
    name, address = (connection or {}).get('name'), \
        (connection or {}).get('address')
    if not address:
        return ''
    return names.shown('%s (%s)' % (name, address) if name else address)


def counted(key, count, **values):
    """A sentence about files, in the singular for one; '' for none."""
    if not count:
        return ''
    return tr(key + '_one' if count == 1 else key, count=count, **values)


def header(connection):
    """Color and name of the session, and the address below, as markup."""
    name, address = connection.get('name'), connection.get('address')
    if not address:
        return ''
    text = GLib.markup_escape_text(names.shown(address))
    if name:
        text = '<b>%s</b>\n%s' % (
            GLib.markup_escape_text(names.shown(name)), text)
    return appearance.dot(connection.get('color')) + text


def with_server(detail, connection):
    server = server_of(connection)
    if not server:
        return detail
    return detail + '\n\n' + tr('files_on_server', server=server)


def tooltip(entry):
    """Permissions and date of an entry, as markup."""
    text = stat.filemode(entry.mode)
    if entry.mtime:
        try:
            text += '  ' + time.strftime('%Y-%m-%d %H:%M',
                                         time.localtime(entry.mtime))
        except (OverflowError, ValueError, OSError):
            pass  # a server may say any time
    return GLib.markup_escape_text(text)


def progress_texts(job, waiting):
    """(fraction or None, text of the bar, line under it) of a running job."""
    done = job.bytes + job.had
    meter = job.meter
    fraction, bar, left_bytes, left_files = None, '', None, None
    if job.total_bytes:
        fraction = min(1.0, done / job.total_bytes)
        bar = '%d%% · %s / %s' % (int(fraction * 100), GLib.format_size(done),
                                  GLib.format_size(job.total_bytes))
        left_bytes = job.total_bytes - done
        left_files = max(0, job.total_files - job.files)
    else:
        if job.total_files:
            fraction = min(1.0, max(0, job.files - 1) / job.total_files)
            bar = '%d / %d' % (job.files, job.total_files)
        elif done:
            bar = GLib.format_size(done)
    parts = []
    speed = meter.speed()
    if speed:
        parts.append(tr('files_speed', speed=GLib.format_size(int(speed))))
    seconds = meter.remaining(left_bytes, left_files)
    if seconds is not None:
        parts.append(tr('files_eta', time=progress.duration(seconds)))
    if waiting:
        parts.append(tr('files_waiting', count=waiting))
    return fraction, bar, ' · '.join(parts)


class FilesPanel(Gtk.Box):
    def __init__(self, window):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        self.window = window
        self.link = None  # the connection shown
        self.terminal = None
        self.folder = None  # the folder shown
        self.entries = []  # of that folder
        self.pinned = None  # the terminal being followed
        self.followed = None  # the last folder it reported
        self.generation = 0  # to drop answers of earlier listings
        self.cancel = threading.Event()
        self.listing = None  # the cancel event of the folder being listed
        self.asked = None  # what to list after it
        self.sort = 'name'
        self.notice_kind = None
        self.notice_seen = False
        self.jobs = files_jobs.of(window)
        self.edits = files_edit.of(window)
        self.edits.on_sent = self._edit_sent

        self.pages = Gtk.Stack()
        self.message = Gtk.Label(wrap=True, max_width_chars=24)
        self.ended = None  # the connection that ended, if that is what shows
        self.reconnect_button = Gtk.Button(
            label=tr('files_reconnect'), halign=Gtk.Align.CENTER,
            no_show_all=True)
        self.reconnect_button.connect('clicked', lambda _b: self.reconnect())
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8,
                      valign=Gtk.Align.CENTER)
        box.pack_start(self.message, False, False, 0)
        box.pack_start(self.reconnect_button, False, False, 0)
        self.pages.add_named(box, 'message')
        self.pages.add_named(self._browser(), 'browser')
        self.pack_start(self.pages, True, True, 0)
        # What happened, outside the pages: still there if the server is gone
        self.notice = Gtk.Label(xalign=0, wrap=True, max_width_chars=24,
                                selectable=True, no_show_all=True)
        self.notice.set_line_wrap_mode(Pango.WrapMode.WORD_CHAR)
        self.pack_start(self.notice, False, False, 0)
        self.notice_folder = None  # of this computer, to be opened
        self.open_button = Gtk.Button(label=tr('files_open_folder'),
                                      halign=Gtk.Align.START,
                                      no_show_all=True)
        self.open_button.connect('clicked', lambda _b: self.open_folder())
        self.pack_start(self.open_button, False, False, 0)
        self.edits.seen = self._seen
        self.pack_start(self._status(), False, False, 0)
        self._show_message('files_connect')

        # No "destroy" handler: PyGObject crashes running one while an
        # undestroyed panel is collected at exit. tick() notices by itself
        self.timer = GLib.timeout_add(TICK, self.tick)

    # Building ---------------------------------------------------------------

    def _button(self, bar, icon, tooltip_text, action, kind=Gtk.Button):
        button = kind()
        button.add(icons.image(icon))
        button.set_relief(Gtk.ReliefStyle.NONE)
        button.set_tooltip_text(tooltip_text)
        button.get_accessible().set_name(tooltip_text)
        button.connect('clicked', lambda _button: action())
        bar.pack_start(button, False, False, 0)
        return button

    def _browser(self):
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        # Which server this is: never to be taken for another
        # The address wraps: its end says which domain it is
        self.server = Gtk.Label(xalign=0, wrap=True, width_chars=8,
                                max_width_chars=24, no_show_all=True)
        self.server.set_line_wrap_mode(Pango.WrapMode.WORD_CHAR)
        box.pack_start(self.server, False, False, 0)
        # That the panel no longer goes with the focus has to be seen
        self.pin = Gtk.Label(xalign=0, wrap=True, max_width_chars=24,
                             no_show_all=True)
        box.pack_start(self.pin, False, False, 0)
        bar = Gtk.Box()
        bar.get_style_context().add_class('ssh-tools')

        def separator():
            bar.pack_start(Gtk.Separator(orientation=Gtk.Orientation.VERTICAL),
                           False, False, 3)

        self._button(bar, 'up', tr('files_up'), self.up)
        self._button(bar, 'reload', tr('files_refresh'), self.reload)
        separator()
        self.hidden_button = self._button(
            bar, 'hidden', tr('files_hidden'), self._fill_again,
            Gtk.ToggleButton)
        self.follow_button = self._button(
            bar, 'follow', tr('files_follow_help'), self._follow_toggled,
            Gtk.ToggleButton)
        separator()
        self._button(bar, 'folder-new', tr('new_folder'), self.new_folder)
        self.upload_button = self._button(
            bar, 'upload', tr('files_upload'), self.upload_files)
        self.download_button = self._button(
            bar, 'download', tr('files_download'), self.download)
        self.download_button.set_sensitive(False)
        box.pack_start(bar, False, False, 0)

        self.path = Gtk.Entry(width_chars=8)
        self.path.set_direction(Gtk.TextDirection.LTR)
        self.path.set_tooltip_text(tr('files_path'))
        self.path.get_accessible().set_name(tr('files_path'))
        self.path.connect('activate', self._go)
        box.pack_start(self.path, False, False, 0)

        self.store = Gtk.TreeStore(Gio.Icon, str, str, GObject.TYPE_PYOBJECT,
                                   GObject.TYPE_PYOBJECT, str)
        self.tree = Gtk.TreeView(model=self.store, headers_visible=False,
                                 enable_search=True,
                                 search_column=SHOWN)
        self.tree.set_tooltip_column(TIP)
        column = Gtk.TreeViewColumn()
        column.set_expand(True)
        image = Gtk.CellRendererPixbuf()
        column.pack_start(image, False)
        column.add_attribute(image, 'gicon', ICON)
        text = Gtk.CellRendererText(ellipsize=Pango.EllipsizeMode.MIDDLE)
        column.pack_start(text, True)
        column.add_attribute(text, 'text', SHOWN)  # never markup
        self.tree.append_column(column)
        size = Gtk.CellRendererText(xalign=1, sensitive=False)
        self.tree.append_column(Gtk.TreeViewColumn(
            cell_renderer=size, text=SIZE))
        self.selection = self.tree.get_selection()
        self.selection.set_mode(Gtk.SelectionMode.MULTIPLE)
        self.selection.connect('changed', lambda _s: self._selected())
        self.tree.connect('row-activated', self._activated)
        self.tree.connect('test-expand-row', self._expand)
        self.tree.connect('button-press-event', self._pressed)
        self.tree.connect('button-release-event', self._released)
        self.tree.connect('popup-menu', self._popup_key)
        self.tree.connect('key-press-event', self._key)
        self._drag_and_drop()
        scroll = Gtk.ScrolledWindow()
        scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        scroll.set_overlay_scrolling(False)
        scroll.add(self.tree)
        over = Gtk.Overlay()
        over.add(scroll)
        self.loading = Gtk.Spinner(halign=Gtk.Align.CENTER,
                                   valign=Gtk.Align.CENTER, no_show_all=True)
        self.loading.set_size_request(24, 24)
        self.empty = Gtk.Label(wrap=True, max_width_chars=20,
                               justify=Gtk.Justification.CENTER,
                               margin=12, halign=Gtk.Align.CENTER,
                               valign=Gtk.Align.CENTER, no_show_all=True)
        for child in (self.loading, self.empty):
            over.add_overlay(child)
            over.set_overlay_pass_through(child, True)  # drops reach the list
        box.pack_start(over, True, True, 0)

        self.note = Gtk.Label(xalign=0, wrap=True, max_width_chars=24,
                              no_show_all=True)
        box.pack_start(self.note, False, False, 0)
        return box

    def _status(self):
        self.status = Gtk.Box(spacing=4, no_show_all=True)
        texts = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)

        def label():
            made = Gtk.Label(xalign=0, ellipsize=Pango.EllipsizeMode.END,
                             width_chars=8)
            texts.pack_start(made, False, False, 0)
            return made

        self.status_label = label()
        self.progress = Gtk.ProgressBar()
        texts.pack_start(self.progress, False, False, 0)
        # Below the bar, in the theme's text color: readable on any theme
        self.amount_label = label()
        self.detail_label = label()
        self.detail_label.set_ellipsize(Pango.EllipsizeMode.NONE)
        self.detail_label.set_line_wrap(True)
        self.detail_label.set_max_width_chars(24)
        self.spinner = Gtk.Spinner(no_show_all=True)
        self.status.pack_start(self.spinner, False, False, 0)
        self.status.pack_start(texts, True, True, 0)
        self.cancel_button = self._button(
            self.status, 'stop', tr('files_cancel'), self._cancel_pressed)
        texts.show_all()
        self.cancel_button.show_all()
        return self.status

    def _cancel_menu(self):
        menu = menus.build([
            (tr('files_cancel_one'), 'stop', self.jobs.cancel_current),
            (tr('files_cancel_all'), 'stop', self.jobs.cancel)])
        menu.attach_to_widget(self.cancel_button, None)
        return menu

    def _cancel_pressed(self):
        if self.jobs.current and self.jobs.waiting:
            self._cancel_menu().popup_at_widget(
                self.cancel_button, Gdk.Gravity.SOUTH_WEST,
                Gdk.Gravity.NORTH_WEST, None)
        else:
            self.jobs.cancel()

    def gone(self):
        """Destroying the sidebar takes the children out of the panel."""
        return self.pages.get_parent() is None

    # Which terminal ---------------------------------------------------------

    def _current_terminal(self):
        if self.pinned is not None:
            if self.pinned in Terminator().terminals:
                return self.pinned
            self.follow_button.set_active(False)
            self.pinned = None
        visible = getattr(self.window, 'get_visible_terminals', None)
        if not visible or not list(visible()):
            return None
        return connect.current_terminal(self.window)

    @staticmethod
    def link_of(terminal):
        """(the connection that runs in the terminal, why there is none).

        Only the ssh in the foreground counts: after it ends, or with another
        one typed by hand, an earlier connection must not be shown as this one.
        """
        links = connect.links_of(terminal)
        last = links[-1] if links else None
        running = busy.command_line(terminal) if links else None
        # One that was shown and is gone, unless another ssh was typed since
        ended = 'files_ended' if last and last.get('seen') and not (
            running and os.path.basename(running[0]) == 'ssh') \
            else 'files_connect'
        if running is not None:
            links = [found for found in links if not found.get('off') and (
                'ControlPath=' + found['control'].replace('%', '%%')
                in running)]
        if not links:
            return None, ended
        found = links[-1]
        if found.get('off'):
            return None, 'files_off'
        return (found, None) if link.usable(found) else (None, ended)

    def tick(self):
        """Follow the focus, the connection and, if asked, the folder."""
        if self.gone():
            self.cancel.set()  # stops the listings still running
            if self.listing:
                self.listing.set()
            return False
        self._show_progress()
        if self.get_mapped():
            self.look()
            # After the look: what was never on the screen is not dropped by it
            self.notice_seen = self.notice.get_visible()
        return True

    def look(self):
        terminal = self._current_terminal()
        found, why = self.link_of(terminal)
        if found is None and self.pinned is not None:
            # Nothing left to stay on, and the button that unpins is not on
            # the page that says so
            self.pinned = None
            self.follow_button.set_active(False)
            terminal = self._current_terminal()
            found, why = self.link_of(terminal)
        if found is None:
            if self.link is not None:
                self._drop_stale(ended=True)
            ended = connect.links_of(terminal)[-1] \
                if why == 'files_ended' else None
            if self.link is not None or self.message.get_name() != why \
                    or ended is not self.ended:
                self.link = self.folder = self.terminal = None
                self.generation += 1
                self._show_message(why, ended, terminal)
            return
        found['seen'] = True
        reported = link.folder_of(found, terminal.vte
                                  .get_current_directory_uri())
        if found is not self.link:
            self.link, self.terminal = found, terminal
            self.folder, self.followed = None, reported
            server = server_of(found)
            self.server.set_markup(header(found))
            self.server.set_tooltip_text(server or None)
            self.server.set_visible(bool(server))
            self.pages.set_visible_child_name('browser')
            self.entries = []
            self.store.clear()
            self.path.set_text('')
            self._drop_stale()
            start = reported if self.pinned is not None else None
            self.load(start or found.get('folder') or reported)
        elif self.pinned is not None and reported \
                and reported != self.followed:
            self.followed = reported
            self.load(reported)
        self._explain_follow(reported)

    def _explain_follow(self, reported):
        text = ''
        if self.pinned is not None and reported is None:
            text = tr('files_follow_unavailable' if self.link.get('follow')
                      else 'files_follow_off')
        self.note.set_text(text)
        self.note.set_visible(bool(text))
        pinned = ''
        if self.pinned is not None:
            pinned = tr('files_pinned' if reported else 'files_pinned_only',
                        server=names.shown(self.link.get('name')
                                           or server_of(self.link)))
        self.pin.set_text(pinned)
        self.pin.set_visible(bool(pinned))

    def _drop_stale(self, ended=False):
        """Another connection is shown, or this one ended. News of what went
        well goes. A failure stays if it was not seen yet; what a transfer
        left halfway also stays when the connection ends."""
        if self.notice_kind == 'done' or self.notice_seen and (
                not ended or self.notice_kind == 'list'):
            self._notice('')

    def _notice(self, text, kind=None, folder=None):
        self.notice_seen = False
        self.notice_kind = kind if text else None
        self.notice_folder = folder
        self.open_button.set_visible(bool(folder))
        self.notice.set_text(text)
        self.notice.set_visible(bool(text))

    def _follow_toggled(self):
        if not self.follow_button.get_active():
            self.pinned = None
            self.note.hide()
            self.pin.hide()
            return
        self.pinned = None
        self.pinned = self._current_terminal()
        self.followed = None
        if self.pinned is None:
            self.follow_button.set_active(False)
        else:
            self.look()

    def open_folder(self):
        try:
            Gio.AppInfo.launch_default_for_uri(
                Gio.File.new_for_path(self.notice_folder).get_uri(), None)
        except GLib.Error as ex:
            show_error(self.window, tr('files_failed'), str(ex))

    def _seen(self, connection):
        """Is the person looking at the files of that server?"""
        return bool(not self.gone() and self.get_mapped()
                    and self.window.is_active() and self.link is not None
                    and link.identity(self.link) == link.identity(connection))

    def _show_message(self, key, ended=None, terminal=None):
        self.message.set_name(key)  # which message, for tick()
        self.ended, self.ended_terminal = ended, terminal
        server = names.shown(ended.get('name') or server_of(ended)) \
            if ended else ''
        self.message.set_text(tr(key, server=server) if ended else tr(key))
        self.reconnect_button.set_visible(bool(ended and self._session()))
        self.pages.set_visible_child_name('message')

    def _session(self):
        """The saved session of the connection that ended, or None."""
        wanted = self.ended and self.ended.get('session')
        if not wanted:
            return None
        try:
            return store.find(store.load(connect.data_file()), wanted)
        except (OSError, ValueError):
            return None

    def reconnect(self):
        session, terminal = self._session(), self.ended_terminal
        if session:
            connect.connect(self.window, session, 'here', terminal=terminal)

    # Listing ----------------------------------------------------------------

    def _in_background(self, work, done):
        """work() in a thread, then done(value, error) here."""
        def finished(value, error):
            if not self.gone():
                done(value, error)
            return False

        def run():
            try:
                GLib.idle_add(finished, work(), None)
            except BaseException as ex:
                GLib.idle_add(finished, None, ex)

        threading.Thread(target=run, daemon=True).start()

    def load(self, path=None):
        """Show the folder; None is the one the connection starts in."""
        self.generation += 1
        if self.link is None:
            return
        self.asked = self.generation, self.link, path
        if self.listing:  # one at a time: a slow server is not asked twice
            self.listing.set()
        else:
            self._list()

    def _list(self):
        (generation, connection, path), self.asked = self.asked, None
        cancel = self.listing = threading.Event()
        self._state()

        def work():
            with remote.Remote(connection, cancel) as channel:
                folder = path or channel.home()
                return folder, channel.list(folder)

        def done(value, error):
            self.listing = None
            self._state()
            if self.asked:
                if self.asked[0] == self.generation:
                    self._list()
                    return
                self.asked = None
            if generation != self.generation:
                return
            if error is not None:
                log.error('files_list', error)
                where = '%s: ' % names.shown(path) if path else ''
                self._notice(where + self._explain(error), 'list')
                if self.folder is not None:  # the list is still of that one
                    self.path.set_text(self.shown_path)
                    self.path.set_position(-1)
                if self.folder is None and path is not None:
                    self.load()
                return
            same = value[0] == self.folder
            kept = self._marked() if same else ((), ())
            if self.notice_kind == 'list' and value[0] == path:
                self._notice('')
            self.folder, self.entries = value
            connection['folder'] = self.folder
            self.path.set_text(names.shown(self.folder))
            self.shown_path = self.path.get_text()
            self.path.set_position(-1)
            self._fill()
            self._mark(*kept)
            self._state()
            self._selected()

        self._in_background(work, done)

    def _state(self):
        """Being listed, or empty: never to be taken for each other."""
        loading = self.listing is not None
        self.loading.set_visible(loading)
        if loading:
            self.loading.start()
        else:
            self.loading.stop()
        empty = not loading and self.folder is not None and not len(self.store)
        if empty:
            self.empty.set_text(tr('files_all_hidden' if self.entries
                                   else 'files_empty_folder'))
        self.empty.set_visible(empty)

    def _selected(self):
        """What the toolbar can do with what is selected."""
        self.download_button.set_sensitive(bool(self.selected()))
        target = self._target()
        text = tr('files_upload')
        if target:
            text = tr('files_upload_to', folder=names.shown(target))
        self.upload_button.set_tooltip_text(text)

    def _fill_again(self):
        self._fill()
        self._state()

    def _marked(self):
        """(selected, open) paths of the first level, to keep on a reload."""
        return ({path for path, _entry in self.selected()},
                {row[PATH] for row in self.store
                 if self.tree.row_expanded(row.path)})

    def _mark(self, selected, opened):
        for row in self.store:
            if row[PATH] in opened:
                self.tree.expand_row(row.path, False)
            if row[PATH] in selected:
                self.selection.select_iter(row.iter)

    def reload(self):
        if self.link is not None:
            self.load(self.folder)

    def up(self):
        if self.folder:
            self._notice('')
            self.load(posixpath.dirname(self.folder))

    def _go(self, _entry):
        text = self.path.get_text()
        self._notice('')
        if self.folder and text == self.shown_path:
            self.load(self.folder)  # its real name, not the one shown
        elif text:
            self.load(posixpath.normpath(posixpath.join(self.folder or '/',
                                                        text)))

    def _append(self, parent, folder, entry):
        icon = icons.gicon('folder' if entry.is_dir else 'file')
        name = names.short(entry.name) + (' →' if entry.is_link else '')
        size = '' if entry.is_dir else GLib.format_size(entry.size)
        row = self.store.append(parent, (
            icon, name, size, names.join(folder, entry.name), entry,
            tooltip(entry)))
        if entry.is_dir:  # listed when opened
            self.store.append(row, (None, '…', '', None, None, None))

    def _visible(self, entries):
        if not self.hidden_button.get_active():
            entries = [e for e in entries if not e.name.startswith('.')]
        return sorted(entries, key=SORTS[self.sort])

    def set_sort(self, sort):
        self.sort = sort
        kept = self._marked()
        self._fill()
        self._mark(*kept)

    def _fill(self):
        self.store.clear()
        if self.folder is None:
            return
        for entry in self._visible(self.entries):
            self._append(None, self.folder, entry)

    def _expand(self, _tree, row, _path):
        child = self.store.iter_children(row)
        if child is None or self.store[child][PATH] is not None:
            return False
        if self.store[child][ENTRY] == 'loading':
            return False
        self.store[child][ENTRY] = 'loading'
        folder, connection = self.store[row][PATH], self.link
        reference = Gtk.TreeRowReference.new(self.store,
                                             self.store.get_path(row))
        generation = self.generation

        def work():
            with remote.Remote(connection, self.cancel) as channel:
                return channel.list(folder)

        def done(entries, error):
            if generation != self.generation or not reference.valid():
                return
            here = self.store.get_iter(reference.get_path())
            placeholder = self.store.iter_children(here)
            if error is not None:
                self.store[placeholder][ENTRY] = None
                self.tree.collapse_row(reference.get_path())
                log.error('files_list', error)
                self._notice(self._explain(error), 'list')
                return
            for entry in self._visible(entries):
                self._append(here, folder, entry)
            if self.store.iter_n_children(here) > 1:
                self.store.remove(placeholder)
            else:
                self.store[placeholder][SHOWN] = tr('files_empty')

        self._in_background(work, done)
        return False

    # Selection and menu -----------------------------------------------------

    def selected(self):
        """[(path, Entry)] of the selected rows."""
        model, paths = self.selection.get_selected_rows()
        return [(model[p][PATH], model[p][ENTRY]) for p in paths
                if model[p][PATH] is not None]

    def _activated(self, _tree, path, _column):
        full, entry = self.store[path][PATH], self.store[path][ENTRY]
        if full is None:
            return
        if entry.is_dir:
            self._notice('')
            self.load(full)
        else:
            self.edit(full, entry)

    def _pressed(self, tree, event):
        found = tree.get_path_at_pos(int(event.x), int(event.y))
        if event.button == Gdk.BUTTON_SECONDARY \
                and event.type == Gdk.EventType.BUTTON_PRESS:
            if found and not self.selection.path_is_selected(found[0]):
                self.selection.unselect_all()
                self.selection.select_path(found[0])
            elif not found:
                self.selection.unselect_all()
            self.menu().popup_at_pointer(event)
            return True
        # Keep several rows selected while they are dragged
        modifiers = event.state & (Gdk.ModifierType.CONTROL_MASK
                                   | Gdk.ModifierType.SHIFT_MASK)
        if event.button == Gdk.BUTTON_PRIMARY and not modifiers \
                and event.type == Gdk.EventType.BUTTON_PRESS and found \
                and self.selection.path_is_selected(found[0]) \
                and self.selection.count_selected_rows() > 1:
            self.selection.set_select_function(lambda *_args: False)
        return False

    def _released(self, _tree, _event):
        self.selection.set_select_function(lambda *_args: True)
        return False

    def _popup_key(self, _tree):
        self.menu().popup_at_widget(self.tree, Gdk.Gravity.CENTER,
                                    Gdk.Gravity.CENTER, None)
        return True

    def _key(self, _tree, event):
        actions = {Gdk.KEY_Delete: self.delete, Gdk.KEY_F2: self.rename,
                   Gdk.KEY_F5: self.reload, Gdk.KEY_BackSpace: self.up}
        action = actions.get(event.keyval)
        if action:
            action()
        return bool(action)

    def menu(self):
        chosen = self.selected()
        one = chosen[0] if len(chosen) == 1 else None
        entries = []
        if one and one[1].is_dir:
            entries.append((tr('files_open'), 'folder',
                            lambda: self.load(one[0])))
        elif one:  # as the preferences say, then the other editor
            external = settings.load(get_config_dir())['edit_with'] \
                == 'external'
            other = 'internal' if external else 'external'
            entries += [
                (tr('files_edit'), 'edit', lambda: self.edit(*one)),
                (tr('files_edit_internal' if external else 'ed_external'),
                 'edit', lambda: self.edit(*one, how=other))]
        if chosen:
            entries += [
                (tr('files_download'), 'download', self.download),
                (tr('files_download_targz'), 'download', self.download_targz),
                None]
        entries += [
            (tr('files_upload'), 'upload', self.upload_files),
            (tr('files_upload_folder'), 'upload', self.upload_folder),
            (tr('new_folder'), 'folder-new', self.new_folder),
            None,
            (tr('files_sort'), 'settings', menus.build([
                (tr('files_sort_' + key), 'reload',
                 lambda key=key: self.set_sort(key)) for key in SORTS]))]
        if chosen:
            entries.append(None)
            if one:
                entries.append((tr('files_rename'), 'edit', self.rename))
            entries += [
                (tr('files_move'), 'folder', self.move_to),
                (tr('files_permissions'), 'settings', self.permissions),
                (tr('files_owner'), 'group', self.owner),
                None, (tr('files_delete'), 'trash', self.delete)]
        menu = menus.build(entries)
        menu.attach_to_widget(self.tree, None)
        return menu

    def _target(self):
        """Where new things go: a selected folder, else the one shown."""
        chosen = self.selected()
        if len(chosen) == 1 and chosen[0][1].is_dir:
            return chosen[0][0]
        return self.folder

    # Actions ----------------------------------------------------------------

    @staticmethod
    def _explain(error):
        if isinstance(error, remote.Gone):
            return tr('files_gone')
        if isinstance(error, remote.Refused):
            return tr('files_refused')
        if isinstance(error, remote.NoTree):
            return tr('files_chmod_no_shell')
        if isinstance(error, fileops.NoSpace):
            return tr('files_no_space', needed=GLib.format_size(error.needed),
                      free=GLib.format_size(error.free))
        return names.shown(str(error))[:300] or type(error).__name__

    def _failed(self, operation, error):
        log.error('files_' + operation, error)
        detail = self._explain(error)
        if operation == 'chown' and not isinstance(
                error, (remote.Gone, remote.Refused)):
            detail = tr('files_chown_refused', error=detail)
        show_error(self.window, tr('files_failed'), detail)

    def _now(self, operation, connection, work, then=None, changes=False):
        """work(channel) in a thread, then then(value) if it worked."""
        def done(value, error):
            if self.gone():  # the sidebar was rebuilt: errors are still said
                if error is not None and not pipes.cancelled(error):
                    self._failed(operation, error)
                return
            self._show_progress()
            if pipes.cancelled(error):
                return
            if error is not None:
                self._failed(operation, error)
            else:
                log.write('files', op=operation, result='ok')
                if then:
                    then(value)
            if changes and connection is self.link:
                self.reload()

        self._notice('')
        self.jobs.quick(connection, work, done)
        self._show_progress()

    def _queue(self, title, operation, connection, work, changes=True,
               ended=None):
        """ended(job): (what to say, folder of this computer or None)."""
        def done(job, error):
            log.write('files', op=operation, files=job.files,
                      result=type(error).__name__ if error else 'ok',
                      skipped=len(job.skipped))
            if self.gone():  # the sidebar was rebuilt: what failed is said
                if error is not None and not pipes.cancelled(error):
                    self._failed(operation, error)
                skipped = job.skipped + [
                    ('exists', posixpath.basename(target))
                    for _local, target in job.differs]
                if error is None and skipped:
                    self._report_skipped(skipped)
                return
            self._show_progress()
            if changes and connection is self.link:
                self.reload()
            if error is not None:
                if job.started:
                    self._interrupted(operation, connection)
                if not pipes.cancelled(error):
                    self._failed(operation, error)
                return
            said, folder = ended(job) if ended else ('', None)
            if job.server_made:
                said = '\n'.join(filter(None, (
                    said, tr('files_targz_unverified'))))
            if said:
                self._notice(said, None if job.server_made else 'done', folder)
            if job.skipped:
                self._report_skipped(job.skipped)
            if job.differs:
                self._offer_replace(job.differs, connection)

        self._notice('')
        self.jobs.add(title, connection, work, done)
        self._show_progress()

    def _interrupted(self, operation, connection):
        """Say what a transfer or delete that did not end left behind."""
        if operation == 'upload':
            self._notice(with_server(tr('files_upload_partial'), connection))
        elif operation == 'delete' and not connection.get('noshell'):
            self._notice(with_server(tr('files_delete_running'), connection))
        elif operation == 'chown':
            self._notice(with_server(tr('files_chown_partial'), connection))

    def _offer_replace(self, pairs, connection):
        """Files that could not be resumed, since what is there differs."""
        listed = files_dialogs.listing(
            [posixpath.basename(target) for _local, target in pairs])
        if files_dialogs.ask(
                self.window, tr('files_differs'),
                with_server(listed, connection),
                ((tr('replace'), REPLACE),)) != REPLACE:
            return
        self._queue(
            tr('files_uploading'), 'upload', connection,
            lambda channel, job: fileops.upload_again(channel, pairs, job))

    def _report_skipped(self, skipped):
        lines = ['%s — %s' % (name, tr('files_skip_' + reason))
                 for reason, name in skipped[:files_dialogs.LISTED]]
        if len(skipped) > files_dialogs.LISTED:
            lines.append('… (+%d)' % (len(skipped) - files_dialogs.LISTED))
        show_error(self.window, tr('files_skipped'), '\n'.join(lines))

    def _show_progress(self):
        current, quick = self.jobs.current, bool(self.jobs.pending)
        self.status.set_visible(bool(current) or quick)
        self.spinner.set_visible(quick)
        if quick:
            self.spinner.start()
        else:
            self.spinner.stop()
        self.progress.set_visible(bool(current))
        self.amount_label.set_visible(bool(current))
        self.detail_label.set_visible(bool(current))
        if current is None:
            self.status_label.set_text(tr('files_working') if quick else '')
            return
        title, job, connection = current
        # Logging out in the terminal waits for its channels to close
        self.status.set_tooltip_text(
            with_server(tr('files_holds_logout'), connection))
        self.status_label.set_text(
            '%s %s' % (title, getattr(job, 'name', '')))
        fraction, bar, detail = progress_texts(job, len(self.jobs.waiting))
        self.amount_label.set_text(bar)
        self.detail_label.set_text(detail)
        if fraction is not None:
            self.progress.set_fraction(fraction)
        elif time.monotonic() - getattr(self, '_pulsed', 0) > 0.1:
            self._pulsed = time.monotonic()
            self.progress.pulse()

    def _choose(self, title, action, folder=False, multiple=False,
                suggested=None):
        """The local paths chosen, or []."""
        chooser = Gtk.FileChooserNative(title=title,
                                        transient_for=self.window,
                                        action=action)
        chooser.set_select_multiple(multiple)
        if suggested:
            chooser.set_current_name(suggested)
            chooser.set_do_overwrite_confirmation(True)
        paths = []
        if chooser.run() == Gtk.ResponseType.ACCEPT:
            paths = (chooser.get_filenames() if multiple
                     else [chooser.get_filename()])
        chooser.destroy()
        return [p for p in paths if p]

    def _overwrite(self, taken, connection=None, resumable=False):
        """(names to replace, resume?), or None to give up."""
        if not taken:
            return (), False
        buttons = [(tr('files_skip'), SKIP), (tr('replace'), REPLACE)]
        if resumable:
            buttons.append((tr('files_resume'), RESUME))
        detail = files_dialogs.listing(list(taken))
        if resumable:
            detail += '\n\n' + tr('files_resume_explain')
        if connection is not None:
            detail = with_server(detail, connection)
        answer = files_dialogs.ask(
            self.window, tr('files_exists'), detail, buttons)
        if answer not in (SKIP, REPLACE, RESUME):
            return None
        return set(taken) if answer != SKIP else (), answer == RESUME

    def download(self):
        paths = [path for path, _entry in self.selected()]
        connection = self.link
        if not paths:
            return
        found = self._choose(tr('files_download_to'),
                             Gtk.FileChooserAction.SELECT_FOLDER)
        if not found:
            return
        folder = found[0]
        answer = self._overwrite(fileops.local_conflicts(
            folder, [posixpath.basename(p) for p in paths]))
        if answer is None:
            return
        self._queue(
            tr('files_downloading'), 'download', connection,
            lambda channel, job: fileops.download(
                channel, paths, folder, job, answer[0]), changes=False,
            ended=lambda job: (counted(
                'files_downloaded', job.files, folder=names.shown(folder)),
                folder if job.files else None))

    def download_targz(self):
        chosen = self.selected()
        connection = self.link
        if not chosen:
            return
        # From several folders: relative to the one that holds them all
        parent = posixpath.commonpath([posixpath.dirname(path)
                                       for path, _entry in chosen])
        paths = [path for path, _entry in chosen]
        wanted = [posixpath.relpath(path, parent) for path in paths
                  if not any(path.startswith(other + '/') for other in paths)]
        name = wanted[0] if len(wanted) == 1 else posixpath.basename(parent)
        name = name if names.safe(name) else 'files'
        found = self._choose(tr('files_download_targz'),
                             Gtk.FileChooserAction.SAVE,
                             suggested=name + '.tar.gz')
        if not found:
            return
        self._queue(
            tr('files_downloading'), 'targz', connection,
            lambda channel, job: fileops.targz(
                channel, parent, wanted, found[0], job), changes=False,
            ended=lambda job: (
                tr('files_saved_file', path=names.shown(found[0])),
                os.path.dirname(found[0])))

    def upload_files(self):
        target, connection = self._target(), self.link
        found = self._choose(tr('files_upload'), Gtk.FileChooserAction.OPEN,
                             multiple=True)
        self.upload(found, target, connection)

    def upload_folder(self):
        target, connection = self._target(), self.link
        found = self._choose(tr('files_upload_folder'),
                             Gtk.FileChooserAction.SELECT_FOLDER,
                             multiple=True)
        self.upload(found, target, connection)

    def upload(self, sources, target, connection):
        if not sources or not target or connection is None:
            return
        local = {os.path.basename(os.path.abspath(s)): s for s in sources}

        def asked(taken):
            # A smaller file, or a folder, may be what an upload left halfway
            resumable = any(
                entry.is_dir or os.path.isfile(local[name])
                and entry.size < os.path.getsize(local[name])
                for name, entry in taken.items())
            answer = self._overwrite(taken, connection, resumable)
            if answer is None:
                return
            self._queue(
                tr('files_uploading'), 'upload', connection,
                lambda channel, job: fileops.upload(
                    channel, sources, target, job, answer[0], answer[1]),
                ended=lambda job: (counted(
                    'files_uploaded', job.files, folder=names.shown(target)),
                    None))

        self._now('conflicts', connection,
                  lambda channel: fileops.remote_conflicts(
                      channel, list(local), target), asked)

    def _valid_name(self, name):
        if names.safe(name):
            return True
        show_error(self.window, tr('files_failed'), tr('files_unsafe_name'))
        return False

    def new_folder(self):
        target, connection = self._target(), self.link
        if not target:
            return
        name = files_dialogs.prompt(self.window, tr('new_folder_title'),
                                    tr('folder_name'), '', tr('create'))
        if name and self._valid_name(name):
            self._now('mkdir', connection, lambda channel: channel.mkdir(
                names.join(target, name)), changes=True)

    def rename(self):
        chosen, connection = self.selected(), self.link
        if len(chosen) != 1:
            return
        path = chosen[0][0]
        old = posixpath.basename(path)
        name = files_dialogs.prompt(self.window, tr('rename'), tr('name'),
                                    names.shown(old), tr('rename'))
        if name and name != names.shown(old) and self._valid_name(name):
            new = names.join(posixpath.dirname(path), name)
            self._now('rename', connection,
                      lambda channel: channel.rename(path, new), changes=True)

    def move_to(self):
        paths = [path for path, _entry in self.selected()]
        connection, folder = self.link, self.folder
        if not paths:
            return
        label = tr('files_move_label')
        if server_of(connection):
            label += ' — ' + server_of(connection)
        typed = files_dialogs.prompt(
            self.window, tr('files_move_title'), label,
            names.shown(folder), tr('files_move_button'))
        if not typed:
            return
        target = folder if typed == names.shown(folder) else \
            posixpath.normpath(posixpath.join(folder, typed))
        self.move(paths, target, connection)

    def move(self, paths, target, connection):
        if not paths or not target or connection is None:
            return
        self._queue(
            tr('files_moving'), 'move', connection,
            lambda channel, job: fileops.move(channel, paths, target, job))

    def delete(self):
        chosen, connection = self.selected(), self.link
        if not chosen:
            return
        paths = [path for path, _entry in chosen]
        detail = files_dialogs.listing([posixpath.basename(p) for p in paths])
        if files_dialogs.ask(
                self.window, counted('files_delete_question', len(paths)),
                with_server(detail + '\n\n' + tr('cannot_undo'), connection),
                ((tr('files_delete_button'), REPLACE),), REPLACE) != REPLACE:
            return
        self._queue(
            tr('files_deleting'), 'delete', connection,
            lambda channel, job: fileops.delete(channel, paths, job))

    def permissions(self):
        chosen, connection = self.selected(), self.link
        if not chosen:
            return
        # chmod follows a link: it would change another file than the one shown
        targets = [(path, entry) for path, entry in chosen
                   if not entry.is_link]
        if not targets:
            show_error(self.window, tr('files_failed'), tr('files_chmod_link'))
            return
        warnings = []
        if len(targets) < len(chosen):
            warnings.append(tr('files_chmod_links_left'))
        if len({entry.is_dir for _path, entry in targets}) > 1:
            warnings.append(tr('files_chmod_mixed'))
        paths = [path for path, _entry in targets]
        folders = {path for path, entry in targets if entry.is_dir}

        def ask(found):
            modes = [(path, stat.S_IMODE(entry.mode))
                     for path, entry in zip(paths, found) if entry]
            if not modes:
                return
            differ = 0  # the bits that are not the same in all of them
            for _path, mode in modes:
                differ |= mode ^ modes[0][1]
            notes = warnings + [tr('files_chmod_differ')] * bool(differ)
            title = (names.shown(posixpath.basename(paths[0]))
                     if len(paths) == 1
                     else tr('files_items', count=len(paths)))
            if server_of(connection):
                title += ' — ' + server_of(connection)
            chosen = files_dialogs.Permissions(
                self.window, title, modes[0][1], '\n'.join(notes),
                differ, bool(folders)).run()
            if chosen is None:
                return
            value, mask, recursive, exact = chosen

            def change(channel, job=None):
                for path, mode in modes:
                    if job:
                        job.file(names.shown(posixpath.basename(path)))
                    if recursive and path in folders:
                        channel.chmod_tree(path, value, mask, exact)
                        continue
                    new = (mode & ~mask) | (value & mask)
                    if new != mode or not differ:
                        channel.chmod(path, new)

            if not recursive:
                self._now('chmod', connection, change, changes=True)
                return
            detail = files_dialogs.listing(
                [posixpath.basename(path) for path, _mode in modes])
            detail += '\n\n' + tr('files_chmod_tree_exact' if exact
                                  else 'files_chmod_tree')
            if files_dialogs.ask(
                    self.window, tr('files_chmod_tree_question'),
                    with_server(detail, connection),
                    ((tr('apply'), REPLACE),), REPLACE) == REPLACE:
                self._queue(tr('files_changing_mode'), 'chmod', connection,
                            change)

        self._now('stat', connection,
                  lambda channel: [channel.stat(path) for path in paths], ask)

    def _edit_sent(self, path):
        if self.gone():
            return
        self._notice(tr('files_edit_sent', path=names.shown(path)), 'done')
        self.reload()

    def owner(self):
        chosen, connection = self.selected(), self.link
        if not chosen:
            return
        paths = [path for path, _entry in chosen]
        folders = any(entry.is_dir and not entry.is_link
                      for _path, entry in chosen)
        shown = (names.shown(posixpath.basename(paths[0])) if len(paths) == 1
                 else tr('files_items', count=len(paths)))

        def ask(found):
            user, group, named = found
            if len(paths) > 1:  # they may differ: nothing is assumed
                user = group = ''
            title = shown
            if server_of(connection):
                title += ' — ' + server_of(connection)
            typed = files_dialogs.Owner(
                self.window, title, user, group, folders, named,
                len(paths) > 1).run()
            if typed is None:
                return
            new_user, new_group, recursive = typed
            # Only what was changed: the rest of a tree keeps what it has
            new_user = '' if new_user == user else new_user
            new_group = '' if new_group == group else new_group
            if not (new_user or new_group):
                return
            valid = names.account if named else names.number
            if not all(valid(n) for n in (new_user, new_group) if n):
                show_error(self.window, tr('files_failed'), tr(
                    'files_owner_invalid' if named else 'files_owner_ids'))
                return
            detail = files_dialogs.listing(
                [posixpath.basename(p) for p in paths])
            detail += '\n\n%s: %s\n%s: %s' % (
                tr('perm_owner'), new_user or '—',
                tr('perm_group'), new_group or '—')
            if recursive:
                detail += '\n' + tr('files_owner_recursive')
            if files_dialogs.ask(
                    self.window,
                    counted('files_chown_question', len(paths)),
                    with_server(detail, connection),
                    ((tr('files_owner_change'), REPLACE),)) != REPLACE:
                return
            self._queue(
                tr('files_changing_owner'), 'chown', connection,
                lambda channel, job: fileops.chown(
                    channel, paths, new_user, new_group, recursive, job))

        self._now('stat', connection,
                  lambda channel: channel.ownership(paths[0]), ask)

    def edit(self, path, entry, how=None):
        """how: 'internal', 'external', or as the preferences say."""
        if entry.size > files_edit.MAX_SIZE or (
                entry.mode and not entry.is_link
                and not stat.S_ISREG(entry.mode)):
            show_error(self.window, tr('files_failed'), tr(
                'files_edit_large' if entry.size > files_edit.MAX_SIZE
                else 'files_edit_binary'))
            return
        self._notice('')
        failed = lambda error: self._failed('edit', error)  # noqa: E731
        how = how or settings.load(get_config_dir())['edit_with']
        if how == 'external':
            self.edits.edit(self.link, path, failed)
        else:
            internal = editor.of(self.window)
            internal.on_saved = self._edit_sent
            internal.open(self.link, path,
                          0 if entry.is_link else entry.mode, failed)
        self._show_progress()

    # Drag and drop ------------------------------------------------------------

    def _drag_and_drop(self):
        rows = Gtk.TargetEntry.new(ROWS, Gtk.TargetFlags.SAME_WIDGET,
                                   FROM_ROWS)
        uris = Gtk.TargetEntry.new('text/uri-list', 0, FROM_URIS)
        self.tree.enable_model_drag_source(
            Gdk.ModifierType.BUTTON1_MASK, [rows], Gdk.DragAction.MOVE)
        self.tree.enable_model_drag_dest(
            [rows, uris], Gdk.DragAction.MOVE | Gdk.DragAction.COPY)
        self.tree.connect('drag-data-get', self._drag_get)
        self.tree.connect('drag-data-received', self._drag_received)
        self.tree.connect('drag-data-delete', lambda tree, _context:
                          GObject.signal_stop_emission_by_name(
                              tree, 'drag-data-delete'))

    def _drag_get(self, tree, _context, data, _info, _time):
        data.set(data.get_target(), 8, b'rows')
        GObject.signal_stop_emission_by_name(tree, 'drag-data-get')

    def _drop_folder(self, x, y):
        """The folder under the pointer: a folder row, else the one of the row
        there, else the one shown."""
        found = self.tree.get_dest_row_at_pos(x, y)
        if not found:
            return self.folder
        row = self.store[found[0]]
        if row[PATH] is not None and row[ENTRY].is_dir:
            return row[PATH]
        parent = row.parent
        return parent[PATH] if parent else self.folder

    def _drag_received(self, tree, context, x, y, data, info, when):
        GObject.signal_stop_emission_by_name(tree, 'drag-data-received')
        self._released(tree, None)
        target, connection = self._drop_folder(x, y), self.link
        paths = [path for path, _entry in self.selected()]
        uris = data.get_uris() if info == FROM_URIS else []
        context.finish(True, False, when)
        # Outside the drag: a question may follow
        if info == FROM_URIS:
            GLib.idle_add(lambda: self.dropped_files(
                local_paths(uris), target, connection) and False)
        else:
            GLib.idle_add(lambda: self.dropped(
                paths, target, connection) and False)

    def dropped_files(self, paths, target, connection):
        """Files of this computer dropped on the list: a drag may be a slip,
        or start in a page that put its own addresses there."""
        if not paths or not target or connection is None:
            return
        detail = '%s\n\n→ %s' % (files_dialogs.listing(paths),
                                 names.shown(target))
        if files_dialogs.ask(
                self.window, tr('files_upload_question'),
                with_server(detail, connection),
                ((tr('files_upload_confirm'), 1),)) == 1:
            self.upload(paths, target, connection)

    def dropped(self, paths, target, connection):
        """Rows dragged onto a folder: moved, after asking."""
        paths = [p for p in paths
                 if p != target and posixpath.dirname(p) != target]
        if not paths or not target:
            return
        detail = files_dialogs.listing([posixpath.basename(p) for p in paths])
        if files_dialogs.ask(
                self.window, tr('files_move_question', count=len(paths),
                                folder=names.shown(target)),
                with_server(detail, connection),
                ((tr('files_move_button'), REPLACE),)) == REPLACE:
            self.move(paths, target, connection)
