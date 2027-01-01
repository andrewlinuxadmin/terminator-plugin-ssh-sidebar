"""A notification of the desktop, for what ends while the sidebar is not
being looked at."""

from gi.repository import Gio, GLib

from ssh_sidebar_lib import log


def send(title, body):
    """Never waits, and never fails: without a notification service there is
    nothing to show."""
    try:
        bus = Gio.bus_get_sync(Gio.BusType.SESSION)
        bus.call(
            'org.freedesktop.Notifications', '/org/freedesktop/Notifications',
            'org.freedesktop.Notifications', 'Notify',
            GLib.Variant('(susssasa{sv}i)', (
                'SSH Sidebar', 0, '', title,
                # Servers read markup here, and the names are of the server
                GLib.markup_escape_text(body), [], {}, -1)),
            None, Gio.DBusCallFlags.NONE, 5000, None, None, None)
    except GLib.Error as ex:
        log.error('notify', ex)
