"""Writing the JSON files of the configuration (no dependencies).

A file that cannot be understood is copied aside before it is replaced, a
symbolic link stays a link and the content reaches the disk before the name
points to it.
"""

import json
import os
import stat
import tempfile
import time


def damaged(path, kind):
    """Does the file exist with content that is not JSON of this type?"""
    try:
        with open(path, encoding='utf-8', errors='replace') as handle:
            text = handle.read()
    except OSError:
        return False
    if not text.strip():
        return False
    try:
        data = json.loads(text)
    except (ValueError, RecursionError):
        return True
    return not isinstance(data, kind) or '\ufffd' in text


# The other files of the configuration and the type each one holds
CONFIG = (('ssh_folders.json', list), ('ssh_trash.json', list),
          ('ssh_recent.json', list), ('ssh_sidebar.json', dict))


def damaged_config(folder):
    """Their names, for those that cannot be understood."""
    return [name for name, kind in CONFIG
            if damaged(os.path.join(folder, name), kind)]


def keep_copy(path):
    """Copy the file to <name>.broken-<time>-*."""
    prefix = '%s.broken-%s-' % (os.path.basename(path),
                                time.strftime('%Y%m%d-%H%M%S'))
    with open(path, 'rb') as source:
        content = source.read()
    fd, _copy = tempfile.mkstemp(dir=os.path.dirname(path), prefix=prefix)
    with os.fdopen(fd, 'wb') as handle:
        handle.write(content)


def write(path, data, keep_damaged=True, follow=True):
    """Replace the file atomically; it is readable by the owner only."""
    if os.path.exists(path) and not (os.path.isfile(path)
                                     or os.path.isdir(path)):
        # /dev/stdout, a pipe: written to, never replaced
        found = os.stat(path)
        if not follow and stat.S_ISFIFO(found.st_mode) \
                and found.st_uid != os.getuid():
            raise OSError('the pipe belongs to another user: ' + path)
        with open(path, 'w', encoding='utf-8') as handle:
            json.dump(data, handle, ensure_ascii=False, indent=2)
            handle.write('\n')
        return
    # follow: a link of the user's own configuration stays a link
    path = os.path.realpath(path) if follow else os.path.abspath(path)
    folder = os.path.dirname(path)
    os.makedirs(folder, exist_ok=True)
    if keep_damaged and damaged(path, type(data)):
        keep_copy(path)
    fd, temporary = tempfile.mkstemp(dir=folder, prefix='.ssh_servers-')
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as handle:
            json.dump(data, handle, ensure_ascii=False, indent=2)
            handle.write('\n')
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    except BaseException:
        os.unlink(temporary)
        raise
