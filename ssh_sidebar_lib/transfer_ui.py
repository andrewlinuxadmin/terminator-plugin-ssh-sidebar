"""The gear menu and the import and export windows."""

import time

from gi.repository import Gtk

from ssh_sidebar_lib import about, store, transfer, update_ui, vault
from ssh_sidebar_lib.dialog import show_error
from ssh_sidebar_lib.i18n import tr
from ssh_sidebar_lib.panel import data_file, refresh_all

WITH, WITHOUT = 1, 2
REPLACE, IGNORE = 3, 4


def build_menu(window, reload):
    """The gear menu; reload() re-reads the plugin."""
    menu = Gtk.Menu()
    entries = ((tr('menu_import'), lambda: import_sessions(window)),
               (tr('menu_export'), lambda: export_sessions(window)),
               None,
               (tr('menu_update'),
                lambda: update_ui.check(window, True, reload)),
               (tr('menu_reload'), reload),
               (tr('menu_about'), lambda: about.show(window)))
    for entry in entries:
        if entry is None:
            menu.append(Gtk.SeparatorMenuItem())
            continue
        item = Gtk.MenuItem(label=entry[0])
        item.connect('activate', lambda _item, run=entry[1]: run())
        menu.append(item)
    menu.show_all()
    return menu


def _message(parent, text, detail, buttons, extra=None):
    """Ask with buttons [(label, response)]; return the response."""
    dialog = Gtk.MessageDialog(transient_for=parent, modal=True,
                               message_type=Gtk.MessageType.QUESTION,
                               text=text)
    dialog.format_secondary_text(detail)
    for label, response in buttons:
        dialog.add_button(label, response)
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
            sessions, vault.lookup if answer == WITH else None)
    except Exception as ex:
        show_error(window, tr('vault_failed'), tr('vault_hint', error=ex))
        return
    try:
        store.write(path, data)  # atomic and readable by the owner only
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


def import_sessions(window):
    path = choose_file(window, saving=False)
    if not path:
        return
    try:
        items, invalid = transfer.read(path)
    except (OSError, ValueError, RecursionError) as ex:
        show_error(window, tr('import_invalid_file'), str(ex))
        return
    try:
        planned = transfer.plan(store.load(data_file()), items,
                                _conflict_resolver(window))
        if planned is None:
            return
        actions, ignored = planned
        done = transfer.apply(data_file(), actions, vault)
    except (OSError, ValueError) as ex:
        show_error(window, tr('save_failed'), str(ex))
        return
    refresh_all()
    detail = tr('import_done', added=done['added'], replaced=done['replaced'],
                ignored=ignored, invalid=invalid)
    for key, message in (('dropped', 'import_dropped'),
                         ('failed', 'import_secret_failed')):
        if done[key]:
            detail += '\n' + tr(message, count=done[key])
    _message(window, tr('import_title'), detail,
             ((tr('close'), Gtk.ResponseType.CLOSE),))
