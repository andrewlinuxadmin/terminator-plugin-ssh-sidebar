"""Tell the user about new releases and install them if asked to."""

import threading

from gi.repository import GLib, Gtk

from ssh_sidebar_lib import log
from ssh_sidebar_lib import install, update
from ssh_sidebar_lib.i18n import tr
from ssh_sidebar_lib.version import VERSION

UPDATE = 1
_installing = []


def _show(window, title, detail, url=None, on_update=None):
    """A window that does not block the terminals."""
    dialog = Gtk.MessageDialog(transient_for=window,
                               message_type=Gtk.MessageType.INFO, text=title)
    dialog.format_secondary_text(detail)
    if url:
        link = Gtk.LinkButton(uri=url, label=tr('update_open'))
        link.show()
        dialog.get_message_area().pack_start(link, False, False, 0)
    if on_update:
        dialog.add_button(tr('update_later'), Gtk.ResponseType.CLOSE)
        dialog.add_button(tr('update_now'), UPDATE)
    else:
        dialog.add_button(tr('close'), Gtk.ResponseType.CLOSE)

    def respond(_dialog, response):
        dialog.destroy()
        if response == UPDATE:
            on_update()

    dialog.connect('response', respond)
    dialog.show()
    # Not the link: Enter must not open the browser
    dialog.get_widget_for_response(Gtk.ResponseType.CLOSE).grab_focus()
    return dialog


def _in_background(work, done):
    """Run work() off the interface; done(result, error) back on it."""
    def run():
        result = error = None
        try:
            result = work()
        except Exception as ex:  # offline, rate limit, odd answer
            error = ex
        GLib.idle_add(done, result, error)

    thread = threading.Thread(target=run, daemon=True)
    thread.start()
    return thread


def _busy(window, text):
    """A small window saying that something is going on."""
    dialog = Gtk.Dialog(title=text, transient_for=window)
    dialog.set_deletable(False)
    box = Gtk.Box(spacing=10)
    box.set_border_width(16)
    spinner = Gtk.Spinner()
    spinner.start()
    box.add(spinner)
    box.add(Gtk.Label(label=text))
    dialog.get_content_area().add(box)
    dialog.show_all()
    return dialog


def start_install(window, tag, reload):
    """Download and install the release, then reload the sidebar."""
    if _installing:
        return None
    _installing.append(tag)
    busy = _busy(window, tr('update_downloading', version=tag.lstrip('v')))

    def done(_result, error):
        busy.destroy()
        _installing.clear()
        if error:
            log.error('update_install_failed', error)
            _show(window, tr('update_install_failed'), str(error))
            return False
        _show(None, tr('update_done', version=tag.lstrip('v')), '')
        if reload:
            reload()
        return False

    return _in_background(lambda: install.install(tag), done)


def report(window, tag, error, manual, reload=None):
    """Show the result; an automatic check only speaks up for a new version."""
    if error:
        log.error('update_check_failed', error)
        if manual:
            _show(window, tr('update_failed'), str(error))
    elif update.newer(tag):
        _show(window, tr('update_available', version=tag.lstrip('v')),
              tr('update_detail', current=VERSION), update.release_url(tag),
              lambda: start_install(window, tag, reload))
    elif manual:
        _show(window, tr('update_none'),
              tr('update_current', current=VERSION))
    return False


def check(window=None, manual=False, reload=None):
    """Ask GitHub in the background, so Terminator does not freeze."""
    busy = _busy(window, tr('update_checking')) if manual else None

    def done(tag, error):
        if busy:
            busy.destroy()
        return report(window, tag, error, manual, reload)

    return _in_background(update.latest_tag, done)
