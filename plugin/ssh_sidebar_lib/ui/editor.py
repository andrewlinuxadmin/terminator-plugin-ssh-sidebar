"""The internal editor of files of the server: one window, a tab per file.

The text never leaves this computer except to the server and path of its tab.
"""

import functools
import hashlib
import os
import stat
import tempfile
import threading

from gi.repository import Gdk, GLib, Gtk, Pango

from terminatorlib.util import get_config_dir

from ssh_sidebar_lib import (
    fileops, link, log, names, pipes, recovery, search, settings, shellfs,
    textfile)
from ssh_sidebar_lib.ui import (
    appearance, icons, editor_view, files_dialogs, files_jobs, menus)
from ssh_sidebar_lib.ui.dialog import show_error
from ssh_sidebar_lib.i18n import tr

MAX_SIZE = 10 * 1024 * 1024
SAVE, DISCARD, OVERWRITE, RELOAD, RECOVER = 1, 2, 3, 4, 5
KEEP_EVERY = 2000  # ms between recovery copies
KEEP_SOON = 300  # ms after a change, for texts shorter than KEEP_NOW
KEEP_NOW = 1024 * 1024
BULK = 500  # replacements above which the whole text is set at once
NAMES = {'utf-8': 'UTF-8', 'utf-16-le': 'UTF-16 LE',
         'utf-16-be': 'UTF-16 BE', 'latin-1': 'ISO 8859-1',
         'cp1252': 'Windows-1252'}


def _digest(data):
    return hashlib.sha256(data).digest()


def _fetch(channel, path):
    """The contents, never more than MAX_SIZE whatever the server says."""
    data = bytearray()

    def write(chunk):
        data.extend(chunk)
        if len(data) > MAX_SIZE:
            raise OSError(tr('files_edit_large'))

    channel.read(path, write)
    return bytes(data)


def show_diff(window, title, detail, text, buttons, destroys=None):
    """A question with the differences below it; the response. destroys: the
    response that loses something."""
    dialog = Gtk.Dialog(title=title, transient_for=window, modal=True)
    dialog.add_button(tr('cancel'), Gtk.ResponseType.CANCEL)
    for label, response in buttons:
        button = dialog.add_button(label, response)
        if response == destroys:
            button.get_style_context().add_class('destructive-action')
    dialog.set_default_response(Gtk.ResponseType.CANCEL)
    dialog.set_default_size(640, 420)
    area = dialog.get_content_area()
    area.set_border_width(8)
    area.set_spacing(6)
    codes = textfile.hidden(text)
    if codes:
        detail = '\n\n'.join(filter(None, (
            detail, tr('ed_hidden_chars', codes=codes))))
    if detail:
        area.pack_start(Gtk.Label(label=detail, xalign=0, wrap=True),
                        False, False, 0)
    view = editor_view.View(text, 'changes.diff')
    view.widget.set_editable(False)
    scroll = Gtk.ScrolledWindow()
    scroll.add(view.widget)
    area.pack_start(scroll, True, True, 0)
    dialog.show_all()
    response = dialog.run()
    dialog.destroy()
    return response


def differences(old, new, old_name, new_name):
    found = textfile.diff(old, new, old_name, new_name)
    if found is None or textfile.longest_line(found) > textfile.MAX_LINE + 1:
        return tr('ed_diff_large')
    return found or tr('ed_no_changes')


class Tab:
    def __init__(self, editor, connection, path, mode, data, form, text):
        self.editor, self.connection, self.path = editor, connection, path
        self.target = path  # where a save writes: elsewhere for a link
        self.hidden = textfile.hidden(text)  # shown in the status bar
        self.server = connection.get('address') or ''
        self.key = link.identity(connection)
        self.suffix = ''  # what tells it from another tab of the same name
        self.name = path.rsplit('/', 1)[-1]
        self.data, self.digest = data, _digest(data)  # as on the server
        self.original, self.form = text, form
        self.mode = mode & 0o777
        # Not UTF-8 nor marked: read as one that never fails
        self.guessed = form.encoding == 'latin-1'
        self.readonly = bool(mode) and not mode & 0o222
        self.saving = False
        self.kept = None  # the text of the recovery copy
        self.message = ''  # what was last said about this file
        self.copy = recovery.new_copy()
        self.again = None  # what to do after one more save
        self.view = editor_view.View(text, self.name)
        values = editor.values
        tabs = textfile.uses_tabs(text)
        self.view.indentation(values['edit_tab'],
                              values['edit_spaces'] if tabs is None
                              else not tabs)
        self.view.widget.set_editable(not self.readonly)
        self.buffer = self.view.buffer
        color = self.view.widget.get_style_context()
        found, background = color.lookup_color('theme_selected_bg_color')
        self.tag = self.buffer.create_tag(
            'ssh-sidebar-match', underline=Pango.Underline.DOUBLE)
        if found:
            background.alpha = 0.4
            self.tag.set_property('background-rgba', background)
        self.page = Gtk.ScrolledWindow()
        self.page.add(self.view.widget)
        self.label = Gtk.Box(spacing=4)
        self.title = Gtk.Label(ellipsize=Pango.EllipsizeMode.MIDDLE,
                               width_chars=12)
        close = Gtk.Button(label='×', relief=Gtk.ReliefStyle.NONE)
        close.set_tooltip_text(tr('close'))
        close.connect('clicked', lambda _b: editor.close_tab(self))
        self.label.pack_start(self.title, True, True, 0)
        self.label.pack_start(close, False, False, 0)
        self.label.show_all()
        self.buffer.connect('modified-changed', lambda _b: self.retitle())
        self.buffer.connect('mark-set', lambda *_a: editor.status())
        self.buffer.connect('changed', lambda _b: editor.changed(self))
        self.retitle()
        self.page.show_all()

    @property
    def where(self):
        return names.shown('%s:%s' % (self.server, self.path)
                           if self.server else self.path)

    def modified(self):
        return self.buffer.get_modified()

    def retitle(self):
        text = names.shown(self.name)
        if self.suffix:
            text += ' — ' + self.suffix
        self.title.set_width_chars(28 if self.suffix else 12)
        self.title.set_text(('• ' if self.modified() else '') + text)
        self.label.set_tooltip_text(self.where)
        self.editor.retitle()

    def keep(self):
        """The recovery copy: only of what is not on the server."""
        try:
            if self.modified():
                text = self.view.text()
                if text != self.kept:
                    recovery.save(self.key, self.path, text,
                                  self.digest.hex(), self.copy)
                    self.kept = text
            elif self.kept is not None:
                self.forget()
        except OSError as ex:
            log.error('editor_recovery', ex)

    def forget(self):
        recovery.remove(self.key, self.path, self.copy)
        self.kept = None


class Editor(Gtk.Window):
    def __init__(self, window):
        super().__init__()
        self.owner = window
        self.tabs = []
        self.cursors = {}  # (server's identity, path) -> offset, while the window lasts
        self.opening = set()
        self.values = settings.load(get_config_dir())
        self.zoom = 100
        self.matches = []
        self.searched = None  # what the matches are of
        self.generation = 0
        self.searching = False
        self.pending_search = None
        self.on_saved = None  # called with the path after an upload
        self.set_default_size(820, 600)
        self.css = Gtk.CssProvider()
        self._build()
        self.timer = GLib.timeout_add(KEEP_EVERY, self._keep)
        self.dead = False
        self.keep_soon = None
        self.connect('delete-event', self._on_delete)
        self.connect('destroy', lambda _w: setattr(self, 'dead', True))
        self.connect('key-press-event', self._key)
        window.connect('destroy', lambda _w: self._gone())
        recovery.clean_old()

    # Building ---------------------------------------------------------------

    def _build(self):
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        self.add(box)
        bar = Gtk.Box(spacing=4, border_width=4)
        self.buttons = {}
        for key, icon, action in (
                ('save', 'save', lambda: self.save()),
                ('ed_reload', 'reload', self.reload),
                ('ed_changes', 'changes', self.changes),
                ('ed_copy', 'duplicate', self.save_copy),
                ('ed_undo', 'undo', lambda: self.history('undo')),
                ('ed_redo', 'redo', lambda: self.history('redo')),
                ('ed_find', 'search', self._toggle_find)):
            button = Gtk.Button(label=tr(key), image=icons.image(icon),
                                always_show_image=True)
            button.connect('clicked', lambda _b, action=action: action())
            bar.pack_start(button, False, False, 0)
            self.buttons[key] = button
        options = Gtk.Button(label=tr('ed_options'),
                             image=icons.image('settings'),
                             always_show_image=True)
        options.connect('clicked', lambda b: self.menu().popup_at_widget(
            b, Gdk.Gravity.SOUTH_WEST, Gdk.Gravity.NORTH_WEST, None))
        bar.pack_end(options, False, False, 0)
        box.pack_start(bar, False, False, 0)
        row = Gtk.Box(spacing=8, margin_start=6)
        self.who = Gtk.Label(xalign=0)  # color and name of the session
        row.pack_start(self.who, False, False, 0)
        self.where = Gtk.Label(xalign=0, ellipsize=Pango.EllipsizeMode.START,
                               selectable=True)
        row.pack_start(self.where, True, True, 0)
        box.pack_start(row, False, False, 0)
        self.readonly_bar = Gtk.InfoBar(message_type=Gtk.MessageType.WARNING,
                                        no_show_all=True)
        label = Gtk.Label(label=tr('ed_readonly_info'), xalign=0, wrap=True)
        self.readonly_bar.get_content_area().add(label)
        label.show()
        box.pack_start(self.readonly_bar, False, False, 0)
        self.book = Gtk.Notebook(scrollable=True)
        self.book.connect('switch-page', lambda *_a: GLib.idle_add(
            self._switched))
        box.pack_start(self.book, True, True, 0)
        box.pack_start(self._find_bar(), False, False, 0)
        status = Gtk.Box(spacing=12, border_width=4)
        self.position = Gtk.Label(xalign=0)
        self.message = Gtk.Label(xalign=0, ellipsize=Pango.EllipsizeMode.END,
                                 selectable=True)
        self.progress = Gtk.ProgressBar(no_show_all=True)
        status.pack_start(self.position, False, False, 0)
        status.pack_start(self.message, True, True, 0)
        status.pack_start(self.progress, False, False, 0)
        box.pack_start(status, False, False, 0)
        box.show_all()

    def _find_bar(self):
        self.find_bar = Gtk.Box(orientation=Gtk.Orientation.VERTICAL,
                                spacing=4, border_width=4, no_show_all=True)
        row = Gtk.Box(spacing=4)
        self.query = Gtk.Entry(placeholder_text=tr('ed_search'), hexpand=True)
        self.query.connect('changed', lambda _e: self._later())
        self.query.connect('activate', lambda _e: self.step(1))
        self.query.connect('key-press-event', self._query_key)
        row.pack_start(self.query, True, True, 0)
        self.count = Gtk.Label()
        row.pack_start(self.count, False, False, 0)
        for key, action in (('ed_previous', lambda: self.step(-1)),
                            ('ed_next', lambda: self.step(1))):
            button = Gtk.Button(label=tr(key))
            button.connect('clicked', lambda _b, a=action: a())
            row.pack_start(button, False, False, 0)
        self.replace_toggle = Gtk.ToggleButton(label=tr('ed_replace_toggle'))
        self.replace_toggle.connect('toggled', lambda b: self.replace_row
                                    .set_visible(b.get_active()))
        row.pack_start(self.replace_toggle, False, False, 0)
        close = icons.button('close', Gtk.IconSize.MENU, tr('close'))
        close.set_relief(Gtk.ReliefStyle.NONE)
        close.set_tooltip_text(tr('close'))
        close.connect('clicked', lambda _b: self.show_find(False))
        self.close_find = close
        row.pack_start(close, False, False, 0)
        self.find_bar.pack_start(row, False, False, 0)
        row = self.replace_row = Gtk.Box(spacing=4)
        self.replacement = Gtk.Entry(placeholder_text=tr('ed_replacement'),
                                     hexpand=True)
        self.replacement.connect('activate', lambda _e: self.replace())
        row.pack_start(self.replacement, True, True, 0)
        self.replace_widgets = [self.replacement]
        for key, action in (('replace', self.replace),
                            ('ed_replace_all', self.replace_all)):
            button = Gtk.Button(label=tr(key))
            button.connect('clicked', lambda _b, a=action: a())
            row.pack_start(button, False, False, 0)
            self.replace_widgets.append(button)
        self.find_bar.pack_start(row, False, False, 0)
        row = Gtk.Box(spacing=12)
        self.flags = {}
        for key in ('regex', 'case', 'word'):
            check = Gtk.CheckButton(label=tr('ed_' + key))
            check.connect('toggled', lambda _c: self.search())
            row.pack_start(check, False, False, 0)
            self.flags[key] = check
        self.find_bar.pack_start(row, False, False, 0)
        for child in self.find_bar.get_children():
            child.show_all()
        self.replace_row.set_no_show_all(True)
        self.replace_row.hide()
        return self.find_bar

    def menu(self):
        tab = self.tab()
        lines = menus.build([(tr('ed_' + key), 'edit', action) for key, action
                             in (('comment', self.comment),
                                 ('indent', self.indent),
                                 ('unindent', self.unindent),
                                 ('duplicate', self.duplicate),
                                 ('delete_line', self.delete_lines),
                                 ('up', lambda: self.move_lines(-1)),
                                 ('down', lambda: self.move_lines(1)),
                                 ('upper', lambda: self.case(str.upper)),
                                 ('lower', lambda: self.case(str.lower)))])
        menu = menus.build([(tr('ed_lines'), 'edit', lines),
                            (tr('ed_goto'), 'search', self.go_to_line)])
        menu.append(Gtk.SeparatorMenuItem())

        def check(key, label, active, action):
            item = Gtk.CheckMenuItem(label=label, active=active)
            item.connect('toggled', lambda i: action(i.get_active()))
            menu.append(item)

        def radios(label, choices, current, action):
            item = Gtk.MenuItem(label=label)
            sub, group = Gtk.Menu(), None
            for value, text in choices:
                radio = Gtk.RadioMenuItem(label=text, group=group)
                group = group or radio
                radio.set_active(value == current)
                radio.connect('toggled', lambda i, v=value:
                              i.get_active() and action(v))
                sub.append(radio)
            item.set_submenu(sub)
            menu.append(item)

        check('edit_wrap', tr('ed_wrap'), self.values['edit_wrap'],
              lambda on: self.option('edit_wrap', on))
        if editor_view.GtkSource:
            check('edit_whitespace', tr('ed_whitespace'),
                  self.values['edit_whitespace'],
                  lambda on: self.option('edit_whitespace', on))
        check('edit_trim', tr('ed_trim'), self.values['edit_trim'],
              lambda on: self.option('edit_trim', on))
        if tab:
            check('edit_spaces', tr('ed_spaces'), tab.view.spaces,
                  lambda on: self.option('edit_spaces', on))
            radios(tr('ed_tab_width'), [(n, str(n)) for n in (2, 4, 8)],
                   tab.view.tab_width,
                   lambda n: self.option('edit_tab', n))
            if tab.form.newline != 'mixed':
                radios(tr('ed_newline'),
                       [(n, n.upper()) for n in textfile.NEWLINES],
                       tab.form.newline, lambda n: self.convert(newline=n))
            encodings = [(e, NAMES[e]) for e in textfile.ENCODINGS]
            radios(tr('ed_encoding'), encodings, tab.form.encoding,
                   lambda e: self.convert(encoding=e))
            reopen = menus.build([(NAMES[e], 'reload',
                                   lambda e=e: self.reopen(e))
                                  for e in textfile.ENCODINGS])
            menu.append(menus.item(tr('ed_reopen'), 'reload', reopen))
        menu.show_all()
        menu.attach_to_widget(self, None)
        return menu

    # Tabs -------------------------------------------------------------------

    def tab(self):
        page = self.book.get_current_page()
        widget = self.book.get_nth_page(page) if page >= 0 else None
        return next((t for t in self.tabs if t.page is widget), None)

    def open(self, connection, path, mode, failed):
        """Show the file, fetching it if it has no tab."""
        server = link.identity(connection)
        for tab in self.tabs:
            if (tab.key, tab.path) == (server, path):
                tab.connection = connection  # the older one may have ended
                self.book.set_current_page(self.book.page_num(tab.page))
                self.present()
                return
        if (server, path) in self.opening:
            return
        self.opening.add((server, path))

        def fetched(value, error):
            self.opening.discard((server, path))
            if error is None:
                try:
                    target, data = value
                    self.add_file(connection, path, mode, data, target)
                except Exception as ex:
                    error = ex
            if error is not None and not pipes.cancelled(error):
                failed(error)

        def fetch(channel):
            target = channel.target(path)
            return target, _fetch(channel, target)

        files_jobs.of(self.owner).quick(connection, fetch, fetched)

    def add_file(self, connection, path, mode, data, target=None):
        try:
            text, form = textfile.decode(data)
        except textfile.Binary:
            raise OSError(tr('files_edit_binary')) from None
        except UnicodeError:
            raise OSError(tr('ed_cannot_decode')) from None
        if textfile.longest_line(text) > textfile.MAX_LINE:
            raise OSError(tr('ed_long_line'))
        if text.count('\n') >= textfile.MAX_LINES:
            raise OSError(tr('ed_many_lines'))
        if not editor_view.holds(text):
            raise OSError(tr('files_edit_binary'))
        tab = Tab(self, connection, path, mode, data, form, text)
        tab.target = target or path
        self.tabs.append(tab)
        self.book.append_page(tab.page, tab.label)
        self.book.set_tab_reorderable(tab.page, True)
        self.book.set_current_page(self.book.page_num(tab.page))
        self._apply(tab)
        self._tell_apart()
        offset = self.cursors.get((tab.key, path), 0)
        tab.buffer.place_cursor(tab.buffer.get_iter_at_offset(offset))
        self.present()
        self._scroll(tab)
        if not self._offer_recovery(tab):  # neither recovered nor discarded
            self._remove(tab, forget=False)
            return
        self._switched()

    def _offer_recovery(self, tab):
        """False if the question about unsaved text was left unanswered."""
        copy = recovery.newest(tab.key, tab.path)
        if copy is None:
            return True
        kept = recovery.load(tab.key, tab.path, copy)
        if kept is None or kept[0] == tab.original:
            recovery.remove(tab.key, tab.path, copy)
            return True
        kept, base = kept
        if not editor_view.holds(kept):  # left on disk, never shown cut
            return True
        changed = base not in ('', tab.digest.hex())
        detail = tab.where
        if changed:
            detail += '\n\n' + tr('ed_recover_changed')
        answer = show_diff(
            self, tr('ed_recover_question', name=names.shown(tab.name)),
            detail, differences(tab.original, kept, tab.where, tab.where),
            ((tr('ed_discard'), DISCARD), (tr('ed_recover'), RECOVER)))
        if answer == RECOVER:  # read-only too: it can be saved as a copy
            self._set_text(tab, kept)
            if changed:  # a save then shows what differs, and asks
                try:
                    tab.digest = bytes.fromhex(base)
                except ValueError:
                    tab.digest = b''
                self._say(tab, tr('ed_recover_changed'))
            tab.keep()  # as this tab's own, then the old one goes
            if tab.kept == kept:
                recovery.remove(tab.key, tab.path, copy)
        elif answer == DISCARD:
            recovery.remove(tab.key, tab.path, copy)
        else:
            return False
        return True

    def close_tab(self, tab):
        """False if the user gave up. A save closes the tab when it is done."""
        if tab.modified():
            answer = files_dialogs.ask(
                self, tr('ed_modified_question', name=names.shown(tab.name)),
                tab.where, ((tr('ed_discard'), DISCARD), (tr('save'), SAVE)))
            if answer == SAVE:
                self.save(tab, lambda: self.close_tab(tab))
                return False
            if answer != DISCARD:
                return False
        self._remove(tab)
        return True

    def _remove(self, tab, forget=True):
        self.cursors[(tab.key, tab.path)] = tab.buffer.get_property(
            'cursor-position')
        if forget:
            tab.forget()
        recovery.release(tab.copy)
        self.tabs.remove(tab)
        self.book.remove_page(self.book.page_num(tab.page))
        self._tell_apart()
        if not self.tabs:
            self.hide()

    def _tell_apart(self):
        """Tabs of the same name also show the folder, as far as it takes,
        and the server if the path is the same."""
        seen = []
        for tab in self.tabs:
            same = [t for t in self.tabs if t is not tab and t.name == tab.name]
            tab.suffix = ''
            if same:
                parts = tab.path.split('/')[:-1]
                others = [t.path.split('/')[:-1] for t in same]
                different = [o for o in others if o != parts]
                if different:
                    depth = 1
                    while depth < len(parts) and any(
                            o[-depth:] == parts[-depth:] for o in different):
                        depth += 1
                    tab.suffix = '/'.join(parts[-depth:]) or '/'
                if len(different) < len(others):
                    server = tab.connection.get('name') or tab.server
                    if any((t.connection.get('name') or t.server) == server
                           for t in same if t.path == tab.path):
                        server = '%s %s' % (server, tab.server)
                    tab.suffix = ' '.join(filter(None, (tab.suffix, server)))
                tab.suffix = names.shown(tab.suffix)
                if (tab.name, tab.suffix) in seen:  # nothing else differs
                    tab.suffix += ' #%d' % (seen.count((tab.name,
                                                        tab.suffix)) + 1)
                seen.append((tab.name, tab.suffix))
        for tab in self.tabs:
            tab.retitle()

    def close_all(self):
        """True if every tab closed."""
        return all([self.close_tab(tab) for tab in list(self.tabs)])

    def _on_delete(self, *_args):
        """The window is only hidden, to be shown again by the next file."""
        if self.close_all():
            self.hide()
        return True

    def unsent(self):
        return any(tab.modified() for tab in self.tabs)

    def _gone(self):
        for timer in (self.timer, self.keep_soon):
            if timer:
                GLib.source_remove(timer)
        self.timer = self.keep_soon = None
        for tab in self.tabs:
            if tab.modified():
                tab.keep()
            else:
                tab.forget()
            recovery.release(tab.copy)
        self.destroy()

    def _keep(self):
        for tab in self.tabs:
            tab.keep()
        return True

    def _keep_once(self):
        self.keep_soon = None
        self._keep()
        return False

    # State shown ------------------------------------------------------------

    def _switched(self):
        self.retitle()
        self.status()
        if self.find_bar.get_visible():
            self.search()
        tab = self.tab()
        if tab:
            tab.view.widget.grab_focus()
        return False

    def retitle(self):
        tab = self.tab()
        if not tab:
            return
        self.set_title(('• ' if tab.modified() else '') + tab.where)
        if tab.target != tab.path:
            self.where.set_text('%s → %s' % (tab.where,
                                             names.shown(tab.target)))
        else:
            self.where.set_text(tab.where)
        self.buttons['save'].set_sensitive(not tab.readonly)
        self.readonly_bar.set_visible(tab.readonly)
        for widget in self.replace_widgets:
            widget.set_sensitive(not tab.readonly)
        self.who.set_markup(appearance.dot(tab.connection.get('color'))
                            + GLib.markup_escape_text(
                                names.shown(tab.connection.get('name') or '')))

    def status(self):
        tab = self.tab()
        if not tab:
            return
        self._show_said(tab)
        cursor = tab.buffer.get_iter_at_mark(tab.buffer.get_insert())
        parts = [tr('ed_position', line=cursor.get_line() + 1,
                    column=cursor.get_line_offset() + 1),
                 NAMES.get(tab.form.encoding, tab.form.encoding)
                 + (' BOM' if tab.form.bom else '')
                 + (' (%s)' % tr('ed_guessed') if tab.guessed else ''),
                 tab.form.newline.upper(),
                 '%s: %d' % (tr('ed_spaces') if tab.view.spaces else 'Tab',
                             tab.view.tab_width)]
        if tab.hidden:
            parts.insert(0, tr('ed_hidden_chars', codes=tab.hidden))
        if tab.readonly:
            parts.append(tr('ed_readonly'))
        self.position.set_text(' · '.join(parts))

    def changed(self, tab):
        if tab.message == tr('ed_saved'):  # no longer true
            self._say(tab, '')
        if tab.buffer.get_char_count() < KEEP_NOW:
            hidden = textfile.hidden(tab.view.text())
            if hidden != tab.hidden:
                tab.hidden = hidden
                if tab is self.tab():
                    self.status()
        # Soon after typing; large files wait for the next round
        if not self.keep_soon and tab.buffer.get_char_count() < KEEP_NOW:
            self.keep_soon = GLib.timeout_add(KEEP_SOON, self._keep_once)
        if tab is self.tab() and self.find_bar.get_visible():
            self._later()

    def _apply(self, tab):
        tab.view.widget.set_wrap_mode(
            Gtk.WrapMode.WORD_CHAR if self.values['edit_wrap']
            else Gtk.WrapMode.NONE)
        tab.view.whitespace(self.values['edit_whitespace'])
        tab.view.widget.get_style_context().add_provider(
            self.css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)

    def option(self, key, value):
        self.values[key] = value
        settings.save(get_config_dir(), **{key: value})
        tab = self.tab()
        if tab and key in ('edit_tab', 'edit_spaces'):
            tab.view.indentation(
                value if key == 'edit_tab' else tab.view.tab_width,
                value if key == 'edit_spaces' else tab.view.spaces)
        for each in self.tabs:
            self._apply(each)
        self.status()

    def set_zoom(self, step):
        self.zoom = min(300, max(50, self.zoom + step * 10)) if step else 100
        self.css.load_from_data(
            ('textview { font-size: %d%%; }' % self.zoom).encode())

    def convert(self, **changes):
        """Another line ending or encoding, at the next save."""
        tab = self.tab()
        if tab.readonly:
            return
        form = tab.form._replace(**changes)
        if 'encoding' in changes:  # UTF-16 without its mark reads as binary
            marks = {e: m for m, e in textfile._BOMS}
            form = form._replace(bom=marks.get(form.encoding, b'')
                                 if form.encoding.startswith('utf-16')
                                 else b'')
        if form != tab.form:
            tab.form, tab.guessed = form, False
            tab.buffer.set_modified(True)
            self.status()

    # Text -------------------------------------------------------------------

    def _scroll(self, tab):
        tab.view.widget.scroll_to_mark(tab.buffer.get_insert(), 0.1, False,
                                       0, 0)

    def history(self, which):
        tab = self.tab()
        if tab and not tab.readonly:
            getattr(tab.view.history, which)()
            self._scroll(tab)

    def _edit(self, tab, changes):
        """[(start, end, text)] offsets, as one undoable step."""
        tab.buffer.begin_user_action()
        for start, end, text in sorted(changes, reverse=True):
            first = tab.buffer.get_iter_at_offset(start)
            tab.buffer.delete(first, tab.buffer.get_iter_at_offset(end))
            tab.buffer.insert(tab.buffer.get_iter_at_offset(start), text)
        tab.buffer.end_user_action()

    def _set_text(self, tab, text):
        self._edit(tab, [(0, tab.buffer.get_char_count(), text)])

    def _lines(self, tab):
        """(first, last) line numbers of the cursor or selection."""
        bounds = tab.buffer.get_selection_bounds()
        if not bounds:
            line = tab.buffer.get_iter_at_mark(
                tab.buffer.get_insert()).get_line()
            return line, line
        start, end = bounds
        last = end.get_line()
        if last > start.get_line() and end.starts_line():
            last -= 1
        return start.get_line(), last

    def _replace_lines(self, tab, first, last, lines):
        start = tab.buffer.get_iter_at_line(first)
        end = tab.buffer.get_iter_at_line(last)
        if not end.ends_line():
            end.forward_to_line_end()
        offset = start.get_offset()
        text = '\n'.join(lines)
        self._edit(tab, [(offset, end.get_offset(), text)])
        tab.buffer.select_range(
            tab.buffer.get_iter_at_offset(offset + len(text)),
            tab.buffer.get_iter_at_offset(offset))

    def _on_lines(self, change):
        tab = self.tab()
        if not tab or tab.readonly:
            return
        first, last = self._lines(tab)
        lines = tab.view.text().split('\n')[first:last + 1]
        self._replace_lines(tab, first, last, change(tab, lines))

    def comment(self):
        self._on_lines(lambda tab, lines: textfile.toggle_comment(
            lines, textfile.comment_mark(tab.name)))

    def indent(self):
        self._on_lines(lambda tab, lines: textfile.indent(
            lines, ' ' * tab.view.tab_width if tab.view.spaces else '\t'))

    def unindent(self):
        self._on_lines(lambda tab, lines: textfile.unindent(
            lines, tab.view.tab_width))

    def duplicate(self):
        self._on_lines(lambda tab, lines: lines + lines)

    def delete_lines(self):
        tab = self.tab()
        if not tab or tab.readonly:
            return
        first, last = self._lines(tab)
        start = tab.buffer.get_iter_at_line(first)
        if last + 1 < tab.buffer.get_line_count():
            end = tab.buffer.get_iter_at_line(last + 1)
        else:
            end = tab.buffer.get_end_iter()
            start.backward_char()
        self._edit(tab, [(start.get_offset(), end.get_offset(), '')])

    def move_lines(self, step):
        tab = self.tab()
        if not tab or tab.readonly:
            return
        first, last = self._lines(tab)
        lines = tab.view.text().split('\n')
        low, high = min(first, first + step), max(last, last + step)
        if low < 0 or high >= len(lines):
            return
        block = lines[first:last + 1]
        other = lines[first - 1] if step < 0 else lines[last + 1]
        self._replace_lines(tab, low, high, block + [other] if step < 0
                            else [other] + block)
        start = tab.buffer.get_iter_at_line(first + step)
        end = tab.buffer.get_iter_at_line(last + step)
        if not end.ends_line():
            end.forward_to_line_end()
        tab.buffer.select_range(end, start)

    def case(self, change):
        tab = self.tab()
        bounds = tab and not tab.readonly and tab.buffer.get_selection_bounds()
        if bounds:
            start, end = [i.get_offset() for i in bounds]
            self._edit(tab, [(start, end, change(
                tab.buffer.get_text(*bounds, True)))])

    def go_to_line(self):
        tab = self.tab()
        typed = tab and files_dialogs.prompt(
            self, tr('ed_goto'), tr('ed_line'), '', tr('ed_goto'))
        if typed and typed.strip().isdigit():
            line = min(max(int(typed), 1), tab.buffer.get_line_count()) - 1
            tab.buffer.place_cursor(tab.buffer.get_iter_at_line(line))
            self._scroll(tab)
            tab.view.widget.grab_focus()

    # Find and replace -------------------------------------------------------

    def _toggle_find(self):
        if self.find_bar.get_visible() and self.replace_row.get_visible():
            self.show_find(False)
        else:
            self.show_find(True, replace=True)

    def _query_key(self, _entry, event):
        enter = event.keyval in (Gdk.KEY_Return, Gdk.KEY_KP_Enter,
                                 Gdk.KEY_ISO_Enter)
        if enter and event.state & Gdk.ModifierType.SHIFT_MASK:
            self.step(-1)
            return True
        return False

    def show_find(self, shown, replace=None):
        tab = self.tab()
        if replace is not None:
            self.replace_toggle.set_active(replace)
        self.find_bar.set_visible(shown)
        if not tab:
            return
        if not shown:
            tab.buffer.remove_tag(tab.tag, *tab.buffer.get_bounds())
            tab.view.widget.grab_focus()
            return
        bounds = tab.buffer.get_selection_bounds()
        if bounds and bounds[0].get_line() == bounds[1].get_line():
            self.query.set_text(tab.buffer.get_text(*bounds, True))
        self.query.grab_focus()
        self.search()

    def _later(self):
        if self.pending_search:
            GLib.source_remove(self.pending_search)

        def now():
            self.pending_search = None
            self.search()
            return False

        self.pending_search = GLib.timeout_add(250, now)

    def _find(self, tab, then, **extra):
        """then(matches), or the reason is shown. A regular expression runs
        away from the window, and is dropped if the text changed meanwhile."""
        if self.pending_search:  # it would drop this one
            GLib.source_remove(self.pending_search)
            self.pending_search = None
        flags = {k: c.get_active() for k, c in self.flags.items()}
        text, query = tab.view.text(), self.query.get_text()
        self.generation += 1
        generation = self.generation
        self.searching = False

        def run():
            try:
                return search.find(text, query, **flags, **extra), ''
            except search.TooSlow:
                return None, tr('ed_regex_slow')
            except ValueError as ex:
                return None, tr('ed_bad_regex', error=str(ex))

        def done(result):
            if generation != self.generation or tab not in self.tabs:
                return False
            self.searching = False
            found, problem = result
            if tab.view.text() != text:
                return False
            if found is None:
                self.count.set_text(problem)
            else:
                then(found)
            return False

        if not (flags['regex'] and query):
            done(run())
            return
        self.searching = True
        threading.Thread(target=lambda: GLib.idle_add(done, run()),
                         daemon=True).start()

    def _search_key(self, tab):
        return (tab, tab.view.text(), self.query.get_text(),
                tuple(c.get_active() for c in self.flags.values()))

    def search(self, then=None):
        tab = self.tab()
        if not tab:
            return
        tab.buffer.remove_tag(tab.tag, *tab.buffer.get_bounds())
        self.matches, self.searched = [], None

        def show(found):
            self.matches, self.searched = found, self._search_key(tab)
            for start, end, _new in found:
                tab.buffer.apply_tag(
                    tab.tag, tab.buffer.get_iter_at_offset(start),
                    tab.buffer.get_iter_at_offset(end))
            self._count(tab)
            if then:
                then()

        self._find(tab, show)

    def _count(self, tab):
        if not self.query.get_text():
            self.count.set_text('')
            return
        if not self.matches:
            self.count.set_text(tr('ed_no_matches'))
            return
        selected = tuple(i.get_offset()
                         for i in tab.buffer.get_selection_bounds())
        current = next((n for n, m in enumerate(self.matches, 1)
                        if m[:2] == selected), 0)
        total = len(self.matches)
        self.count.set_text(tr(
            'ed_matches', current=current or '–',
            count='%d+' % total if total >= search.LIMIT else total))

    def step(self, direction):
        """Select the next (1) or previous (-1) match, going round."""
        tab = self.tab()
        if not tab:
            return
        if self.searched != self._search_key(tab):
            self.search(lambda: self._step(tab, direction))
        else:
            self._step(tab, direction)

    def _step(self, tab, direction):
        if not self.matches:
            return
        bounds = tab.buffer.get_selection_bounds()
        cursor = tab.buffer.get_property('cursor-position')
        low, high = [i.get_offset() for i in bounds] if bounds \
            else (cursor, cursor)
        if direction > 0:
            match = next((m for m in self.matches if m[0] >= high),
                         self.matches[0])
        else:
            match = next((m for m in reversed(self.matches) if m[1] <= low),
                         self.matches[-1])
        tab.buffer.select_range(tab.buffer.get_iter_at_offset(match[1]),
                                tab.buffer.get_iter_at_offset(match[0]))
        self._scroll(tab)
        self._count(tab)

    def replace(self):
        tab = self.tab()
        if not tab or tab.readonly:
            return

        # Read now: the search of an expression ends later, and the selection
        # may be gone by then
        selected = tuple(i.get_offset()
                         for i in tab.buffer.get_selection_bounds())

        def apply(found):
            match = next((m for m in found if m[:2] == selected), None)
            if match:
                self._edit(tab, [match])
                tab.buffer.place_cursor(tab.buffer.get_iter_at_offset(
                    match[0] + len(match[2])))
            self.step(1)

        self._find(tab, apply, replacement=self.replacement.get_text(),
                   limit=0)

    def replace_all(self):
        tab = self.tab()
        if not tab or tab.readonly:
            return

        def apply(found):
            if len(found) > BULK:  # one by one takes too long
                text, parts, last = tab.view.text(), [], 0
                for start, end, new in found:
                    parts += [text[last:start], new]
                    last = end
                self._set_text(tab, ''.join(parts) + text[last:])
            elif found:
                self._edit(tab, found)
            if found:
                self.search()

        # An expression may match an empty place, such as "^"
        self._find(tab, apply, replacement=self.replacement.get_text(),
                   limit=0, empty=self.flags['regex'].get_active())

    # Server -----------------------------------------------------------------

    def _say(self, tab, text):
        tab.message = text
        if tab is self.tab():
            self._show_said(tab)

    def _show_said(self, tab):
        self.message.set_text(tab.message)
        self.message.set_tooltip_text(tab.message or None)

    def _content(self, tab, change=True):
        """(text, bytes) to be saved, or None with the reason shown. change:
        what is removed on save is removed from the tab too."""
        text = tab.view.text()
        if self.values['edit_trim']:
            trimmed = textfile.trim(text)
            if trimmed != text and not change:
                text = trimmed
            elif trimmed != text:
                line = tab.buffer.get_iter_at_mark(
                    tab.buffer.get_insert()).get_line()
                self._set_text(tab, trimmed)
                tab.buffer.place_cursor(tab.buffer.get_iter_at_line(line))
                text = trimmed
        try:
            return text, textfile.encode(text, tab.form)
        except UnicodeError:
            show_error(self, tr('files_failed'), tr('ed_encoding_error'))
            return None

    def save(self, tab=None, then=None):
        """Send the text to where it came from; ask if that changed."""
        tab = tab or self.tab()
        if not tab or tab.readonly:
            return
        if tab.saving:  # once more when this one ends
            tab.again = then or tab.again or True
            self._say(tab, tr('ed_save_queued'))
            return
        tab.again = None
        found = self._content(tab)
        if found is None:
            return
        text, data = found
        if len(data) > MAX_SIZE:  # it could not be opened again
            message = tr('ed_not_saved', error=tr('files_edit_large'))
            self._say(tab, message)
            show_error(self, tr('files_failed'), message)
            return
        tab.connection = files_jobs.live(tab.connection)
        tab.saving = True
        self._say(tab, tr('ed_saving'))
        jobs = files_jobs.of(self.owner)

        def current(channel):
            target = channel.target(tab.path)
            if channel.stat(target, follow=False) is None:
                return target, None
            return target, _fetch(channel, target)

        def failed(error):
            tab.saving = False
            self.progress.hide()
            if not pipes.cancelled(error):
                log.error('editor_save', error)
            message = tr('ed_not_saved',
                         error=names.shown(str(error))[:300])
            if not link.usable(tab.connection):
                message += '\n\n' + tr('ed_reconnect')
            self._say(tab, message)
            show_error(self, tr('files_failed'), message)

        def upload(channel, job, uncopied):
            position = [0]
            job.total_bytes, job.total_files = len(data), 1
            job.file(names.shown(tab.name))

            def read(count):
                chunk = data[position[0]:position[0] + count]
                position[0] += len(chunk)
                return chunk

            def sent(count):
                job.add(count)
                GLib.idle_add(show, min(1.0, job.bytes / (len(data) or 1)))

            channel.replace(tab.target, read, sent, tab.mode, uncopied)

        def show(fraction):
            if tab.saving:
                self.progress.show()
                self.progress.set_fraction(fraction)
            return False

        def start(uncopied=False):
            job = fileops.Job()
            jobs.quick(tab.connection,
                       lambda channel: upload(channel, job, uncopied), sent,
                       save=True)

        def sent(_value, error):
            if isinstance(error, shellfs.NoBackup) and error.ask:
                self.progress.hide()
                if files_dialogs.write_uncopied(self, tab.where):
                    start(True)
                else:
                    tab.saving = False
                    self._say(tab, str(error))
                return
            if error is not None:
                failed(error)
                return
            tab.saving = False
            self.progress.hide()
            tab.data, tab.digest, tab.original = data, _digest(data), text
            if tab in self.tabs:
                if tab.view.text() == text:
                    tab.buffer.set_modified(False)
                    tab.forget()
                else:  # typed meanwhile: its copy is based on the new text
                    tab.buffer.set_modified(True)
                    tab.kept = None
                    tab.keep()
            self._say(tab, tr('ed_saved'))
            log.write('files', op='editor_save', result='ok')
            if self.on_saved:
                self.on_saved(tab.path)
            again, tab.again = tab.again, None
            if again and tab in self.tabs and tab.view.text() != text:
                self.save(tab, again if callable(again) else then)
                return
            for after in (then, again):
                if callable(after):
                    after()
                    break

        def compared(value, error):
            if error is not None:
                failed(error)
                return
            target, there = value
            if target != tab.target:  # never followed somewhere else unasked
                if files_dialogs.ask(
                        self, tr('files_edit_changed'), tr(
                            'ed_link_moved', old=names.shown(tab.target),
                            new=names.shown(target)),
                        ((tr('ed_overwrite'), OVERWRITE),)) != OVERWRITE:
                    tab.saving = False
                    self._say(tab, '')
                    return
                tab.target = target
                self.retitle()
            if there == data:  # it has exactly this text already
                sent(None, None)
                return
            if there is None or _digest(there) != tab.digest:
                detail = tab.where + '\n\n' + tr('ed_conflict_detail')
                try:
                    theirs = textfile.decode(there or b'')[0]
                except (textfile.Binary, UnicodeError):
                    theirs = ''  # cannot be shown: say so
                    detail += '\n\n' + tr('files_edit_binary')
                answer = show_diff(
                    self, tr('files_edit_changed'), detail,
                    differences(theirs, text, tr('diff_server'),
                                tr('diff_yours')),
                    ((tr('ed_reload'), RELOAD),
                     (tr('ed_overwrite'), OVERWRITE)), OVERWRITE)
                if answer != OVERWRITE:
                    tab.saving = False
                    self._say(tab, '')
                    if answer == RELOAD:
                        self._load(tab, there)
                    return
            start()

        jobs.quick(tab.connection, current, compared, save=True)

    def _load(self, tab, data, encoding=None):
        """Show these bytes of the server; the old text can be undone back."""
        if data is None:
            show_error(self, tr('files_failed'), tr('files_gone'))
            return
        try:
            text, form = textfile.decode(data, encoding)
        except (textfile.Binary, UnicodeError):
            show_error(self, tr('files_failed'), tr('ed_cannot_decode'))
            return
        if textfile.longest_line(text) > textfile.MAX_LINE:
            show_error(self, tr('files_failed'), tr('ed_long_line'))
            return
        if not editor_view.holds(text):
            show_error(self, tr('files_failed'), tr('files_edit_binary'))
            return
        tab.guessed = encoding is None and form.encoding == 'latin-1'
        if text.count('\n') >= textfile.MAX_LINES:
            show_error(self, tr('files_failed'), tr('ed_many_lines'))
            return
        self._set_text(tab, text)
        tab.hidden = textfile.hidden(text)
        tab.data, tab.digest = data, _digest(data)
        tab.original, tab.form = text, form
        tab.buffer.set_modified(False)
        tab.forget()
        self.status()

    def _may_lose(self, tab):
        return not tab.modified() or files_dialogs.ask(
            self, tr('ed_reload_lose'), tab.where,
            ((tr('ed_reload'), RELOAD),)) == RELOAD

    def reload(self):
        tab = self.tab()
        if not tab or tab.saving or not self._may_lose(tab):
            return

        tab.connection = files_jobs.live(tab.connection)

        def fetch(channel):
            target = channel.target(tab.path)
            return target, _fetch(channel, target)

        def done(value, error):
            if error is not None:
                if not pipes.cancelled(error):
                    show_error(self, tr('files_failed'),
                               names.shown(str(error))[:300])
            elif tab in self.tabs:
                tab.target, data = value
                self.retitle()
                self._load(tab, data)

        files_jobs.of(self.owner).quick(tab.connection, fetch, done)

    def reopen(self, encoding):
        tab = self.tab()
        if tab and self._may_lose(tab):
            self._load(tab, tab.data, encoding)

    def changes(self):
        tab = self.tab()
        if tab:
            show_diff(self, tr('ed_changes'), tab.where, differences(
                tab.original, tab.view.text(), tr('diff_server'),
                tr('diff_yours')), ())

    def save_copy(self):
        tab = self.tab()
        found = tab and self._content(tab, change=False)
        if not found:
            return
        chooser = Gtk.FileChooserNative(
            title=tr('ed_copy'), transient_for=self,
            action=Gtk.FileChooserAction.SAVE)
        if names.safe(tab.name):
            chooser.set_current_name(tab.name)
        chooser.set_do_overwrite_confirmation(True)
        path = (chooser.get_filename()
                if chooser.run() == Gtk.ResponseType.ACCEPT else None)
        chooser.destroy()
        if not path:
            return
        temporary = None
        try:  # what was there stays whole until the new one is ready
            try:
                mode = stat.S_IMODE(os.stat(path).st_mode)
            except FileNotFoundError:
                mask = os.umask(0o077)  # only read: put back at once
                os.umask(mask)
                mode = 0o666 & ~mask
            descriptor, temporary = tempfile.mkstemp(
                dir=os.path.dirname(path), prefix='.ssh-sidebar-')
            with os.fdopen(descriptor, 'wb') as handle:
                os.fchmod(descriptor, mode)
                handle.write(found[1])
            os.replace(temporary, path)
        except OSError as ex:
            if temporary and os.path.exists(temporary):
                os.unlink(temporary)
            show_error(self, tr('files_failed'), str(ex))

    # Keyboard ---------------------------------------------------------------

    def _key(self, _window, event):
        key = Gdk.keyval_name(Gdk.keyval_to_lower(event.keyval))
        control = event.state & Gdk.ModifierType.CONTROL_MASK
        shift = event.state & Gdk.ModifierType.SHIFT_MASK
        alt = event.state & Gdk.ModifierType.MOD1_MASK
        tab = self.tab()
        # What changes the text is not for the fields of find and replace
        in_text = bool(tab) and self.get_focus() is tab.view.widget
        action = None
        if control:
            action = {
                ('s', False): self.save,
                ('f', False): lambda: self.show_find(True, replace=False),
                ('h', False): lambda: self.show_find(True, replace=True),
                ('g', False): lambda: self.step(1),
                ('g', True): lambda: self.step(-1),
                ('l', False): self.go_to_line,
                ('z', False): lambda: self.history('undo'),
                ('z', True): lambda: self.history('redo'),
                ('w', False): lambda: tab and self.close_tab(tab),
                ('d', False): self.duplicate,
                ('d', True): self.changes,
                ('k', True): self.delete_lines,
                ('u', False): lambda: self.case(str.upper),
                ('u', True): lambda: self.case(str.lower),
                ('slash', False): self.comment,
                ('plus', False): lambda: self.set_zoom(1),
                ('plus', True): lambda: self.set_zoom(1),
                ('equal', False): lambda: self.set_zoom(1),
                ('kp_add', False): lambda: self.set_zoom(1),
                ('minus', False): lambda: self.set_zoom(-1),
                ('kp_subtract', False): lambda: self.set_zoom(-1),
                ('0', False): lambda: self.set_zoom(0),
            }.get(((key or '').lower(), bool(shift)))
            if key in ('plus', 'slash'):  # shifted on some keyboards
                action = action or (self.comment if key == 'slash' else None)
            if (key or '').lower() in ('z', 'd', 'k', 'u', 'slash') \
                    and not in_text \
                    and not (key.lower() == 'd' and shift):  # only shows
                action = None
        elif alt and key in ('up', 'Up', 'down', 'Down') and in_text:
            action = functools.partial(
                self.move_lines, -1 if key.lower() == 'up' else 1)
        elif key in ('escape', 'Escape') and self.find_bar.get_visible():
            action = functools.partial(self.show_find, False)
        elif key in ('f3', 'F3'):
            action = functools.partial(self.step, -1 if shift else 1)
        elif key == 'f5' or key == 'F5':
            action = self.reload
        elif in_text and not tab.readonly:
            if key in ('iso_left_tab', 'ISO_Left_Tab'):
                action = self.unindent
            elif key in ('tab', 'Tab') \
                    and tab.buffer.get_selection_bounds():
                action = self.indent
            elif key in ('return', 'Return') and not tab.view.source:
                action = functools.partial(self._newline, tab)
        if action is None:
            return False
        action()
        return True

    def _newline(self, tab):
        """Auto indent, where GtkSourceView is missing."""
        start = tab.buffer.get_iter_at_mark(tab.buffer.get_insert())
        start.set_line_offset(0)
        line = tab.buffer.get_text(
            start, tab.buffer.get_iter_at_mark(tab.buffer.get_insert()), True)
        lead = line[:len(line) - len(line.lstrip(' \t'))]
        tab.buffer.begin_user_action()
        tab.buffer.delete_selection(True, True)
        tab.buffer.insert_at_cursor('\n' + lead)
        tab.buffer.end_user_action()
        self._scroll(tab)


def of(window):
    found = getattr(window, '_ssh_editor', None)
    if found is None or found.dead:
        window._ssh_editor = Editor(window)
    return window._ssh_editor
