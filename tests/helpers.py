"""Shared test base: paths, temporary folder, language and Gtk.

No test touches the real keyring or the user's configuration files.
"""

import os
import sys
import tempfile
import traceback
import unittest
import urllib.request
from unittest import mock

REPOSITORY = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# What is installed: ssh_sidebar.py and ssh_sidebar_lib/
PLUGINS = os.path.join(REPOSITORY, 'plugin')
sys.path.insert(0, PLUGINS)

from ssh_sidebar_lib import i18n, store  # noqa: E402

# Gtk only prints an error raised in a click or timer and carries on, so a test
# would pass. Collect them here; each test fails if there was any.
CALLBACK_ERRORS = []


def _collect(kind, value, trace):
    CALLBACK_ERRORS.append(''.join(
        traceback.format_exception(kind, value, trace)))


sys.excepthook = _collect


def _no_network(request, *_args, **_kwargs):
    """A test that forgot to replace the download fails, even in a thread."""
    message = 'a test tried to download %s' % getattr(
        request, 'full_url', request)
    CALLBACK_ERRORS.append(message)
    raise OSError(message)


urllib.request.urlopen = _no_network


class TestCase(unittest.TestCase):
    """Each test starts in English with its own temporary folder."""

    def _no_callback_errors(self):
        errors, CALLBACK_ERRORS[:] = list(CALLBACK_ERRORS), []
        if errors:
            self.fail('error in a Gtk callback:\n' + '\n'.join(errors))

    def setUp(self):
        CALLBACK_ERRORS.clear()
        # Cleanups run last in first out: this one sees what the others cause
        self.addCleanup(self._no_callback_errors)
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.folder = temporary.name
        # Whatever is made in or cleaned from /tmp stays in the test's folder
        self.addCleanup(setattr, tempfile, 'tempdir', tempfile.tempdir)
        tempfile.tempdir = self.folder
        self.addCleanup(i18n.use, i18n.preference())
        i18n.use('en')

    def session(self, **values):
        session = store.new_session()
        session.update(name='web', host='example.com')
        session.update(values)
        return session


def load_cli():
    """ssh-sidebar-cli.py as a module: its name cannot be imported."""
    import importlib.util
    name = 'ssh_sidebar_lib.ssh_sidebar_cli'
    if name not in sys.modules:
        path = os.path.join(PLUGINS, 'ssh_sidebar_lib', 'ssh-sidebar-cli.py')
        spec = importlib.util.spec_from_file_location(name, path)
        sys.modules[name] = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(sys.modules[name])
    return sys.modules[name]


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
    """Run the Gtk main loop for a while.

    It sleeps between events: asking again and again would keep a core busy,
    and the tests that run at the same time need it.
    """
    from gi.repository import GLib, Gtk
    if milliseconds:
        over = []
        GLib.timeout_add(milliseconds, lambda: over.append(True))
        while not over:
            Gtk.main_iteration_do(True)
    while Gtk.events_pending():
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
