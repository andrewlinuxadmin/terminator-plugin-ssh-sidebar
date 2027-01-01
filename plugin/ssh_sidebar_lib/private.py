"""Folders only this user can use, for sockets and temporary files (no Gtk)."""

import os
import stat


def folder(path):
    """Create path with mode 0700 and return it; OSError if it is not safe."""
    os.makedirs(path, mode=0o700, exist_ok=True)
    found = os.lstat(path)  # in /tmp others could have made it first
    if (not stat.S_ISDIR(found.st_mode) or found.st_uid != os.getuid()
            or found.st_mode & 0o077):
        raise OSError('unsafe folder: ' + path)
    return path


def runtime(base=None):
    """The plugin's folder in XDG_RUNTIME_DIR, or in /tmp without it."""
    base = base or os.environ.get('XDG_RUNTIME_DIR') or '/tmp'
    return folder(os.path.join(base, 'ssh-sidebar-%d' % os.getuid()))
