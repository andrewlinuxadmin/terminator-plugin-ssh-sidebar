"""Form to create and edit an SSH session."""

import sys
import shlex

from gi.repository import Gdk, GLib, Gtk

from terminatorlib.util import get_config_dir

from ssh_sidebar_lib import log
from ssh_sidebar_lib import command, destination
from ssh_sidebar_lib.ui import appearance, background
from ssh_sidebar_lib import folders, risk, settings, store, vault
from ssh_sidebar_lib.i18n import tr


def show_error(parent, title, detail):
    # only who complained: the texts may name a session or a file
    log.write('error_dialog', where=sys._getframe(1).f_code.co_name)
    dialog = Gtk.MessageDialog(transient_for=parent, modal=True,
                               message_type=Gtk.MessageType.ERROR,
                               text=title)
    dialog.add_button(tr('close'), Gtk.ResponseType.CLOSE)
    dialog.format_secondary_text(detail)
    dialog.run()
    dialog.destroy()


LTR_FIELDS = ('host', 'port', 'user', 'identity', 'jump', 'keepalive',
              'remote_command', 'after_command', 'local_forwards',
              'remote_forwards', 'dynamic_forwards', 'options', 'extra_args')


class SessionDialog:
    def __init__(self, parent, session, folders=(), inherited=None,
                 new=False):
        """inherited(folder, host): {field: (value, folder it comes from)}."""
        self.inherited = inherited or (lambda folder, host: {})
        self.notes = {}  # field -> the label saying what the folder gives
        self.folders = list(folders)
        self.session = session
        self.widgets = {}
        self.labels = {}  # widget placed in a row -> its label
        self.dialog = Gtk.Dialog(
            title=tr('dlg_edit' if session['name'] and not new else 'dlg_new'),
            transient_for=parent, modal=True)
        self.dialog.add_buttons('_' + tr('cancel'), Gtk.ResponseType.CANCEL,
                                '_' + tr('save'), Gtk.ResponseType.OK)
        self.dialog.set_default_response(Gtk.ResponseType.OK)
        self.dialog.set_default_size(520, -1)

        tabs = Gtk.Notebook()
        monitor = Gdk.Display.get_default().get_monitor(0)
        # What is left of the screen for a page; the rest of the window is ~260
        self.page_height = max(
            monitor.get_workarea().height - 260 if monitor else 520, 240)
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
        # In sight on every tab
        self.summary = Gtk.Label(xalign=0, no_show_all=True,
                                 max_width_chars=60)
        self.summary.set_line_wrap(True)
        area.pack_start(self.summary, False, False, 0)
        heading = Gtk.Label(label=tr('preview_label'), xalign=0)
        area.pack_start(heading, False, False, 0)
        area.pack_start(self.preview, False, False, 0)
        area.show_all()
        self.tabs = tabs
        self._update_preview()
        for key in LTR_FIELDS:  # commands and addresses read left to right
            self.widgets[key].set_direction(Gtk.TextDirection.LTR)
        self.preview.set_direction(Gtk.TextDirection.LTR)
        self.widgets['name'].grab_focus()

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
        scroll = Gtk.ScrolledWindow(propagate_natural_height=True,
                                    max_content_height=self.page_height)
        scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        scroll.add(grid)
        tabs.append_page(scroll, Gtk.Label(label=title))
        return grid

    def _row(self, grid, label, widget, extra=None):
        row = len(grid.get_children())  # always below what is already there
        if label:
            self.labels[widget] = Gtk.Label(label=label, xalign=0)
            if label in (tr('name'), tr('host')):  # Alt+letter goes there
                self.labels[widget].set_text_with_mnemonic(
                    '_' + label.replace('_', '__'))
            # also what names the field to a screen reader
            self.labels[widget].set_mnemonic_widget(widget)
            grid.attach(self.labels[widget], 0, row, 1, 1)
        widget.set_hexpand(True)
        grid.attach(widget, 1, row, 1 if extra else 2, 1)
        if extra:
            grid.attach(extra, 2, row, 1, 1)

    def _note(self, grid, field):
        """A line under the field just added, for what its folder gives."""
        widget = self.widgets[field]
        while widget.get_parent() is not grid:  # e.g. inside a scrolled window
            widget = widget.get_parent()
        below = grid.child_get_property(widget, 'top-attach') + 1
        note = Gtk.Label(xalign=0, no_show_all=True, max_width_chars=45)
        note.set_line_wrap(True)
        grid.attach(note, 1, below, 2, 1)
        self.notes[field] = note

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
        combo.connect('changed', self._update_preview)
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
        self._note(grid, 'port')
        self._entry(grid, 'user', tr('user'), tr('user_hint'))
        self._note(grid, 'user')
        self._secret(grid, 'password', 'has_password', tr('password'))
        browse = Gtk.Button(label=tr('browse'))
        identity = self._entry(grid, 'identity', tr('identity'),
                               tr('identity_hint'), browse)
        self._note(grid, 'identity')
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
        scroll.set_min_content_height(56)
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
        for key, combo in (
                ('profile', appearance.profile_combo(self.session['profile'])),
                ('color', appearance.color_combo(self.session['color']))):
            self.widgets[key] = combo
            combo.connect('changed', self._update_preview)
            self._row(grid, tr(key), combo)
            self._note(grid, key)
        for key in ('sftp', 'follow'):
            combo = appearance.sftp_combo(self.session[key])
            self.widgets[key] = combo
            combo.connect('changed', self._update_preview)
            self._row(grid, tr(key), combo)
        self._check(grid, 'favorite', tr('favorite'))
        self._check(grid, 'agent', tr('agent'))
        self._check(grid, 'compress', tr('compress'))
        self._check(grid, 'verbose', tr('verbose'))
        self._entry(grid, 'jump', tr('jump'), tr('jump_hint'))
        self._note(grid, 'jump')
        self._entry(grid, 'keepalive', tr('keepalive'),
                    tr('keepalive_hint'))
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
        self._note(grid, 'options')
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
        for key in ('profile', 'color', 'sftp', 'follow'):
            session[key] = self.widgets[key].get_active_id() or ''
        for key in ('agent', 'compress', 'verbose', 'favorite'):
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
            session = self.read()
            line = command.preview(
                folders.apply(session, self._show_inherited(session)))
            if not session['host']:
                line = tr('preview_empty')
        except (ValueError, KeyError):
            line = tr('incomplete')
        self.preview.set_text(line)

    def _show_inherited(self, session):
        """Say under each field, and in one line, what the folder gives."""
        given = self.inherited(session['folder'], session['host'])
        # An empty field shows what will be used
        for key, hint in (('port', '22'), ('user', tr('user_hint')),
                          ('identity', tr('identity_hint'))):
            value = given.get(key)
            self.widgets[key].set_placeholder_text(value[0] if value else hint)
        for key, none in (('color', 'color_none'),
                          ('profile', 'profile_default')):
            value = given.get(key)
            if value:
                shown = (appearance.color_name(value[0]) if key == 'color'
                         else value[0])
                text = tr('from_folder', value=shown)
            else:
                text = tr(none)
            self.widgets[key].get_model()[0][0] = text
        preferences = settings.load(get_config_dir())
        for key in ('sftp', 'follow'):
            value = given.get(key)
            if value:
                text = tr('from_folder', value=tr('sftp_' + value[0]))
            else:
                text = tr('sftp_general', value=tr(
                    'sftp_on' if preferences[key] else 'sftp_off'))
            self.widgets[key].get_model()[0][0] = text
        own = folders.claimed(session)
        used = []
        for field, note in self.notes.items():
            if field not in given:
                note.hide()
                continue
            lines, sources = [], []
            if field == 'options':
                for option, folder in given[field]:
                    replaced = folders.option_key(option) in own
                    lines.append(tr(
                        'inherited_replaced' if replaced else 'inherited',
                        value=option, folder=folder))
                    if not replaced and folder not in sources:
                        sources.append(folder)
            else:
                value, folder = given[field]
                replaced = bool(session[field]) \
                    or folders.FIELD_KEYS.get(field) in own
                shown = (appearance.color_name(value) if field == 'color'
                         else value)
                lines.append(tr(
                    'inherited_replaced' if replaced else 'inherited',
                    value=shown, folder=folder))
                if not replaced:
                    sources.append(folder)
            if sources:
                label = tr(field).split('\n')[0]  # without its hint
                used.append('%s (%s)' % (label, ', '.join(sources)))
            note.set_markup('<i>%s</i>' % GLib.markup_escape_text(
                '\n'.join(lines)))
            note.show()
        self.summary.set_markup('<b>%s</b>' % GLib.markup_escape_text(
            tr('inherited_summary', fields=', '.join(used))))
        self.summary.set_visible(bool(used))
        return given

    def _save_secrets(self, session, forget=()):
        for key, flag in (('password', vault.PASSWORD),
                          ('passphrase', vault.PASSPHRASE)):
            value = self._text(key)
            if value:
                vault.store(session['id'], flag,
                            tr('vault_label_' + key, name=session['name']),
                            value)
            elif self._forget(key) or key in forget:
                vault.clear(session['id'], flag)

    def _put_back(self, session, previous):
        destination.put_back(
            vault, session['id'], previous,
            lambda kind: tr('vault_label_' + kind, name=session['name']))

    def _wrong_field(self, session):
        """The field most likely at fault, or None."""
        if not session['name']:
            return 'name'
        if not session['host'] or '@' in session['host'] \
                or risk.BAD_HOST.search(session['host']):
            return 'host'
        for key in ('port', 'keepalive'):
            value = session[key]
            if value and not (value.isdigit() and 0 < len(value) < 6):
                return key
        try:
            if command.check_extra(session['extra_args']):
                return 'extra_args'
        except ValueError:
            return 'extra_args'
        if session['jump'] and risk.BAD_JUMP.search(session['jump']):
            return 'jump'
        return 'options' if session['options'] else 'name'

    def _go_to_problem(self):
        widget = self.widgets[self._wrong_field(self.read())]
        for number in range(self.tabs.get_n_pages()):
            if widget.is_ancestor(self.tabs.get_nth_page(number)):
                self.tabs.set_current_page(number)
        widget.grab_focus()

    def run(self, save, check=None, confirm=None):
        """Show the form until it is saved (calling save(session)) or cancelled.

        check(session) may return a problem that prevents saving.
        confirm(session, typed secrets) returns the saved secrets to forget,
        or None to go back to the form.
        """
        while self.dialog.run() == Gtk.ResponseType.OK:
            try:
                session = self.read()
                problem = (background.run(
                    lambda: command.check_options(session['options']),
                    self.dialog)
                           or store.validate(session))
                if not problem:
                    problem = command.check_extra(session['extra_args'])
                if not problem and risk.bad_names(session):
                    problem = tr('v_shell_chars')
                if not problem:
                    problem = check(session) if check else None
            except ValueError:
                problem = tr('v_quotes')
            if problem:
                show_error(self.dialog, tr('review'), problem)
                self._go_to_problem()
                continue
            typed = [k for k in ('password', 'passphrase') if self._text(k)]
            forget = confirm(session, typed) if confirm else []
            if forget is None:
                continue
            session.update({'has_' + kind: False for kind in forget})
            self.dialog.set_sensitive(False)  # while the keyring answers
            previous = {}
            try:
                previous = destination.remember(vault, self.session, [
                    kind for kind in destination.SECRETS
                    if self._text(kind) or self._forget(kind)
                    or kind in forget])
                self._save_secrets(session, forget)
            except Exception as ex:
                self._put_back(session, previous)
                show_error(self.dialog, tr('vault_failed'),
                           tr('vault_hint', error=ex))
                continue
            finally:
                self.dialog.set_sensitive(True)
            try:
                save(session)
            except (OSError, ValueError) as ex:
                self._put_back(session, previous)
                show_error(self.dialog, tr('save_failed'), str(ex))
                continue
            break
        self.dialog.destroy()
