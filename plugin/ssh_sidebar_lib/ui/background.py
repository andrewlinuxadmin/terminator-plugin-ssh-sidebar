"""Run slow work without freezing the windows."""

import threading

from gi.repository import GLib


def run(function, window=None):
    """function() in a thread, serving the interface until it returns.

    window takes no clicks meanwhile. Errors are raised here.
    """
    result = []

    def work():
        try:
            result.append((function(), None))
        except BaseException as ex:
            result.append((None, ex))

    thread = threading.Thread(target=work, daemon=True)
    thread.start()
    thread.join(0.05)  # quick work: nothing to serve
    if thread.is_alive():
        usable = window and window.get_sensitive()
        if usable:
            window.set_sensitive(False)
        context = GLib.MainContext.default()
        while thread.is_alive():
            while context.pending():
                context.iteration(False)
            thread.join(0.02)
        if usable:
            window.set_sensitive(True)
    value, error = result[0]
    if error:
        raise error
    return value
