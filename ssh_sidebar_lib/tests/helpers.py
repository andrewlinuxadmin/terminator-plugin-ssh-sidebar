"""Shared test base: paths, temporary folder, language and Gtk.

No test touches the real keyring or the user's configuration files.
"""

import os
import sys
import tempfile
import unittest
from unittest import mock

PLUGINS = os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))))
sys.path.insert(0, PLUGINS)

from ssh_sidebar_lib import i18n, store  # noqa: E402


class TestCase(unittest.TestCase):
    """Each test starts in English with its own temporary folder."""

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.folder = temporary.name
        self.addCleanup(i18n.use, i18n.preference())
        i18n.use('en')

    def session(self, **values):
        session = store.new_session()
        session.update(name='web', host='example.com')
        session.update(values)
        return session


def has_display():
    try:
        import gi
        gi.require_version('Gtk', '3.0')
        from gi.repository import Gtk
        return Gtk.init_check(sys.argv)[0]
    except (ImportError, ValueError):
        return False


needs_display = unittest.skipUnless(has_display(), 'no display for Gtk')


def walk(widget):
    from gi.repository import Gtk
    yield widget
    if isinstance(widget, Gtk.Container):
        for child in widget.get_children():
            yield from walk(child)


def texts(widget):
    from gi.repository import Gtk
    return [w.get_text() for w in walk(widget) if isinstance(w, Gtk.Label)]


def pump(milliseconds=0):
    """Run the Gtk main loop for a while."""
    from gi.repository import GLib, Gtk
    end = GLib.get_monotonic_time() + milliseconds * 1000
    while Gtk.events_pending() or GLib.get_monotonic_time() < end:
        Gtk.main_iteration_do(False)


class GtkTestCase(TestCase):
    def patch(self, *args, **kwargs):
        patcher = mock.patch.object(*args, **kwargs)
        mocked = patcher.start()
        self.addCleanup(patcher.stop)
        return mocked

    def window(self):
        from gi.repository import Gtk
        window = Gtk.Window()
        self.addCleanup(window.destroy)
        return window
