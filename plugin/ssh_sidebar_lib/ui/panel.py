"""The sidebar's session list and the actions on it."""

import contextlib
import os

from gi.repository import Gdk, GLib, Gtk

from terminatorlib.terminator import Terminator
from terminatorlib.util import err

from ssh_sidebar_lib.ui import connect as connect_module
from ssh_sidebar_lib import destination, files, folders, recent
from ssh_sidebar_lib.ui import icons, menus
from ssh_sidebar_lib import settings, store, trash, vault
from ssh_sidebar_lib.ui import shortcuts, tree
from ssh_sidebar_lib.ui.connect import (
    connect, connect_group, connect_many, current_terminal, data_file, groups,
    MANY)
from ssh_sidebar_lib.ui.dialog import SessionDialog, show_error
from ssh_sidebar_lib.ui.folder_dialog import FolderDialog
from ssh_sidebar_lib.i18n import tr


def refresh_all():
    for window in Terminator().windows:
        panel = getattr(window, '_ssh_panel', None)
        if panel:
            panel.refresh()


@contextlib.contextmanager
def _no_clicks():
    panels = [p for p in (getattr(w, '_ssh_panel', None)
                          for w in Terminator().windows)
              if p and p.get_sensitive()]
    for panel in panels:
        panel.set_sensitive(False)
    try:
        yield
    finally:
        for panel in panels:
            panel.set_sensitive(True)


vault.guard = _no_clicks
connect_module.on_connected = lambda: GLib.idle_add(
    lambda: refresh_all() and False)


# Panel ---------------------------------------------------------------------

class SessionPanel(Gtk.Box):
    def __init__(self, window):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        self.window = window
        self._expected = {}  # id -> the session a form is about to replace

        self.search = Gtk.Entry(placeholder_text=tr('search'))
        self._name_button(self.search, tr('search'), 'shortcut_search')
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
        tree.separate_groups(self.list)
        self.list.set_selection_mode(Gtk.SelectionMode.MULTIPLE)
        self.list.connect('selected-rows-changed', self._update_buttons)
        self.list.connect('button-press-event', self._on_button_press)
        self.list.connect('popup-menu', self._on_popup_key)
        self.list.connect('key-press-event', self._on_list_key)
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
            self._connect_selected)
        self.pack_start(bar, False, False, 0)
        self.refresh()

    def _button(self, bar, icon, tooltip, action, expand=True):
        button = icons.button(icon, label=tooltip)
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
        focused = self.list.get_focus_child()
        had_focus = self._key(focused) if focused and focused.has_focus() \
            else None
        for row in self.list.get_children():
            row.destroy()
        sessions = self._load()
        self._show_problems()
        searching = self.search.get_text().strip()
        if sessions is None:
            self.empty.set_text(self._why_unreadable())
        else:
            self.empty.set_text(tr(
                'no_matches' if searching else 'no_sessions'))
        listed = folders.load(data_file(), sessions or [])
        preferences = settings.load(os.path.dirname(data_file()))
        used = (recent.load(data_file())[:preferences['recent_count']]
                if preferences['show_recent'] else [])
        group = None
        for kind, item, flag in tree.rows(
                folders.displayed(data_file(), sessions or []), listed,
                searching, used):
            if kind == 'folder':
                row = tree.folder_row(item, flag, self.toggle_folder)
            elif kind == 'section':
                row = tree.section_row(item)
            elif kind == 'shortcut':
                row = tree.shortcut_row(item)
            else:
                row = tree.session_row(item, flag)
            group = row.group = tree.group_of(kind, item, group)
            self.list.add(row)
            if self._key(row) in selected:
                self.list.select_row(row)
        self.list.show_all()
        for row in self.list.get_children():
            if had_focus and self._key(row) == had_focus:
                row.grab_focus()
                break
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

    def _why_unreadable(self):
        reason = ''
        try:
            store.read_file(data_file())
        except OSError as ex:
            reason = ex.strerror or str(ex)
        return tr('read_error', path=data_file(), reason=reason)

    def _show_problems(self):
        """Say what in the file is being ignored."""
        try:
            _sessions, ignored, damaged = store.read_file(data_file())
        except OSError:
            ignored, damaged = [], False  # already reported in the list
        problems = [tr('damaged_file')] if damaged else []
        others = files.damaged_config(os.path.dirname(data_file()))
        if folders.unreliable(data_file()):
            problems.append(tr('unreliable_warning'))
            others = [o for o in others if o != 'ssh_folders.json']
        if others:
            problems.append(tr('damaged_config', files=', '.join(others)))
        if ignored:
            problems.append(tr('ignored_entries', count=len(ignored)))
        self.warning.set_text('\n'.join(problems))
        self.warning.set_visible(bool(problems))
        self.warning.set_tooltip_text(os.path.dirname(data_file())
                                      if problems else None)

    @staticmethod
    def _key(row):
        """What identifies a row when the list is rebuilt."""
        if row.session_id:
            return row.shortcut, row.session_id
        return 'folder', store.name_key(row.folder or '')

    def _rows(self):
        return self.list.get_selected_rows()

    def _selection(self):
        return {self._key(row) for row in self._rows()}

    def _selected_ids(self):
        """The sessions selected, each once."""
        return list(dict.fromkeys(
            row.session_id for row in self._rows() if row.session_id))

    def _selected_id(self):
        """The session, if it is the only thing selected."""
        rows = self._rows()
        return rows[0].session_id if len(rows) == 1 else None

    def _selected_folder(self):
        """The name, if a folder is the only thing selected."""
        rows = self._rows()
        if len(rows) == 1 and not rows[0].session_id:
            return rows[0].folder
        return None

    def _name_button(self, button, text, action=None):
        keys = action and shortcuts.label(
            settings.load(os.path.dirname(data_file()))[action])
        button.set_tooltip_text('%s (%s)' % (text, keys) if keys else text)
        button.get_accessible().set_name(text)

    def _in_folder(self, name):
        return [s for s in self._load() or []
                if s['folder'] and folders.inside(s['folder'], name)]

    def _update_buttons(self, *_args):
        if not hasattr(self, 'connect_button'):
            return
        folder = self._selected_folder()
        self._name_button(self.edit_button, tr(
            'rename_folder_title' if folder else 'edit_tooltip'))
        self._name_button(self.remove_button, tr(
            'delete_folder_button' if folder else 'remove_tooltip'))
        ids = self._selected_ids()
        self.edit_button.set_sensitive(len(self._rows()) == 1)
        self.remove_button.set_sensitive(
            bool(ids) or bool(self._selected_folder()))
        self.connect_button.set_sensitive(
            bool(ids) or bool(folder and self._in_folder(folder)))

    # Search ----------------------------------------------------------------

    def _on_search(self, entry):
        clear = icons.gicon('close') if entry.get_text() else None
        entry.set_icon_from_gicon(Gtk.EntryIconPosition.SECONDARY, clear)
        self.refresh()
        if entry.get_text().strip():  # what Enter would connect to
            for row in self.list.get_children():
                if row.session_id:
                    self.list.unselect_all()
                    self.list.select_row(row)
                    break

    def _clear_search(self, entry, position, *_args):
        if position == Gtk.EntryIconPosition.SECONDARY:
            entry.set_text('')

    def _on_search_key(self, entry, event):
        """Down goes into the list; Escape clears, then leaves."""
        if event.keyval == Gdk.KEY_Down:
            for row in self.list.get_children():
                if row.session_id:
                    self.list.unselect_all()
                    self.list.select_row(row)
                    row.grab_focus()
                    break
            return True
        if event.keyval != Gdk.KEY_Escape:
            return False
        if entry.get_text():
            entry.set_text('')
            return True
        if not (hasattr(self.window, 'get_visible_terminals')
                and self.window.get_visible_terminals()):
            return False
        current_terminal(self.window).grab_focus()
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

    def _keep_or_forget(self, sessions):
        """'keep', 'forget' or None to give up the change."""
        names = '\n'.join(sorted(
            '%s: %s \u2192 %s' % (s['name'], s['was'], s['goes'])
            if 'goes' in s else s['name'] for s in sessions))
        dialog = Gtk.MessageDialog(
            transient_for=self.window, modal=True,
            message_type=Gtk.MessageType.WARNING,
            text=tr('destination_question'))
        dialog.format_secondary_text(tr('destination_detail', names=names))
        dialog.add_buttons(tr('cancel'), Gtk.ResponseType.CANCEL,
                           tr('destination_keep'), Gtk.ResponseType.NO,
                           tr('destination_forget'), Gtk.ResponseType.YES)
        dialog.set_default_response(Gtk.ResponseType.CANCEL)
        response = dialog.run()
        dialog.destroy()
        return {Gtk.ResponseType.NO: 'keep',
                Gtk.ResponseType.YES: 'forget'}.get(response)

    def _change_safely(self, operation):
        """Run operation(data_file), minding the saved passwords.

        Returns what it returned, or None if the user gave up.
        """
        try:
            moved = destination.affected(data_file(), operation)
        except (OSError, ValueError) as ex:
            show_error(self.window, tr('save_failed'), str(ex))
            return None
        answer = self._keep_or_forget(moved) if moved else 'keep'
        if not answer:
            return None
        done = self._change(operation)
        if done is not False and moved and answer == 'forget':
            try:
                destination.forget(data_file(), [s['id'] for s in moved],
                                   vault)
            except Exception as ex:  # locked keyring etc.
                show_error(self.window, tr('password_kept_title'),
                           tr('password_orphaned', error=ex))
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
        """Move it, with the other selected ones if it is one of them."""
        chosen = self._selected_ids()
        ids = chosen if session_id in chosen else [session_id]

        def operation(path):
            for each in ids:
                folders.move(path, each, name)

        self._change_safely(operation)

    def _ask_name(self, title, name='', button='create', old=None):
        """The folder name typed, or None. The button only works for one that
        can be used; old is the folder being renamed."""
        dialog = Gtk.Dialog(title=title, transient_for=self.window,
                            modal=True)
        dialog.add_buttons(tr('cancel'), Gtk.ResponseType.CANCEL,
                           tr(button), Gtk.ResponseType.OK)
        dialog.set_default_response(Gtk.ResponseType.OK)
        entry = Gtk.Entry(text=name, activates_default=True)
        label = Gtk.Label(label=tr('folder_name'), xalign=0)
        label.set_mnemonic_widget(entry)
        note = Gtk.Label(xalign=0, max_width_chars=40)
        note.set_line_wrap(True)

        def check(*_args):
            value = folders.clean(entry.get_text())
            found = value and folders.find(data_file(), value)
            taken = bool(found) and (
                old is None or folders.key(found) != folders.key(old))
            note.set_text(tr('v_folder_exists', name=value) if taken else '')
            dialog.set_response_sensitive(Gtk.ResponseType.OK,
                                          bool(value) and not taken)

        entry.connect('changed', check)
        area = dialog.get_content_area()
        area.set_border_width(12)
        area.set_spacing(6)
        for widget in (label, entry, note):
            area.add(widget)
        area.show_all()
        check()
        entry.grab_focus()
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
        name = self._ask_name(tr('new_folder_title'))
        if name is None:
            return None
        if self._change(folders.create, name):
            if self._single_folder():  # the new folder is the open one
                self._change(folders.set_all_collapsed, True, name)
            return name
        self._refuse_name(name)
        return None

    def rename_folder(self, name):
        new_name = self._ask_name(tr('rename_folder_title'), name, 'rename',
                                  old=name)
        if new_name is not None and self._change_safely(
                lambda path: folders.rename(path, name, new_name)) is False:
            self._refuse_name(new_name)

    def add_subfolder(self, name):
        new_name = self._ask_name(tr('new_folder_title'), name + '/')
        if new_name is not None and self._change(folders.create, new_name):
            if self._single_folder():
                self._change(folders.set_all_collapsed, True,
                             folders.clean(new_name))
        elif new_name is not None:
            self._refuse_name(new_name)

    def folder_defaults(self, name):
        def save(values):
            done = []  # empty if the user gave up
            self._change_safely(lambda path: done.append(
                folders.set_defaults(path, name, values)))
            return bool(done)

        given = folders.inherited(data_file(), folders.parent(name))
        FolderDialog(self.window, name,
                     folders.own_defaults(data_file(), name), given).run(save)

    def delete_folder(self, name):
        dialog = Gtk.MessageDialog(
            transient_for=self.window, modal=True,
            message_type=Gtk.MessageType.QUESTION,
            text=tr('delete_folder_question', name=name))
        dialog.format_secondary_text(tr('delete_folder_detail'))
        dialog.add_buttons(tr('cancel'), Gtk.ResponseType.CANCEL,
                           tr('delete_folder_button'), Gtk.ResponseType.OK)
        response = dialog.run()
        dialog.destroy()
        if response == Gtk.ResponseType.OK:
            self._change_safely(lambda path: folders.delete(path, name))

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
            self.remove_sessions(self._selected_ids())

    def _sessions(self, ids):
        found = {s['id']: s for s in self._load() or []}
        return [found[i] for i in ids if i in found]

    def _connect_selected(self):
        folder = self._selected_folder()
        if folder:
            self.connect_folder(folder)
            return
        self.connect_all(self._sessions(self._selected_ids()))

    def connect_all(self, sessions):
        if not sessions:
            return
        if len(sessions) == 1:
            self._try(connect, self.window, sessions[0], 'tab')
            return
        if len(sessions) > MANY:
            dialog = Gtk.MessageDialog(
                transient_for=self.window, modal=True,
                message_type=Gtk.MessageType.QUESTION,
                text=tr('many_question', count=len(sessions)))
            dialog.format_secondary_text(tr('many_detail'))
            dialog.add_buttons(tr('cancel'), Gtk.ResponseType.CANCEL,
                               tr('many_open', count=len(sessions)),
                               Gtk.ResponseType.OK)
            response = dialog.run()
            dialog.destroy()
            if response != Gtk.ResponseType.OK:
                return
        self._try(connect_many, self.window, sessions)

    def connect_folder(self, name):
        self.connect_all(sorted(
            (s for s in self._load() or []
             if s['folder'] and folders.inside(s['folder'], name)),
            key=lambda s: s['name'].lower()))

    def set_favorite(self, ids, favorite):
        try:
            with store.lock(data_file()):
                sessions = store.load(data_file())
                for session in sessions:
                    if session['id'] in ids:
                        session['favorite'] = favorite
                store.save(data_file(), sessions)
        except (OSError, ValueError) as ex:
            show_error(self.window, tr('save_failed'), str(ex))
        refresh_all()

    def duplicate_session(self, session_id):
        """Open a copy in the form; passwords are not copied."""
        session = self._session(session_id)
        if not session:
            return
        copy = dict(session, id=store.new_session()['id'],
                    options=list(session['options']), favorite=False,
                    has_password=False, has_passphrase=False)
        copy['name'] = trash.free_name(self._load() or [], session['name'])
        self._form(copy, new=True).run(
            self._save, self._check_name)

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
            self._try(connect_group, self.window, session, name)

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
        # ValueError: changed while the keyring was busy, or not readable
        store.put(data_file(), session,
                  self._expected.pop(session['id'], store.ANY))
        refresh_all()

    def _folder_names(self):
        sessions = self._load() or []
        return [f['name'] for f in folders.load(data_file(), sessions)]

    def _form(self, session, new=False):
        def inherited(folder, host):
            return folders.inherited(data_file(), folder, host)

        return SessionDialog(self.window, session, self._folder_names(),
                             inherited, new=new)

    def _ask_overwrite(self):
        dialog = Gtk.MessageDialog(
            transient_for=self.window, modal=True,
            message_type=Gtk.MessageType.WARNING,
            text=tr('changed_question'))
        dialog.format_secondary_text(tr('changed_detail'))
        dialog.add_buttons(tr('cancel'), Gtk.ResponseType.CANCEL,
                           tr('save'), Gtk.ResponseType.OK)
        dialog.set_default_response(Gtk.ResponseType.CANCEL)
        response = dialog.run()
        dialog.destroy()
        return response == Gtk.ResponseType.OK

    def _confirm_save(self, opened):
        """For the form opened with the session "opened".

        confirm(session, typed secrets) -> the saved secrets to forget, or
        None to go back to the form.
        """
        existed = bool(opened and self._session(opened['id']))

        def confirm(session, typed):
            old = self._session(session['id'])
            if existed and old != opened and not self._ask_overwrite():
                return None
            self._expected[session['id']] = old
            if not old:  # its secrets went with it
                return [kind for kind in destination.SECRETS
                        if session['has_' + kind] and kind not in typed]
            kept = [kind for kind in destination.SECRETS
                    if old['has_' + kind] and session['has_' + kind]
                    and kind not in typed]
            if not kept or destination.of(data_file(), old) \
                    == destination.of(data_file(), session):
                return []

            def goes(found):
                return store.address(folders.effective(data_file(), found))

            answer = self._keep_or_forget(
                [dict(session, was=goes(old), goes=goes(session))])
            if not answer:
                return None
            return kept if answer == 'forget' else []

        return confirm

    def add_session(self, folder=''):
        if self._load() is None:
            show_error(self.window, tr('invalid_file_title'),
                       tr('invalid_file_detail', path=data_file()))
            return
        session = dict(store.new_session(), folder=folder)
        self._form(session).run(
            self._save, self._check_name)

    def new_session(self, session):
        """The form of a new session, already filled in."""
        if self._load() is None:
            show_error(self.window, tr('invalid_file_title'),
                       tr('invalid_file_detail', path=data_file()))
            return
        self._form(session, new=True).run(self._save, self._check_name)

    def edit_session(self, session_id):
        session = self._session(session_id)
        if session:
            self._form(session).run(
                self._save, self._check_name, self._confirm_save(session))

    def remove_session(self, session_id):
        self.remove_sessions([session_id])

    def remove_sessions(self, ids):
        sessions = self._sessions(ids)
        if not sessions:
            return
        dialog = Gtk.MessageDialog(
            transient_for=self.window, modal=True,
            message_type=Gtk.MessageType.QUESTION,
            text=tr('remove_question', name=sessions[0]['name'])
            if len(sessions) == 1
            else tr('remove_many_question', count=len(sessions)))
        dialog.format_secondary_text(tr(
            'remove_detail' if len(sessions) == 1 else 'remove_many_detail',
            menu=tr('menu_trash').rstrip('…')))
        dialog.add_buttons(tr('cancel'), Gtk.ResponseType.CANCEL,
                           tr('remove'), Gtk.ResponseType.OK)
        response = dialog.run()
        dialog.destroy()
        if response != Gtk.ResponseType.OK:
            return
        gone = []
        try:
            for session in sessions:
                for flag, kind in (('has_password', vault.PASSWORD),
                                   ('has_passphrase', vault.PASSPHRASE)):
                    if session[flag]:
                        vault.clear(session['id'], kind)
                gone.append(session['id'])
        except Exception as ex:  # that one and the following ones stay
            show_error(self.window, tr('password_kept_title'),
                       tr('password_kept_detail', error=ex))
        try:
            trash.remove(data_file(), gone)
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
        current = store.name_key(row.folder or '')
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
            (tr('menu_new_subfolder'), 'folder-new',
             lambda: self.add_subfolder(row.folder)),
            (tr('connect_all'), 'split-right',
             lambda: self.connect_folder(row.folder)),
            (tr('menu_defaults'), 'settings',
             lambda: self.folder_defaults(row.folder)),
            (tr('rename_folder'), 'edit',
             lambda: self.rename_folder(row.folder)),
            (tr('delete_folder'), 'trash',
             lambda: self.delete_folder(row.folder)),
        ))
        menu.attach_to_widget(self.list, None)
        return menu

    def _many_menu(self, row, ids):
        """For several selected sessions."""
        sessions = self._sessions(ids)
        favorite = not all(s['favorite'] for s in sessions)
        menu = menus.build((
            (tr('connect_all'), 'split-right',
             lambda: self.connect_all(self._sessions(ids))),
            None,
            (tr('menu_favorite' if favorite else 'menu_unfavorite'),
             'favorite',
             lambda: self.set_favorite(ids, favorite)),
            (tr('menu_move'), 'folder', self._move_menu(row)),
            (tr('menu_remove'), 'trash', lambda: self.remove_sessions(ids)),
        ))
        menu.attach_to_widget(self.list, None)
        return menu

    def _menu(self, row):
        ids = self._selected_ids()
        if row.session_id and len(ids) > 1 and row.session_id in ids:
            return self._many_menu(row, ids)
        if not row.session_id:
            return self._folder_menu(row)
        session = self._session(row.session_id)
        favorite = not (session and session['favorite'])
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
            (tr('menu_favorite' if favorite else 'menu_unfavorite'),
             'favorite',
             lambda: self.set_favorite([row.session_id], favorite)),
            (tr('menu_move'), 'folder', self._move_menu(row)),
            (tr('menu_duplicate'), 'duplicate',
             lambda: self.duplicate_session(row.session_id)),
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
        if row not in self._rows():
            self.list.unselect_all()
            self.list.select_row(row)
        self._menu(row).popup_at_pointer(event)
        return True

    def _on_popup_key(self, _list):
        rows = self._rows()
        if rows:
            row = rows[0]
            self._menu(row).popup_at_widget(row, Gdk.Gravity.SOUTH_WEST,
                                            Gdk.Gravity.NORTH_WEST, None)
        return True

    def _on_list_key(self, _list, event):
        """Delete removes and F2 edits what is selected."""
        if event.state & Gtk.accelerator_get_default_mod_mask():
            return False
        button = {Gdk.KEY_Delete: self.remove_button,
                  Gdk.KEY_F2: self.edit_button}.get(event.keyval)
        if not button or not button.get_sensitive():
            return False
        button.clicked()
        return True
