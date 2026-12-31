"""Notice changes made to the sessions file by others (CLI, editor, sync)."""

import os

from gi.repository import GLib


def signature(path):
    try:
        info = os.stat(path)
    except OSError:
        return None
    return info.st_mtime_ns, info.st_size, info.st_ino


class FileWatcher:
    """Every interval seconds, call on_change() if the file is different."""

    def __init__(self, path, on_change):
        self.path = path
        self.on_change = on_change
        self.interval = 0
        self._source = None
        self._seen = signature(path)

    def set_interval(self, seconds):
        """0 turns the checks off."""
        if seconds == self.interval:
            return
        self.stop()
        self.interval = seconds
        if seconds > 0:
            self._source = GLib.timeout_add_seconds(seconds, self.check)

    def check(self):
        current = signature(self.path)
        if current != self._seen:
            self._seen = current
            self.on_change()
        return True  # keep the timer

    def stop(self):
        if self._source:
            GLib.source_remove(self._source)
        self._source = None
        self.interval = 0
