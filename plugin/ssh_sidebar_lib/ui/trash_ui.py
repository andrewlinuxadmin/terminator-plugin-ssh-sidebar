"""The window that brings removed sessions back."""

from gi.repository import Gtk

from ssh_sidebar_lib import store, trash
from ssh_sidebar_lib.ui.dialog import show_error
from ssh_sidebar_lib.i18n import tr


DELETE = 1


def select_buttons(checks):
    """A row that ticks or unticks every one of the check buttons."""
    bar = Gtk.Box(spacing=4)
    for label, active in (('select_all', True), ('select_none', False)):
        button = Gtk.Button(label=tr(label))
        button.connect('clicked', lambda _button, active=active: [
            check.set_active(active) for check in checks])
        bar.pack_start(button, False, False, 0)
    return bar


def choose(window, entries):
    """(response, the ids ticked by the user)."""
    dialog = Gtk.Dialog(title=tr('trash_title'), transient_for=window,
                        modal=True)
    dialog.add_buttons(tr('trash_delete'), DELETE,
                       tr('cancel'), Gtk.ResponseType.CANCEL,
                       tr('trash_restore'), Gtk.ResponseType.OK)
    dialog.set_default_size(420, 360)
    note = Gtk.Label(label=tr('trash_note'), xalign=0, max_width_chars=55)
    note.set_line_wrap(True)
    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
    checks = []
    for entry in entries:
        session = dict(store.new_session(), **entry['session'])
        check = Gtk.CheckButton(label='%s  (%s)  —  %s' % (
            session['name'], store.address(session), entry['removed']))
        checks.append((check, session['id']))
        box.pack_start(check, False, False, 0)
    scroll = Gtk.ScrolledWindow(vexpand=True)
    scroll.add(box)
    area = dialog.get_content_area()
    area.set_spacing(8)
    area.set_border_width(8)
    area.add(note)
    area.add(select_buttons([check for check, _id in checks]))
    area.add(scroll)
    area.show_all()
    need_ticks(dialog, [check for check, _id in checks],
               (DELETE, Gtk.ResponseType.OK))
    dialog.get_widget_for_response(Gtk.ResponseType.CANCEL).grab_focus()
    response = dialog.run()
    chosen = [i for check, i in checks if check.get_active()]
    dialog.destroy()
    return response, chosen


def need_ticks(dialog, checks, responses):
    """Those buttons only work while something is ticked."""
    def update(*_args):
        ticked = any(check.get_active() for check in checks)
        for response in responses:
            dialog.set_response_sensitive(response, ticked)

    for check in checks:
        check.connect('toggled', update)
    update()


def _confirm_delete(window, count, name=''):
    dialog = Gtk.MessageDialog(transient_for=window, modal=True,
                               message_type=Gtk.MessageType.WARNING,
                               text=tr('trash_delete_one', name=name)
                               if count == 1 and name else
                               tr('trash_delete_question', count=count))
    dialog.format_secondary_text(tr('cannot_undo'))
    dialog.add_buttons(tr('cancel'), Gtk.ResponseType.CANCEL,
                       tr('trash_delete'), Gtk.ResponseType.OK)
    response = dialog.run()
    dialog.destroy()
    return response == Gtk.ResponseType.OK


def restore(window, data_file, done):
    """done() is called after something was restored."""
    trash.purge(data_file)
    entries = trash.load(data_file)
    if not entries:
        message = Gtk.MessageDialog(transient_for=window, modal=True,
                                    text=tr('trash_empty'))
        message.format_secondary_text(tr('trash_empty_detail'))
        message.add_button(tr('close'), Gtk.ResponseType.CLOSE)
        message.run()
        message.destroy()
        return
    response, chosen = choose(window, entries)
    if not chosen or response not in (DELETE, Gtk.ResponseType.OK):
        return
    names = [e['session']['name'] for e in entries
             if e['session']['id'] in chosen]
    if response == DELETE and not _confirm_delete(
            window, len(chosen), names[0] if names else ''):
        return
    try:
        if response == DELETE:
            trash.delete(data_file, chosen)
        elif len(trash.restore(data_file, chosen)) < len(chosen):
            show_error(window, tr('trash_title'), tr('trash_not_restored'))
    except (OSError, ValueError) as ex:
        show_error(window, tr('save_failed'), str(ex))
    done()
