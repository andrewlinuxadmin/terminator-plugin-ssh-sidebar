"""Unsaved text of the internal editor, kept in case of a crash (no Gtk).

One private file per tab, holding only the latest text: two windows with the
same file never touch each other's. It goes away when the text is saved or
discarded, and after a while in any case.
"""

import hashlib
import json
import os
import secrets
import sys
import time

from ssh_sidebar_lib import private

KEPT_DAYS = 30

# The copies of the tabs that are open, also of before a reload of the plugin
_live = sys.__dict__.setdefault('_ssh_sidebar_copies', set())


def _started(pid):
    """What tells this process from a later one with the same number."""
    try:
        with open('/proc/%d/stat' % pid, 'rb') as handle:
            return handle.read().rsplit(b')', 1)[1].split()[19].decode()
    except (OSError, IndexError, ValueError):
        return ''


def new_copy():
    """The name of the copy of a new tab."""
    copy = '%d-%s-%s' % (os.getpid(), _started(os.getpid()),
                         secrets.token_hex(4))
    _live.add(copy)
    return copy


def release(copy):
    """The tab is gone: what it left may be offered again."""
    _live.discard(copy)


def _in_use(copy):
    """Is it of a tab that is open, here or in another Terminator?"""
    if copy in _live:
        return True
    pid, _, rest = copy.partition('-')
    if not pid.isdigit() or int(pid) == os.getpid():
        return False
    return _started(int(pid)) == rest.partition('-')[0] != ''


def _folder():
    base = os.environ.get('XDG_CACHE_HOME') or os.path.expanduser('~/.cache')
    os.makedirs(base, exist_ok=True)
    return private.folder(os.path.join(base, 'ssh-sidebar-recovery'))


def _path(server, path, copy=''):
    key = '%s\0%s' % (server, path)
    name = hashlib.sha256(key.encode('utf-8', 'surrogateescape')).hexdigest()
    return os.path.join(_folder(), name + ('.' + copy if copy else ''))


def save(server, path, text, base='', copy=''):
    """base: the digest of the server's contents the text was based on."""
    target = _path(server, path, copy)
    temporary = target + '.new'
    descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC
                         | os.O_NOFOLLOW, 0o600)
    with os.fdopen(descriptor, 'w', encoding='utf-8') as handle:
        json.dump({'text': text, 'base': base}, handle)
    os.replace(temporary, target)


def newest(server, path):
    """The name of the latest copy no open tab holds, or None."""
    try:
        first = os.path.basename(_path(server, path))
        found = []
        with os.scandir(_folder()) as entries:
            for entry in entries:
                name, _, copy = entry.name.partition('.')
                if name == first and not copy.endswith('.new') \
                        and copy != 'new' and not _in_use(copy):
                    found.append((entry.stat(follow_symlinks=False).st_mtime,
                                  copy))
    except OSError:
        return None
    return max(found)[1] if found else None


def load(server, path, copy=None):
    """(the text kept, the digest it was based on), or None."""
    copy = newest(server, path) if copy is None else copy
    if copy is None:
        return None
    try:
        with open(_path(server, path, copy), encoding='utf-8') as handle:
            found = json.load(handle)
        text, base = found['text'], found.get('base', '')
    except (OSError, ValueError, KeyError, TypeError, AttributeError,
            RecursionError):
        return None
    if not isinstance(text, str) or not isinstance(base, str):
        return None
    return text, base


def remove(server, path, copy=''):
    try:
        os.unlink(_path(server, path, copy))
    except OSError:
        pass


def clean_old(days=KEPT_DAYS):
    try:
        with os.scandir(_folder()) as found:
            for entry in found:
                if entry.stat(follow_symlinks=False).st_mtime \
                        < time.time() - days * 86400:
                    os.unlink(entry.path)
    except OSError:
        pass
