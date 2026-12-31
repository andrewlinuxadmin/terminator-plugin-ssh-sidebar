"""Form to create and edit an SSH session."""

import shlex

from gi.repository import Gtk

from ssh_sidebar_lib import command, store, vault
from ssh_sidebar_lib.i18n import tr


def show_error(parent, title, detail):
    dialog = Gtk.MessageDialog(transient_for=parent, modal=True,
                               message_type=Gtk.MessageType.ERROR,
                               text=title)
    dialog.add_button(tr('close'), Gtk.ResponseType.CLOSE)
    dialog.format_secondary_text(detail)
    dialog.run()
    dialog.destroy()


class SessionDialog:
    def __init__(self, parent, session, folders=()):
        self.folders = list(folders)
        self.session = session
        self.widgets = {}
        self.labels = {}  # widget placed in a row -> its label
        self.dialog = Gtk.Dialog(
            title=tr('dlg_edit' if session['name'] else 'dlg_new'),
            transient_for=parent, modal=True)
        self.dialog.add_buttons(tr('cancel'), Gtk.ResponseType.CANCEL,
                                tr('save'), Gtk.ResponseType.OK)
        self.dialog.set_default_response(Gtk.ResponseType.OK)
        self.dialog.set_default_size(520, -1)

        tabs = Gtk.Notebook()
        self._connection_page(tabs)
        self._options_page(tabs)
        self._tunnels_page(tabs)
        self._advanced_page(tabs)

        self.preview = Gtk.Label(xalign=0, selectable=True)
        self.preview.set_line_wrap(True)
        self.preview.set_line_wrap_mode(2)  # wrap at any character
        self.preview.set_max_width_chars(60)

        self._add_help()

        area = self.dialog.get_content_area()
        area.set_spacing(8)
        area.set_border_width(8)
        area.pack_start(tabs, True, True, 0)
        area.pack_start(self.preview, False, False, 0)
        area.show_all()
        self._update_preview()

    def _add_help(self):
        """A tooltip on every field and on its label."""
        for key, widget in self.widgets.items():
            text = tr('help_' + ('forget' if key.startswith('forget_')
                                 else key))
            widget.set_tooltip_text(text)
            label = self.labels.get(widget) or self.labels.get(
                widget.get_parent())  # text areas sit in a scrolled window
            if label:
                label.set_tooltip_text(text)
        self.preview.set_tooltip_text(tr('help_preview'))

    # Building --------------------------------------------------------------

    def _page(self, tabs, title):
        grid = Gtk.Grid(row_spacing=6, column_spacing=10)
        grid.set_border_width(10)
        tabs.append_page(grid, Gtk.Label(label=title))
        return grid

    def _row(self, grid, label, widget, extra=None):
        row = len(grid.get_children())  # always below what is already there
        if label:
            self.labels[widget] = Gtk.Label(label=label, xalign=0)
            grid.attach(self.labels[widget], 0, row, 1, 1)
        widget.set_hexpand(True)
        grid.attach(widget, 1, row, 1 if extra else 2, 1)
        if extra:
            grid.attach(extra, 2, row, 1, 1)

    def _folder(self, grid):
        combo = Gtk.ComboBoxText(hexpand=True)
        combo.append('', tr('no_folder'))
        current = self.session['folder']
        names = list(self.folders)
        same = [n for n in names
                if store.name_key(n) == store.name_key(current)]
        if current and not same:
            names.append(current)
        for name in names:
            combo.append(name, name)
        combo.set_active_id(same[0] if same else current)
        self._row(grid, tr('folder'), combo)
        self.widgets['folder'] = combo

    def _entry(self, grid, key, label, placeholder='', extra=None):
        entry = Gtk.Entry(text=self.session[key],
                          placeholder_text=placeholder,
                          activates_default=True)
        entry.connect('changed', self._update_preview)
        self.widgets[key] = entry
        self._row(grid, label, entry, extra)
        return entry

    def _check(self, grid, key, label):
        check = Gtk.CheckButton(label=label, active=self.session[key])
        check.connect('toggled', self._update_preview)
        self.widgets[key] = check
        self._row(grid, '', check)

    def _secret(self, grid, key, flag, label):
        saved = self.session[flag]
        entry = Gtk.Entry(visibility=False, activates_default=True)
        entry.set_input_purpose(Gtk.InputPurpose.PASSWORD)
        entry.set_placeholder_text(
            tr('secret_saved_hint' if saved else 'secret_new_hint'))
        entry.connect('changed', self._update_preview)
        self.widgets[key] = entry
        self._row(grid, label, entry)
        if saved:
            forget = Gtk.CheckButton(label=tr('forget'))
            forget.connect('toggled', self._update_preview)
            self.widgets['forget_' + key] = forget
            self._row(grid, '', forget)

    def _connection_page(self, tabs):
        grid = self._page(tabs, tr('tab_connection'))
        self._entry(grid, 'name', tr('name'))
        self._folder(grid)
        self._entry(grid, 'host', tr('host'), tr('host_hint'))
        self._entry(grid, 'port', tr('port'), '22')
        self._entry(grid, 'user', tr('user'), tr('user_hint'))
        self._secret(grid, 'password', 'has_password', tr('password'))
        browse = Gtk.Button(label=tr('browse'))
        identity = self._entry(grid, 'identity', tr('identity'),
                               tr('identity_hint'), browse)
        browse.connect('clicked', self._choose_file, identity)
        browse.set_tooltip_text(tr('help_browse'))
        self._secret(grid, 'passphrase', 'has_passphrase', tr('passphrase'))
        self._description(grid)

    def _description(self, grid):
        view = Gtk.TextView(accepts_tab=False,
                            wrap_mode=Gtk.WrapMode.WORD_CHAR)
        view.get_buffer().set_text(self.session['description'])
        scroll = Gtk.ScrolledWindow(hexpand=True,
                                    shadow_type=Gtk.ShadowType.IN)
        scroll.set_min_content_height(80)
        scroll.add(view)
        self.widgets['description'] = view
        self._row(grid, tr('description'), scroll)

    def _options_page(self, tabs):
        grid = self._page(tabs, tr('tab_options'))
        combo = Gtk.ComboBoxText()
        combo.append('', tr('disabled'))
        combo.append('X', tr('x11_x'))
        combo.append('Y', tr('x11_y'))
        combo.set_active_id(self.session['x11'])
        combo.connect('changed', self._update_preview)
        self.widgets['x11'] = combo
        self._row(grid, tr('x11'), combo)
        self._check(grid, 'agent', tr('agent'))
        self._check(grid, 'compress', tr('compress'))
        self._check(grid, 'verbose', tr('verbose'))
        self._entry(grid, 'jump', tr('jump'), tr('jump_hint'))
        self._entry(grid, 'keepalive', tr('keepalive'),
                    'ServerAliveInterval')
        self._entry(grid, 'remote_command', tr('remote_command'),
                    tr('remote_command_hint'))
        self._entry(grid, 'after_command', tr('after_command'),
                    tr('after_command_hint'))

    def _tunnels_page(self, tabs):
        grid = self._page(tabs, tr('tab_tunnels'))
        self._entry(grid, 'local_forwards', tr('local_forward'),
                    '8080:localhost:80')
        self._entry(grid, 'remote_forwards', tr('remote_forward'),
                    '9000:localhost:3000')
        self._entry(grid, 'dynamic_forwards', tr('dynamic_forward'), '1080')
        self._row(grid, '', Gtk.Label(
            label=tr('tunnels_note'), xalign=0))

    def _advanced_page(self, tabs):
        grid = self._page(tabs, tr('tab_advanced'))
        view = Gtk.TextView(monospace=True, accepts_tab=False)
        view.get_buffer().set_text('\n'.join(self.session['options']))
        view.get_buffer().connect('changed', self._update_preview)
        self.widgets['options'] = view
        scroll = Gtk.ScrolledWindow(shadow_type=Gtk.ShadowType.IN)
        scroll.set_size_request(-1, 110)
        scroll.add(view)
        self._row(grid, tr('options'), scroll)
        self._entry(grid, 'extra_args', tr('extra_args'), '-4 -N')

    def _choose_file(self, _button, entry):
        chooser = Gtk.FileChooserNative(
            title=tr('key_chooser'), transient_for=self.dialog,
            action=Gtk.FileChooserAction.OPEN)
        chooser.set_show_hidden(True)
        if chooser.run() == Gtk.ResponseType.ACCEPT:
            entry.set_text(chooser.get_filename())
        chooser.destroy()

    # Reading and saving ----------------------------------------------------

    def _text(self, key):
        return self.widgets[key].get_text()

    def _forget(self, key):
        widget = self.widgets.get('forget_' + key)
        return bool(widget and widget.get_active())

    def read(self):
        session = dict(self.session)
        for key in ('name', 'host', 'port', 'user', 'identity', 'jump',
                    'keepalive', 'remote_command', 'after_command',
                    'local_forwards',
                    'remote_forwards', 'dynamic_forwards', 'extra_args'):
            session[key] = self._text(key).strip()
        for key in ('agent', 'compress', 'verbose'):
            session[key] = self.widgets[key].get_active()
        session['folder'] = self.widgets['folder'].get_active_id() or ''
        session['x11'] = self.widgets['x11'].get_active_id() or ''
        notes = self.widgets['description'].get_buffer()
        session['description'] = notes.get_text(*notes.get_bounds(),
                                                False).strip()
        buffer = self.widgets['options'].get_buffer()
        text = buffer.get_text(*buffer.get_bounds(), False)
        session['options'] = [line.strip() for line in text.splitlines()
                              if line.strip()]
        for key, flag in (('password', 'has_password'),
                          ('passphrase', 'has_passphrase')):
            session[flag] = bool(self._text(key)) or (
                self.session[flag] and not self._forget(key))
        return session

    def _update_preview(self, *_args):
        if not hasattr(self, 'preview'):
            return
        try:
            line = command.preview(self.read())
        except (ValueError, KeyError):
            line = tr('incomplete')
        self.preview.set_text(line)

    def _save_secrets(self, session):
        for key, flag in (('password', vault.PASSWORD),
                          ('passphrase', vault.PASSPHRASE)):
            value = self._text(key)
            if value:
                vault.store(session['id'], flag,
                            tr('vault_label_' + key, name=session['name']),
                            value)
            elif self._forget(key):
                vault.clear(session['id'], flag)

    def run(self, save, check=None):
        """Show the form until it is saved (calling save(session)) or cancelled.

        check(session) may return a problem that prevents saving.
        """
        while self.dialog.run() == Gtk.ResponseType.OK:
            try:
                session = self.read()
                problem = (command.check_options(session['options'])
                           or store.validate(session))
                if not problem:
                    shlex.split(session['extra_args'])
                    problem = check(session) if check else None
            except ValueError as ex:
                problem = tr('err_extra', error=ex)
            if problem:
                show_error(self.dialog, tr('review'), problem)
                continue
            try:
                self._save_secrets(session)
            except Exception as ex:
                show_error(self.dialog, tr('vault_failed'),
                           tr('vault_hint', error=ex))
                continue
            try:
                save(session)
            except (OSError, ValueError) as ex:
                show_error(self.dialog, tr('save_failed'), str(ex))
                continue
            break
        self.dialog.destroy()
