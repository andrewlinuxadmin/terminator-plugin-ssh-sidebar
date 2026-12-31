"""The sidebar's session list and the actions on it."""

import os

from gi.repository import GLib, Gtk, Pango

from terminatorlib.terminator import Terminator
from terminatorlib.util import err, get_config_dir

from ssh_sidebar_lib import command, store, vault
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

        self.list = Gtk.ListBox(activate_on_single_click=False)
        self.list.connect('row-activated',
                          lambda _list, row: self._connect(row, 'tab'))
        self.list.connect('row-selected', self._update_buttons)
        self.list.connect('button-press-event', self._on_button_press)
        self.list.connect('popup-menu', self._on_popup_key)
        self.empty = Gtk.Label()
        self.empty.set_line_wrap(True)
        self.empty.show()
        self.list.set_placeholder(self.empty)

        scroll = Gtk.ScrolledWindow()
        scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        scroll.add(self.list)
        self.pack_start(scroll, True, True, 0)

        self.warning = Gtk.Label(xalign=0, no_show_all=True)
        self.warning.set_line_wrap(True)
        self.pack_start(self.warning, False, False, 0)

        bar = Gtk.Box(spacing=4)
        self._button(bar, 'list-add-symbolic', tr('new_tooltip'),
                     self.add_session)
        self.edit_button = self._button(
            bar, 'document-edit-symbolic', tr('edit_tooltip'),
            lambda: self.edit_session(self._selected_id()))
        self.remove_button = self._button(
            bar, 'user-trash-symbolic', tr('remove_tooltip'),
            lambda: self.remove_session(self._selected_id()))
        self.connect_button = self._button(
            bar, 'network-server-symbolic', tr('connect_tooltip'),
            lambda: self._connect(self.list.get_selected_row(), 'tab'))
        self.pack_start(bar, False, False, 0)
        self.refresh()

    def _button(self, bar, icon, tooltip, action):
        button = Gtk.Button.new_from_icon_name(icon, Gtk.IconSize.BUTTON)
        button.set_tooltip_text(tooltip)
        button.connect('clicked', lambda _button: action())
        bar.pack_start(button, True, True, 0)
        return button

    def _load(self):
        """The sessions in the file, or None if it cannot be read."""
        try:
            return store.load(data_file())
        except (OSError, ValueError) as ex:
            err('SSHSidebar: %s' % ex)
            return None

    def refresh(self):
        selected = self._selected_id()
        for row in self.list.get_children():
            row.destroy()
        sessions = self._load()
        self._show_problems()
        self.empty.set_text(
            tr('read_error' if sessions is None else 'no_sessions'))
        for session in sorted(sessions or [],
                              key=lambda s: s['name'].lower()):
            row = self._row(session)
            self.list.add(row)
            if session['id'] == selected:
                self.list.select_row(row)
        self.list.show_all()
        self._update_buttons()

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

    def _row(self, session):
        row = Gtk.ListBoxRow()
        row.session_id = session['id']
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        box.set_border_width(4)
        address = session['host']
        if session['user']:
            address = session['user'] + '@' + address
        if session['port']:
            address += ':' + session['port']
        for markup in ('<b>%s</b>' % GLib.markup_escape_text(session['name']),
                       '<small>%s</small>' % GLib.markup_escape_text(address)):
            label = Gtk.Label(xalign=0)
            label.set_markup(markup)
            label.set_ellipsize(Pango.EllipsizeMode.END)
            box.pack_start(label, False, False, 0)
        row.add(box)
        row.set_tooltip_text(address)
        return row

    def _selected_id(self):
        row = self.list.get_selected_row()
        return row.session_id if row else None

    def _update_buttons(self, *_args):
        if not hasattr(self, 'connect_button'):
            return
        selected = self.list.get_selected_row() is not None
        for button in (self.edit_button, self.remove_button,
                       self.connect_button):
            button.set_sensitive(selected)

    # Actions ---------------------------------------------------------------

    def _session(self, session_id):
        return store.find(self._load() or [], session_id)

    def _connect(self, row, mode):
        session = row and self._session(row.session_id)
        if not session:
            return
        try:
            connect(self.window, session, mode)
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

    def add_session(self):
        if self._load() is None:
            show_error(self.window, tr('invalid_file_title'),
                       tr('invalid_file_detail', path=data_file()))
            return
        SessionDialog(self.window, store.new_session()).run(
            self._save, self._check_name)

    def edit_session(self, session_id):
        session = self._session(session_id)
        if session:
            SessionDialog(self.window, session).run(self._save,
                                                    self._check_name)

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

    def _menu(self, row):
        menu = Gtk.Menu()
        entries = (
            (tr('menu_tab'), lambda: self._connect(row, 'tab')),
            (tr('menu_right'),
             lambda: self._connect(row, 'right')),
            (tr('menu_below'),
             lambda: self._connect(row, 'below')),
            (tr('menu_here'),
             lambda: self._connect(row, 'here')),
            None,
            (tr('menu_edit'), lambda: self.edit_session(row.session_id)),
            (tr('menu_remove'), lambda: self.remove_session(row.session_id)),
        )
        for entry in entries:
            if entry is None:
                menu.append(Gtk.SeparatorMenuItem())
                continue
            item = Gtk.MenuItem(label=entry[0])
            item.connect('activate', lambda _item, action=entry[1]: action())
            menu.append(item)
        menu.attach_to_widget(self.list, None)
        menu.show_all()
        return menu

    def _on_button_press(self, _list, event):
        if event.button != 3:
            return False
        row = self.list.get_row_at_y(int(event.y))
        if not row:
            return False
        self.list.select_row(row)
        self._menu(row).popup_at_pointer(event)
        return True

    def _on_popup_key(self, _list):
        row = self.list.get_selected_row()
        if row:
            self._menu(row).popup_at_pointer(None)
        return True
