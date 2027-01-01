"""What the files panel of a window is doing, none of it on the interface's
thread: transfers one after the other, and quick operations at once."""

import threading

from gi.repository import GLib

from ssh_sidebar_lib import fileops, link, log, pipes, progress, remote


class Queue:
    """Kept on the window, so that rebuilding the sidebar stops nothing."""

    def __init__(self):
        self.waiting = []
        self.current = None  # (title, fileops.Job, connection) being done
        self.pending = []  # the cancel events of the quick operations
        self.saving = []  # those of saves, which cancelling leaves alone

    def add(self, title, connection, work, done):
        """work(remote, job) in a thread, in turn; then done(job, error)."""
        self.waiting.append((title, connection, work, done))
        self._next()

    def quick(self, connection, work, done, save=False):
        """work(remote) in a thread now; then done(value, error) here.

        "save": of an editor, which cancel() does not stop.
        """
        cancel = threading.Event()
        running = self.saving if save else self.pending
        running.append(cancel)

        def finished(value, error):
            running.remove(cancel)
            if cancel.is_set():
                error = pipes.Cancelled()
            done(value, error)
            return False

        candidates = others(connection)

        def run():
            try:
                with _channel(candidates, cancel) as channel:
                    GLib.idle_add(finished, work(channel), None)
            except BaseException as ex:  # shown to the user
                GLib.idle_add(finished, None, ex)

        threading.Thread(target=run, daemon=True).start()

    def _next(self):
        if self.current or not self.waiting:
            return
        title, connection, work, done = self.waiting.pop(0)
        job = fileops.Job(threading.Event())
        # Sampled by the thread that moves the data: a file may take less
        # than a look of the interface
        job.meter = progress.Meter()
        job.progress = lambda j: j.meter.sample(j.bytes, j.files)
        self.current = title, job, connection

        def finished(error):
            self.current = None
            if error is not None and not pipes.cancelled(error):
                log.error('files_job', error)
            done(job, error)
            self._next()
            return False

        candidates = others(connection)

        def run():
            error = None
            try:
                with _channel(candidates, job.cancel) as channel:
                    work(channel, job)
            except BaseException as ex:  # shown to the user
                error = ex
            GLib.idle_add(finished, error)

        threading.Thread(target=run, daemon=True).start()

    def busy(self):
        return bool(self.current or self.waiting or self.pending
                    or self.saving)

    def cancel_current(self):
        """Only the transfer being done: those waiting go on."""
        if self.current:
            self.current[1].cancel.set()

    def cancel(self):
        waiting, self.waiting = self.waiting, []
        for event in self.pending:
            event.set()
        if self.current:
            self.current[1].cancel.set()
        for _title, _connection, _work, done in waiting:
            job = fileops.Job(threading.Event())
            job.started = False  # nothing was done on either side
            done(job, pipes.Cancelled())


def others(connection):
    """[the connection, then the others of the terminals to the same server].

    Read on the interface's thread, for a thread that finds it gone.
    """
    from terminatorlib.terminator import Terminator

    from ssh_sidebar_lib.ui import connect
    found, wanted = [connection], connection.get('identity')
    for terminal in Terminator().terminals if wanted else ():
        found += [other for other in reversed(connect.links_of(terminal))
                  if other.get('identity') == wanted and other != connection]
    return found


def _channel(candidates, cancel):
    """A channel of the first that answers: a dead one may leave its socket."""
    for connection in candidates[:-1]:
        try:
            return remote.Remote(connection, cancel)
        except remote.Gone:
            pass
    return remote.Remote(candidates[-1], cancel)


def live(connection):
    """The connection, or if it ended, another one to the very same server."""
    if not connection.get('identity') or link.usable(connection):
        return connection
    return next(filter(link.usable, others(connection)[1:]), connection)


def of(window):
    if not getattr(window, '_ssh_jobs', None):
        window._ssh_jobs = queue = Queue()
        window.connect('destroy', lambda _window: queue.cancel())
        window.connect('delete-event', _closing)
        _guard_shortcut(window)
    return window._ssh_jobs


def _guard_shortcut(window):
    """Terminator's "close window" shortcut calls on_delete_event without the
    signal: ask there too."""
    original = getattr(window, 'on_delete_event', None)
    if original is None:
        return

    def asked(widget, event, *data):
        return _closing(widget, event) or original(widget, event, *data)

    window.on_delete_event = asked


def pending(window):
    """What of the window would be lost, as sentences."""
    from ssh_sidebar_lib.i18n import tr
    queue = getattr(window, '_ssh_jobs', None)
    edits = getattr(window, '_ssh_edits', None)
    editor = getattr(window, '_ssh_editor', None)
    if editor:
        editor._keep()  # whatever the answer, nothing typed is lost
    details = []
    if queue and queue.busy():
        details.append(tr('files_close_transfer'))
    if edits and edits.unsent() or editor and editor.unsent():
        details.append(tr('files_close_edit'))
    return details


def _closing(window, _event):
    """True keeps the window open: something would be lost."""
    from ssh_sidebar_lib.i18n import tr
    from ssh_sidebar_lib.ui import files_dialogs
    details = pending(window)
    if not details:
        return False
    return files_dialogs.ask(
        window, tr('files_close_question'), '\n'.join(details),
        ((tr('files_close_anyway'), 1),)) != 1
