"""The debug log, written only while the "debug" preference is on (no Gtk).

It is meant to be attached to public bug reports: never pass it a session name,
host, user, path, question of ssh or secret. Errors are recorded by their type
and place, not by their message, which may hold any of those.
"""

import os
import sys
import time
import traceback

from ssh_sidebar_lib import settings

FILE = 'ssh_sidebar_debug.log'
MAX_BYTES = 512 * 1024  # then it becomes <file>.old and a new one starts
LIBRARY = os.path.dirname(os.path.abspath(__file__)) + os.sep

_folder = None  # the configuration folder, where the log goes


def setup(config_dir):
    global _folder
    _folder = config_dir


def path(config_dir):
    return os.path.join(config_dir, FILE)


def write(event, **values):
    """Add one line, if debugging. It never fails."""
    try:
        if not _folder or not settings.load(_folder)['debug']:
            return
        line = ' '.join(
            [time.strftime('%Y-%m-%d %H:%M:%S'), '%d' % os.getpid(), event]
            + ['%s=%s' % item for item in values.items()]) + '\n'
        target = path(_folder)
        if os.path.exists(target) and os.path.getsize(target) > MAX_BYTES:
            os.replace(target, target + '.old')
        fd = os.open(target, os.O_WRONLY | os.O_APPEND | os.O_CREAT
                     | os.O_NOFOLLOW, 0o600)
        with os.fdopen(fd, 'w', encoding='utf-8') as handle:
            handle.write(line)
    except Exception:  # a log must never break what it watches
        pass


def _place(frame):
    name = frame.filename
    name = (name[len(LIBRARY):] if name.startswith(LIBRARY)
            else os.path.basename(name))
    return '%s:%d(%s)' % (name, frame.lineno, frame.name)


def error(event, ex, trace=None):
    """The type of an exception and where it happened."""
    frames = traceback.extract_tb(trace or ex.__traceback__)
    write(event, error=type(ex).__name__,
          at=','.join(_place(f) for f in frames[-6:]) or '-')


def watch_errors():
    """Also record what Gtk only prints: errors in clicks and timers."""
    previous = getattr(sys.excepthook, 'ssh_sidebar_previous', sys.excepthook)

    def hook(kind, value, trace):
        if any(f.filename.startswith(LIBRARY)
               for f in traceback.extract_tb(trace)):
            error('unexpected', value, trace)
        previous(kind, value, trace)

    hook.ssh_sidebar_previous = previous  # a reload replaces, not stacks
    sys.excepthook = hook
