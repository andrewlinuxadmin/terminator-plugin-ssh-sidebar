"""Names and paths of the server are not to be trusted (no Gtk here)."""

import posixpath
import re
import unicodedata

MAX_BYTES = 255
# Longer names are left out: no file system has them, only a server at fault
MAX_LISTED = 1024
MAX_SHOWN = 200  # characters of a name in a list


def listable(name):
    """A name a folder can really hold. The others are never used."""
    return (name not in ('', '.', '..') and '/' not in name
            and '\0' not in name
            and len(name.encode('utf-8', 'surrogateescape')) <= MAX_LISTED)


def safe(name):
    """A name that may be created on this computer."""
    return (listable(name)
            and not any(ord(c) < 32 or 127 <= ord(c) < 160 for c in name)
            and len(name.encode('utf-8', 'surrogateescape')) <= MAX_BYTES)


# A user or group, by name or number: never an option or "user:group"
ACCOUNT = re.compile(r'[A-Za-z_][A-Za-z0-9_.-]{0,31}\$?|[0-9]{1,10}')


def account(text):
    return ACCOUNT.fullmatch(text) is not None


def number(text):
    """A user or group number SFTP can carry."""
    return account(text) and text.isdigit() and int(text) < 2 ** 32 - 1


# Letters and symbols that show as nothing
BLANK = '\u115f\u1160\u2800\u3164\ufe0f\uffa0'


def short(name):
    """A name as a list shows it."""
    text = shown(name)
    return text if len(text) <= MAX_SHOWN else text[:MAX_SHOWN] + '…'


def shown(text):
    """Text of the server as it may be displayed: no control, direction or
    other invisible characters that could disguise a name."""
    def visible(char):
        code = ord(char)
        if char != ' ' and (unicodedata.category(char)[0] in 'CZ'
                            or char in BLANK):
            if 0xdc80 <= code <= 0xdcff:  # a byte that is not UTF-8
                return '\\x%02x' % (code - 0xdc00)
            return '\\u%04x' % code if code > 255 else '\\x%02x' % code
        return char

    return ''.join(map(visible, text))


def join(folder, name):
    if not listable(name):
        raise ValueError('unsafe name')
    return posixpath.join(folder, name)


def check_path(path):
    """An absolute path, never the root: for what changes or removes."""
    if not path.startswith('/') or '\0' in path \
            or posixpath.normpath(path).strip('/') == '':
        raise ValueError('unsafe path')
    if any(part in ('.', '..') for part in path.split('/')):
        raise ValueError('unsafe path')
    return path
