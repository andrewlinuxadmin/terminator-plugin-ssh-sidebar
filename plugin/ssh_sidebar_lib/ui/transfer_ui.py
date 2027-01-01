"""The gear menu and the import and export windows."""

import time

import os

from gi.repository import Gtk

from terminatorlib.terminator import Terminator

from ssh_sidebar_lib import busy, capture, link, names, risk, store, transfer
from ssh_sidebar_lib.ui import (
    about, connect, menus, prefs_page, sshconfig_ui, trash_ui, update_ui)
from ssh_sidebar_lib import vault
from ssh_sidebar_lib.ui.dialog import show_error
from ssh_sidebar_lib.i18n import tr
from ssh_sidebar_lib.ui.panel import data_file, refresh_all

WITH, WITHOUT = 1, 2
REPLACE, IGNORE = 3, 4
REMOVE, KEEP = 5, 6


def build_menu(window, reload, uninstall):
    """The gear menu; reload() re-reads the plugin, uninstall() removes it."""
    return menus.build((
        (tr('menu_capture'), 'terminal',
         lambda: save_from_terminal(window)),
        None,
        (tr('menu_import'), 'import',
         lambda: import_sessions(window)),
        (tr('menu_ssh_config'), 'import',
         lambda: sshconfig_ui.import_ssh_config(
             window, _conflict_resolver, _message)),
        (tr('menu_export'), 'export',
         lambda: export_sessions(window)),
        (tr('menu_trash'), 'trash',
         lambda: trash_ui.restore(window, data_file(), refresh_all)),
        None,
        (tr('menu_update'), 'update',
         lambda: update_ui.check(window, True, reload)),
        (tr('menu_preferences'), 'settings', lambda: preferences(window)),
        (tr('menu_reload'), 'reload', reload),
        None,
        (tr('menu_uninstall'), 'uninstall', uninstall),
        None,
        (tr('menu_about'), 'about', lambda: about.show(window)),  # always last
    ))


def save_from_terminal(window):
    """A new session from the ssh running in the focused terminal. Nothing is
    saved before the form is."""
    try:
        sockets = link.socket_folder()
    except OSError:
        sockets = None
    terminal = connect.current_terminal(window)
    session = capture.from_argv(busy.command_line(terminal), sockets,
                                busy.folder(terminal))
    if session is None:
        show_error(window, tr('capture_title'), tr('capture_none'))
        return
    session = _confirm_captured(window, session)
    if session is not None:
        window._ssh_panel.new_session(session)


def _confirm_captured(window, session):
    """Show what would run programs, run on the server or reach this computer,
    as for an imported file. The session to edit, or None to give up."""
    commands = [session[key] for key in ('remote_command', 'after_command')
                if session[key]]
    found = [(key, listed) for key, listed in (
        ('capture_runs_here', risk.found(session)),
        ('capture_reaches', risk.exposed(session)),
        ('capture_runs_there', commands)) if listed]
    if not found:
        return session
    detail = '\n\n'.join('\n'.join([tr(key)] + [
        names.shown(line) for line in listed]) for key, listed in found)
    answer = _message(
        window, tr('capture_check'), detail,
        ((tr('cancel'), Gtk.ResponseType.CANCEL),
         (tr('capture_with'), KEEP), (tr('capture_without'), REMOVE)),
        safe=REMOVE)
    if answer == KEEP:
        return session
    if answer != REMOVE:
        return None
    return dict(risk.removed(risk.unexposed(session)), remote_command='',
                after_command='')


def preferences(window):
    """Open the plugin's page of Terminator's preferences."""
    terminals = [t for t in Terminator().terminals
                 if t.get_toplevel() is window]
    if terminals:  # the preferences window needs one
        prefs_page.open_preferences(terminals[0])


def _message(parent, text, detail, buttons, extra=None, safe=None):
    """Ask with buttons [(label, response)]; return the response."""
    dialog = Gtk.MessageDialog(transient_for=parent, modal=True,
                               message_type=Gtk.MessageType.QUESTION,
                               text=text)
    long = detail.count('\n') > 10
    head, _, rest = detail.partition('\n\n')
    if not long:
        dialog.format_secondary_text(detail)
    else:  # nothing is cut: what is kept has all been shown
        dialog.format_secondary_text(head)
        label = Gtk.Label(label=rest or detail, xalign=0, yalign=0,
                          selectable=True)
        label.set_line_wrap(True)
        scroll = Gtk.ScrolledWindow(min_content_height=260,
                                    min_content_width=420)
        scroll.add(label)
        scroll.show_all()
        dialog.get_message_area().pack_start(scroll, True, True, 0)
    for label, response in buttons:
        button = dialog.add_button(label, response)
        if response == safe:  # the theme's mark of the recommended choice
            button.get_style_context().add_class('suggested-action')
    cancel = dialog.get_widget_for_response(Gtk.ResponseType.CANCEL)
    if cancel:
        cancel.grab_focus()
    if extra:
        extra.show()
        dialog.get_message_area().pack_start(extra, False, False, 0)
    response = dialog.run()
    dialog.destroy()
    return response


def export_file_name():
    """Suggested name, with the local date and time."""
    return time.strftime('terminator-plugin-ssh-sidebar-%Y%m%d-%H%M%S.json')


def choose_file(parent, saving):
    """The path chosen by the user, or None."""
    chooser = Gtk.FileChooserNative(
        title=tr('export_title' if saving else 'import_title'),
        transient_for=parent, modal=True,
        action=Gtk.FileChooserAction.SAVE if saving
        else Gtk.FileChooserAction.OPEN)
    only_json = Gtk.FileFilter()
    only_json.set_name(tr('json_files'))
    only_json.add_pattern('*.json')
    chooser.add_filter(only_json)
    if saving:
        chooser.set_current_name(export_file_name())
        chooser.set_do_overwrite_confirmation(True)
    path = None
    if chooser.run() == Gtk.ResponseType.ACCEPT:
        path = chooser.get_filename()
    chooser.destroy()
    return path


def export_sessions(window):
    try:
        sessions = store.load(data_file())
    except (OSError, ValueError) as ex:
        show_error(window, tr('invalid_file_title'), str(ex))
        return
    answer = _message(
        window, tr('export_question'), tr('export_detail'),
        ((tr('cancel'), Gtk.ResponseType.CANCEL),
         (tr('export_without'), WITHOUT), (tr('export_with'), WITH)))
    if answer not in (WITH, WITHOUT):
        return
    path = choose_file(window, saving=True)
    if not path:
        return
    try:
        data, missing = transfer.build(
            sessions, vault.lookup if answer == WITH else None,
            transfer.folder_defaults(data_file(), sessions))
    except Exception as ex:
        show_error(window, tr('vault_failed'), tr('vault_hint', error=ex))
        return
    try:
        # atomic and readable by the owner only; a planted link is replaced
        store.write(path, data, keep_damaged=False, follow=False)
    except OSError as ex:
        show_error(window, tr('save_failed'), str(ex))
        return
    detail = tr('export_done', count=len(sessions), path=path)
    if missing:
        detail += '\n' + tr('export_missing', count=missing)
    _message(window, tr('export_title'), detail,
             ((tr('close'), Gtk.ResponseType.CLOSE),))


def _conflict_resolver(window):
    """decide(name) for transfer.plan, with "do the same for the others"."""
    remembered = []

    def decide(name):
        if remembered:
            return remembered[0]
        for_all = Gtk.CheckButton(label=tr('conflict_all'))
        response = _message(
            window, tr('conflict_question', name=name), tr('conflict_detail'),
            ((tr('cancel'), Gtk.ResponseType.CANCEL),
             (tr('ignore'), IGNORE), (tr('replace'), REPLACE)), for_all)
        answer = {REPLACE: 'replace', IGNORE: 'ignore'}.get(response)
        if answer and for_all.get_active():
            remembered.append(answer)
        return answer

    return decide


def _check_commands(window, items, defaults=(), existing=()):
    """Ask before importing what would run programs here.

    defaults are those of folders. Returns (items to import, whether to leave
    the commands of the folders out), or None if cancelled.
    """
    said = {}  # "name" or "folder/" -> what it does

    def say(name, what, parts):
        if parts:
            said.setdefault(name, []).append(
                '  %s: %s' % (tr(what), ', '.join(parts)))

    for session, _secrets in items:
        say(session['name'], 'risk_runs', risk.found(session))
        say(session['name'], 'risk_exposes', risk.exposed(session))
    for name, found in transfer.folder_commands(defaults):
        say(name + '/', 'risk_runs', found)
    for name, found in transfer.folder_exposures(defaults):
        say(name + '/', 'risk_exposes', found)
    old = {store.name_key(s['name']): s for s in existing}
    commands = ('remote_command', 'after_command')
    changed = {}  # name -> the commands to use if the new ones are refused
    for session, _secrets in items:
        before = old.get(store.name_key(session['name']))
        kept = {k: before[k] if before else '' for k in commands}
        if any(session[k] and session[k] != kept[k] for k in commands):
            changed[session['name']] = kept
            say(session['name'], 'risk_server',
                [session[k] for k in commands if session[k]])
    lines = [line for name, parts in said.items()
             for line in [name] + parts]
    if not lines:
        return items, False
    answer = _message(
        window, tr('risk_question'),
        tr('risk_detail') + '\n\n' + '\n'.join(lines),
        ((tr('cancel'), Gtk.ResponseType.CANCEL), (tr('risk_keep'), KEEP),
         (tr('risk_remove'), REMOVE)),
        safe=REMOVE)
    if answer == KEEP:
        return items, False
    if answer == REMOVE:
        return [(dict(risk.unexposed(risk.removed(session)),
                      **changed.get(session['name'], {})), secrets)
                for session, secrets in items], True
    return None


APPLY, SKIP = 7, 8


def _check_defaults(window, new, forgotten):
    """Show the folder settings an import brings and the passwords it costs.

    Returns the settings to apply, or None if cancelled.
    """
    if not new and not forgotten:
        return new
    lines = ['%s/%s: %s' % (name, ' (%s)' % tr('sshc_exists') if exists
                            else '', transfer.describe_defaults(values))
             for name, values, exists in new]
    detail = [tr('import_defaults_detail')] if new else []
    detail += ['\n'.join(lines)] if lines else []
    if forgotten:
        detail.append(tr('import_forgets', names=', '.join(forgotten)))
    buttons = [(tr('cancel'), Gtk.ResponseType.CANCEL)]
    if new:
        buttons.append((tr('import_defaults_skip'), SKIP))
    buttons.append((tr('sshc_import'), APPLY))
    answer = _message(window, tr('import_title'), '\n\n'.join(detail),
                      buttons)
    return {APPLY: new, SKIP: []}.get(answer)


def import_sessions(window):
    path = choose_file(window, saving=False)
    if not path:
        return
    try:
        skipped = []
        items, invalid = transfer.read(path, skipped)
    except (OSError, ValueError, RecursionError) as ex:
        detail = str(ex)
        if detail == tr('import_invalid_file'):
            detail = tr('import_invalid_detail', name=os.path.basename(path))
        show_error(window, tr('import_invalid_file'), detail)
        return
    try:
        defaults = transfer.read_folder_defaults(path)
        checked = _check_commands(window, items, defaults,
                                  store.load(data_file()))
        if checked is None:
            return
        items, safe = checked
        planned = transfer.plan(store.load(data_file()), items,
                                _conflict_resolver(window))
        if planned is None:
            return
        actions, ignored = planned
        new = transfer.new_defaults(defaults, data_file(), safe, safe)
        new = _check_defaults(window, new, transfer.forgotten(
            data_file(), actions, new))
        if new is None:
            return
        done = transfer.apply(data_file(), actions, vault, new)
    except (OSError, ValueError) as ex:
        show_error(window, tr('save_failed'), str(ex))
        return
    refresh_all()
    detail = tr('import_done', added=done['added'], replaced=done['replaced'],
                ignored=ignored, invalid=invalid)
    if skipped:
        detail += '\n' + tr('import_skipped', names=', '.join(skipped))
    for key, message in (('dropped', 'import_dropped'),
                         ('failed', 'import_secret_failed')):
        if done[key]:
            detail += '\n' + tr(message, count=done[key])
    _message(window, tr('import_title'), detail,
             ((tr('close'), Gtk.ResponseType.CLOSE),))
