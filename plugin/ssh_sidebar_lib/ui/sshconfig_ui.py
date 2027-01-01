"""Choose which hosts of ~/.ssh/config become sessions."""

import os

from gi.repository import Gtk

from ssh_sidebar_lib import sshconfig, store, transfer
from ssh_sidebar_lib.ui import background, trash_ui
from ssh_sidebar_lib import vault
from ssh_sidebar_lib.ui.dialog import show_error
from ssh_sidebar_lib.i18n import tr
from ssh_sidebar_lib.ui.panel import data_file, refresh_all


def _scrolled(child, height):
    scroll = Gtk.ScrolledWindow()
    scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
    scroll.set_min_content_height(height)
    scroll.add(child)
    return scroll


def choose(window, hosts, left_out, existing=()):
    """The aliases ticked by the user, or None if cancelled.

    Those in existing start unticked.
    """
    dialog = Gtk.Dialog(title=tr('sshc_title'), transient_for=window,
                        modal=True)
    dialog.add_buttons(tr('cancel'), Gtk.ResponseType.CANCEL,
                       tr('sshc_import'), Gtk.ResponseType.OK)
    dialog.set_default_size(460, 420)
    area = dialog.get_content_area()
    area.set_spacing(8)
    area.set_border_width(8)
    note = Gtk.Label(label=tr('sshc_choose'), xalign=0)
    note.set_line_wrap(True)
    area.pack_start(note, False, False, 0)

    listed = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
    checks = []
    for alias, address in hosts:
        label = '%s  —  %s' % (alias, address)
        if alias in existing:
            label += '  (%s)' % tr('sshc_exists')
        check = Gtk.CheckButton(label=label, active=alias not in existing)
        listed.pack_start(check, False, False, 0)
        checks.append((alias, check))
    area.pack_start(trash_ui.select_buttons([c for _a, c in checks]),
                    False, False, 0)
    area.pack_start(_scrolled(listed, 200), True, True, 0)

    if left_out:
        text = '\n'.join('%s: %s' % (name, tr('reason_' + reason))
                         for name, reason in left_out)
        details = Gtk.Label(label=text, xalign=0, selectable=True)
        details.set_line_wrap(True)
        expander = Gtk.Expander(label=tr('sshc_skipped', count=len(left_out)))
        expander.add(_scrolled(details, 100))
        area.pack_start(expander, False, False, 0)
    area.show_all()
    trash_ui.need_ticks(dialog, [check for _alias, check in checks],
                        (Gtk.ResponseType.OK,))
    dialog.get_widget_for_response(Gtk.ResponseType.CANCEL).grab_focus()

    chosen = None
    if dialog.run() == Gtk.ResponseType.OK:
        chosen = [alias for alias, check in checks if check.get_active()]
    dialog.destroy()
    return chosen


def import_ssh_config(window, resolver, message, path=None):
    """resolver(window) and message(...) are the ones of the file import."""
    try:
        hosts, left_out = background.run(lambda: sshconfig.scan(path),
                                         getattr(window, '_ssh_panel', None))
    except OSError as ex:
        show_error(window, tr('sshc_title'), str(ex))
        return
    close = ((tr('close'), Gtk.ResponseType.CLOSE),)
    if not hosts:
        shown = path or os.path.expanduser(sshconfig.DEFAULT)
        message(window, tr('sshc_title'), tr('sshc_none', path=shown), close)
        return
    try:
        saved = store.load(data_file())
    except OSError:
        saved = []  # reported when the import tries to read it again
    chosen = choose(window, hosts, left_out,
                    sshconfig.registered(hosts, saved))
    if not chosen:
        return
    try:
        planned = transfer.plan(store.load(data_file()),
                                sshconfig.items(chosen, path), resolver(window))
        if planned is None:
            return
        actions, ignored = planned
        done = transfer.apply(data_file(), actions, vault)
    except (OSError, ValueError) as ex:
        show_error(window, tr('save_failed'), str(ex))
        return
    refresh_all()
    detail = tr('import_done', added=done['added'], replaced=done['replaced'],
                ignored=ignored, invalid=0)
    if done['dropped']:
        detail += '\n' + tr('import_dropped', count=done['dropped'])
    message(window, tr('sshc_title'), detail, close)
