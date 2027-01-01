"""One writer at a time on the configuration files (no dependencies)."""

import contextlib
import fcntl
import functools
import os
import threading

LOCK = '.ssh_sidebar.lock'
_held = threading.local()


@contextlib.contextmanager
def lock(path):
    """Hold while reading a configuration file in order to write it back.

    One lock per configuration folder, for Terminator, the command line and
    anything else using this module. It may be taken again by who holds it.
    Never keep it while waiting for the user or the keyring.
    """
    folder = os.path.dirname(os.path.abspath(path))
    held = _held.__dict__.setdefault('folders', set())
    if folder in held:
        yield
        return
    os.makedirs(folder, exist_ok=True)
    handle = os.open(os.path.join(folder, LOCK), os.O_RDWR | os.O_CREAT, 0o600)
    try:
        fcntl.flock(handle, fcntl.LOCK_EX)
        held.add(folder)
        try:
            yield
        finally:
            held.discard(folder)
    finally:
        os.close(handle)


def locked(function):
    """A function whose first argument is a file of the configuration."""
    @functools.wraps(function)
    def wrapper(path, *args, **kwargs):
        with lock(path):
            return function(path, *args, **kwargs)
    return wrapper
