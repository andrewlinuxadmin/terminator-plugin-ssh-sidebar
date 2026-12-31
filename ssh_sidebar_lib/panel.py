"""The sidebar's session list and the actions on it."""

import os

from gi.repository import Gdk, GLib, Gtk

from terminatorlib.terminator import Terminator
from terminatorlib.util import err, get_config_dir

from ssh_sidebar_lib import command, folders, icons, menus, settings, store
from ssh_sidebar_lib import tree, vault
from ssh_sidebar_lib.dialog import SessionDialog, show_error
from ssh_sidebar_lib.i18n import tr


def data_file():
    return os.path.join(get_config_dir(), 'ssh_servers.json')


def refresh_all():
    for window in Terminator().windows:
        panel = getattr(window, '_ssh_panel', None)
        if panel:
            panel.refresh()


# Connection ----------------------------------------------------------------

def _current_terminal(window):
    visible = list(window.get_visible_terminals())
    last = Terminator().last_focused_term
    return last if last in visible else visible[0]


def _type_when_ready(terminal, line):
    """Type the line once the new shell shows its prompt."""
    state = {}

    def send(*_args):
        if 'done' not in state:
            state['done'] = True
            terminal.vte.disconnect(state['signal'])
            GLib.source_remove(state['timer'])
            GLib.timeout_add(150, type_line)

    def type_line():
        terminal.vte.feed_child(line.encode())
        return False

    state['signal'] = terminal.vte.connect('contents-changed', send)
    state['timer'] = GLib.timeout_add(2000, send)


def _name_tab(window, name):
    notebook = window.get_child()
    if isinstance(notebook, Gtk.Notebook):
        page = notebook.get_nth_page(notebook.get_current_page())
        notebook.get_tab_label(page).set_custom_label(name)


def groups():
    """{group name: its terminals}, for the groups that have any."""
    found = {}
    for terminal in Terminator().terminals:
        if terminal.group:
            found.setdefault(terminal.group, []).append(terminal)
    return dict(sorted(found.items(), key=lambda item: item[0].lower()))


def connect_group(session, name):
    """Open the session in every terminal of the group."""
    line = command.shell_line(session, data_file()) + '\n'
    # feed_child reaches only its own terminal, whatever is being broadcast
    for terminal in groups().get(name, []):
        terminal.vte.feed_child(line.encode())


def connect(window, session, mode):
    """mode: 'tab', 'right' (side by side), 'below' or 'here'."""
    line = command.shell_line(session, data_file()) + '\n'
    terminal = _current_terminal(window)
    if mode == 'here':
        terminal.vte.feed_child(line.encode())
        terminal.grab_focus()
        return
    before = set(Terminator().terminals)
    if mode == 'tab':
        window.tab_new(terminal)
    else:
        terminal.get_parent().split_axis(terminal, mode == 'below')
    created = [t for t in Terminator().terminals if t not in before]
    if not created:
        err('SSHSidebar: could not open a new terminal')
        return
    if mode == 'tab':
        _name_tab(window, session['name'])
    _type_when_ready(created[0], line)
    created[0].grab_focus()


# Panel ---------------------------------------------------------------------

class SessionPanel(Gtk.Box):
    def __init__(self, window):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        self.window = window

        self.search = Gtk.Entry(placeholder_text=tr('search'))
        self.search.set_icon_from_gicon(Gtk.EntryIconPosition.PRIMARY,
                                        icons.gicon('search'))
        self.search.connect('changed', self._on_search)
        self.search.connect('activate', self._connect_first)
        self.search.connect('icon-press', self._clear_search)
        self.search.connect('key-press-event', self._on_search_key)
        top = Gtk.Box(spacing=4)
        top.pack_start(self.search, True, True, 0)
        self.search.set_width_chars(8)
        self.expand_button = self._button(
            top, 'expand-all', tr('expand_all'),
            lambda: self._set_all_collapsed(False), expand=False)
        self.collapse_button = self._button(
            top, 'collapse-all', tr('collapse_all'),
            lambda: self._set_all_collapsed(True), expand=False)
        self.pack_start(top, False, False, 0)

        self.list = Gtk.ListBox(activate_on_single_click=False)
        self.list.connect('row-activated', self._on_activated)
        tree.accept_drops(self.list, self.move_session)
        self.list.connect('row-selected', self._update_buttons)
        self.list.connect('button-press-event', self._on_button_press)
        self.list.connect('popup-menu', self._on_popup_key)
        self.empty = Gtk.Label()
        self.empty.set_line_wrap(True)
        self.empty.show()
        self.list.set_placeholder(self.empty)

        scroll = Gtk.ScrolledWindow()
        scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        # A bar always in sight when the list does not fit, not the thin one
        # that only appears under the pointer
        scroll.set_overlay_scrolling(False)
        self.scroll = scroll
        scroll.add(self.list)
        self.pack_start(scroll, True, True, 0)

        self.warning = Gtk.Label(xalign=0, no_show_all=True)
        self.warning.set_line_wrap(True)
        self.pack_start(self.warning, False, False, 0)

        bar = Gtk.Box(spacing=4)
        self._button(bar, 'add', tr('new_tooltip'),
                     self.add_session)
        self._button(bar, 'folder-new', tr('new_folder'), self.add_folder)
        self.edit_button = self._button(
            bar, 'edit', tr('edit_tooltip'),
            self._edit_selected)
        self.remove_button = self._button(
            bar, 'trash', tr('remove_tooltip'),
            self._remove_selected)
        self.connect_button = self._button(
            bar, 'connect', tr('connect_tooltip'),
            lambda: self._connect(self.list.get_selected_row(), 'tab'))
        self.pack_start(bar, False, False, 0)
        self.refresh()

    def _button(self, bar, icon, tooltip, action, expand=True):
        button = icons.button(icon)
        button.set_tooltip_text(tooltip)
        button.connect('clicked', lambda _button: action())
        bar.pack_start(button, expand, expand, 0)
        return button

    def _load(self):
        """The sessions in the file, or None if it cannot be read."""
        try:
            return store.load(data_file())
        except (OSError, ValueError) as ex:
            err('SSHSidebar: %s' % ex)
            return None

    def refresh(self):
        selected = self._selection()
        for row in self.list.get_children():
            row.destroy()
        sessions = self._load()
        self._show_problems()
        searching = self.search.get_text().strip()
        self.empty.set_text(tr(
            'read_error' if sessions is None
            else 'no_matches' if searching else 'no_sessions'))
        listed = folders.load(data_file(), sessions or [])
        for kind, item, flag in tree.rows(sessions or [], listed, searching):
            if kind == 'folder':
                row = tree.folder_row(item, flag, self.toggle_folder)
            else:
                row = tree.session_row(item, flag)
            self.list.add(row)
            if selected and self._key(row) == selected:
                self.list.select_row(row)
        self.list.show_all()
        self._update_buttons()
        self._update_folder_buttons(listed, searching)

    def _single_folder(self):
        return settings.load(os.path.dirname(data_file()))['single_folder']

    def _update_folder_buttons(self, listed, searching):
        """Only with folders; a search opens them all by itself."""
        for button in (self.expand_button, self.collapse_button):
            button.set_visible(bool(listed))
            button.set_no_show_all(not listed)
        usable = not searching
        self.collapse_button.set_sensitive(usable)
        self.expand_button.set_sensitive(usable and not self._single_folder())

    def _show_problems(self):
        """Say what in the file is being ignored."""
        try:
            _sessions, ignored, damaged = store.read_file(data_file())
        except OSError:
            ignored, damaged = [], False  # already reported in the list
        problems = [tr('damaged_file')] if damaged else []
        if ignored:
            problems.append(tr('ignored_entries', count=len(ignored)))
        self.warning.set_text('\n'.join(problems))
        self.warning.set_visible(bool(problems))

    @staticmethod
    def _key(row):
        """What identifies a row when the list is rebuilt."""
        return row.session_id or ('folder', store.name_key(row.folder))

    def _selection(self):
        row = self.list.get_selected_row()
        return self._key(row) if row else None

    def _selected_id(self):
        row = self.list.get_selected_row()
        return row.session_id if row else None

    def _selected_folder(self):
        """The name, if a folder is selected."""
        row = self.list.get_selected_row()
        return row.folder if row and not row.session_id else None

    def _update_buttons(self, *_args):
        if not hasattr(self, 'connect_button'):
            return
        selected = self.list.get_selected_row() is not None
        for button in (self.edit_button, self.remove_button):
            button.set_sensitive(selected)
        self.connect_button.set_sensitive(self._selected_id() is not None)

    # Search ----------------------------------------------------------------

    def _on_search(self, entry):
        clear = icons.gicon('close') if entry.get_text() else None
        entry.set_icon_from_gicon(Gtk.EntryIconPosition.SECONDARY, clear)
        self.refresh()

    def _clear_search(self, entry, position, *_args):
        if position == Gtk.EntryIconPosition.SECONDARY:
            entry.set_text('')

    def _on_search_key(self, entry, event):
        if event.keyval != Gdk.KEY_Escape or not entry.get_text():
            return False
        entry.set_text('')
        return True

    def _connect_first(self, entry):
        """Enter in the search connects to the first session found."""
        if entry.get_text().strip():
            for row in self.list.get_children():
                if row.session_id:
                    self._connect(row, 'tab')
                    return

    # Folders ---------------------------------------------------------------

    def _on_activated(self, _list, row):
        if row.session_id:
            self._connect(row, 'tab')
        elif row.folder:
            self.toggle_folder(row.folder)

    def _change(self, action, *args):
        """Run a change of the files; True if it was done."""
        try:
            done = action(data_file(), *args)
        except (OSError, ValueError) as ex:
            show_error(self.window, tr('save_failed'), str(ex))
            return False
        refresh_all()
        return done

    def toggle_folder(self, name):
        sessions = self._load() or []
        folder = next((f for f in folders.load(data_file(), sessions)
                       if f['name'] == name), None)
        if not folder or self.search.get_text().strip():
            return
        if folder['collapsed'] and self._single_folder():
            self._change(folders.set_all_collapsed, True, name)
        else:
            self._change(folders.set_collapsed, name, not folder['collapsed'])

    def _set_all_collapsed(self, collapsed):
        self._change(folders.set_all_collapsed, collapsed)

    def move_session(self, session_id, name):
        self._change(folders.move, session_id, name)

    def _ask_name(self, title, name=''):
        dialog = Gtk.Dialog(title=title, transient_for=self.window,
                            modal=True)
        dialog.add_buttons(tr('cancel'), Gtk.ResponseType.CANCEL,
                           tr('save'), Gtk.ResponseType.OK)
        dialog.set_default_response(Gtk.ResponseType.OK)
        entry = Gtk.Entry(text=name, activates_default=True,
                          placeholder_text=tr('folder_name'))
        area = dialog.get_content_area()
        area.set_border_width(8)
        area.add(entry)
        entry.show()
        response = dialog.run()
        value = entry.get_text().strip()
        dialog.destroy()
        return value if response == Gtk.ResponseType.OK else None

    def _refuse_name(self, name):
        if name:
            show_error(self.window, tr('folder'),
                       tr('v_folder_exists', name=name))

    def add_folder(self):
        """The name of the folder created, or None."""
        name = self._ask_name(tr('new_folder'))
        if name is None:
            return None
        if self._change(folders.create, name):
            if self._single_folder():  # the new folder is the open one
                self._change(folders.set_all_collapsed, True, name)
            return name
        self._refuse_name(name)
        return None

    def rename_folder(self, name):
        new_name = self._ask_name(tr('rename_folder'), name)
        if new_name is not None and not self._change(folders.rename, name,
                                                     new_name):
            self._refuse_name(new_name)

    def delete_folder(self, name):
        dialog = Gtk.MessageDialog(
            transient_for=self.window, modal=True,
            message_type=Gtk.MessageType.QUESTION,
            text=tr('delete_folder_question', name=name))
        dialog.format_secondary_text(tr('delete_folder_detail'))
        dialog.add_buttons(tr('cancel'), Gtk.ResponseType.CANCEL,
                           tr('remove'), Gtk.ResponseType.OK)
        response = dialog.run()
        dialog.destroy()
        if response == Gtk.ResponseType.OK:
            self._change(folders.delete, name)

    def _move_to_new_folder(self, session_id):
        name = self.add_folder()
        if name:
            self.move_session(session_id, name)

    # Actions ---------------------------------------------------------------

    def _edit_selected(self):
        folder = self._selected_folder()
        if folder:
            self.rename_folder(folder)
        else:
            self.edit_session(self._selected_id())

    def _remove_selected(self):
        folder = self._selected_folder()
        if folder:
            self.delete_folder(folder)
        else:
            self.remove_session(self._selected_id())

    def _session(self, session_id):
        return store.find(self._load() or [], session_id)

    def _connect(self, row, mode):
        session = row and self._session(row.session_id)
        if not session:
            return
        self._try(connect, self.window, session, mode)

    def _connect_group(self, row, name):
        session = self._session(row.session_id)
        if session:
            self._try(connect_group, session, name)

    def _try(self, action, *args):
        try:
            action(*args)
        except ValueError as ex:  # e.g. unclosed quotes in extra_args
            show_error(self.window, tr('invalid_args_title'), str(ex))

    def _check_name(self, session):
        # Checked before any password is written to the keyring
        if store.name_taken(self._load() or [], session):
            return tr('v_duplicate', name=session['name'])
        return None

    def _save(self, session):
        sessions = store.load(data_file())  # ValueError: do not overwrite
        others = [s for s in sessions if s['id'] != session['id']]
        store.save(data_file(), others + [session])
        refresh_all()

    def _folder_names(self):
        sessions = self._load() or []
        return [f['name'] for f in folders.load(data_file(), sessions)]

    def add_session(self, folder=''):
        if self._load() is None:
            show_error(self.window, tr('invalid_file_title'),
                       tr('invalid_file_detail', path=data_file()))
            return
        session = dict(store.new_session(), folder=folder)
        SessionDialog(self.window, session, self._folder_names()).run(
            self._save, self._check_name)

    def edit_session(self, session_id):
        session = self._session(session_id)
        if session:
            SessionDialog(self.window, session, self._folder_names()).run(
                self._save, self._check_name)

    def remove_session(self, session_id):
        session = self._session(session_id)
        if not session:
            return
        dialog = Gtk.MessageDialog(
            transient_for=self.window, modal=True,
            message_type=Gtk.MessageType.QUESTION,
            text=tr('remove_question', name=session['name']))
        dialog.format_secondary_text(tr('remove_detail'))
        dialog.add_buttons(tr('cancel'), Gtk.ResponseType.CANCEL,
                           tr('remove'), Gtk.ResponseType.OK)
        response = dialog.run()
        dialog.destroy()
        if response != Gtk.ResponseType.OK:
            return
        try:
            for flag, kind in (('has_password', vault.PASSWORD),
                               ('has_passphrase', vault.PASSPHRASE)):
                if session[flag]:
                    vault.clear(session_id, kind)
        except Exception as ex:
            show_error(self.window, tr('password_kept_title'),
                       tr('password_kept_detail', error=ex))
            return
        try:
            sessions = store.load(data_file())
            store.save(data_file(),
                       [s for s in sessions if s['id'] != session_id])
        except (OSError, ValueError) as ex:
            show_error(self.window, tr('save_failed'), str(ex))
        refresh_all()

    # Context menu ----------------------------------------------------------

    def _group_menu(self, row):
        """The groups that exist right now."""
        entries = [
            ('%s (%d)' % (name, len(terminals)), 'group',
             lambda name=name: self._connect_group(row, name))
            for name, terminals in groups().items()]
        menu = menus.build(entries)
        if not entries:
            empty = Gtk.MenuItem(label=tr('no_groups'), sensitive=False)
            empty.show()
            menu.append(empty)
        return menu

    def _move_menu(self, row):
        current = store.name_key(row.folder)
        entries = [
            (name, 'folder',
             lambda name=name: self.move_session(row.session_id, name))
            for name in self._folder_names()
            if store.name_key(name) != current]
        if current:
            entries.append((tr('no_folder'), 'close',
                            lambda: self.move_session(row.session_id, '')))
        entries.append((tr('new_folder'), 'folder-new',
                        lambda: self._move_to_new_folder(row.session_id)))
        return menus.build(entries)

    def _folder_menu(self, row):
        menu = menus.build((
            (tr('menu_new_here'), 'add',
             lambda: self.add_session(row.folder)),
            (tr('rename_folder'), 'edit',
             lambda: self.rename_folder(row.folder)),
            (tr('delete_folder'), 'trash',
             lambda: self.delete_folder(row.folder)),
        ))
        menu.attach_to_widget(self.list, None)
        return menu

    def _menu(self, row):
        if not row.session_id:
            return self._folder_menu(row)
        menu = menus.build((
            (tr('menu_tab'), 'new-tab',
             lambda: self._connect(row, 'tab')),
            (tr('menu_right'),
             'split-right',
             lambda: self._connect(row, 'right')),
            (tr('menu_below'),
             'split-below',
             lambda: self._connect(row, 'below')),
            (tr('menu_here'), 'terminal',
             lambda: self._connect(row, 'here')),
            (tr('menu_group'), 'group', self._group_menu(row)),
            None,
            (tr('menu_move'), 'folder', self._move_menu(row)),
            (tr('menu_edit'), 'edit',
             lambda: self.edit_session(row.session_id)),
            (tr('menu_remove'), 'trash',
             lambda: self.remove_session(row.session_id)),
        ))
        menu.attach_to_widget(self.list, None)
        return menu

    def _row_of(self, event):
        """The row under the pointer.

        event.y counts from whatever was clicked: the list, or the handle of a
        session row, where it would point at the first rows.
        """
        widget = Gtk.get_event_widget(event)
        if widget is None or widget is self.list:
            return self.list.get_row_at_y(int(event.y))
        return widget.get_ancestor(Gtk.ListBoxRow)

    def _on_button_press(self, _list, event):
        if event.button != 3:
            return False
        row = self._row_of(event)
        if not row or not row.get_selectable():
            return False
        self.list.select_row(row)
        self._menu(row).popup_at_pointer(event)
        return True

    def _on_popup_key(self, _list):
        row = self.list.get_selected_row()
        if row:
            self._menu(row).popup_at_pointer(None)
        return True
