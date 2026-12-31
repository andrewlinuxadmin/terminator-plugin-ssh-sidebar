"""Read, write and validate ssh_servers.json (no passwords)."""

import json
import os
import tempfile
import time
import uuid

from ssh_sidebar_lib.i18n import tr

DEFAULTS = {
    'id': '',
    'name': '',
    'folder': '',           # '' is no folder
    'description': '',      # free text, may have several lines
    'host': '',
    'port': '',
    'user': '',
    'identity': '',
    'x11': '',              # '', 'X' (-X) or 'Y' (-Y)
    'agent': False,         # -A
    'compress': False,      # -C
    'verbose': False,       # -v
    'jump': '',             # -J
    'keepalive': '',        # -o ServerAliveInterval=
    'local_forwards': '',   # -L, space separated
    'remote_forwards': '',  # -R
    'dynamic_forwards': '',  # -D
    'options': [],          # -o Key=value
    'extra_args': '',
    'remote_command': '',
    'after_command': '',    # run, then keep the shell
    'has_password': False,
    'has_passphrase': False,
}


def new_session():
    session = dict(DEFAULTS, id=uuid.uuid4().hex)
    session['options'] = []
    return session


MAX_FAILURES = 1000


def salvage(text):
    """The JSON objects that can still be read from a badly formatted text."""
    decoder = json.JSONDecoder()
    found, failures = [], 0
    start = text.find('{')
    while start >= 0 and failures < MAX_FAILURES:
        try:
            value, end = decoder.raw_decode(text, start)
            found.append(value)
        except ValueError:
            end = start + 1
            failures += 1
        except RecursionError:
            break  # absurdly nested: not a sessions file, do not freeze on it
        start = text.find('{', end)
    return found


def _session_from(item):
    """The session described by an entry of the file, or None."""
    if not isinstance(item, dict):
        return None
    # null is the same as absent; numbers are accepted for the numeric fields
    session = dict(new_session(), id='')
    session.update((k, v) for k, v in item.items() if v is not None)
    for key in ('port', 'keepalive'):
        if type(session[key]) is int:
            session[key] = str(session[key])
    if any(type(session[key]) is not type(default)
           for key, default in DEFAULTS.items()):
        return None
    if (session['x11'] not in ('', 'X', 'Y')
            or not all(isinstance(o, str) for o in session['options'])
            or validate(session)):
        return None
    return session


def read_file(path):
    """(sessions, ignored entries, badly formatted?) from the file.

    Wrong content never raises: what can be understood is used. OSError if the
    file exists but cannot be read.
    """
    try:
        with open(path, encoding='utf-8', errors='replace') as handle:
            text = handle.read()
    except FileNotFoundError:
        return [], [], False
    try:
        data = json.loads(text)
        damaged = not isinstance(data, list)
    except (ValueError, RecursionError):
        data, damaged = None, bool(text.strip())
    if isinstance(data, dict):  # a single entry, or wrapped like an export
        wrapped = data.get('sessions')
        items = wrapped if isinstance(wrapped, list) else [data]
    else:
        items = data if isinstance(data, list) else salvage(text)
    damaged = damaged or '\ufffd' in text

    sessions, ignored, ids = [], [], set()
    for item in items:
        session = _session_from(item)
        if not session:
            ignored.append(item)
            continue
        if not session['id'] or session['id'] in ids:
            # Derived from the content, so it is the same on every load
            seed = json.dumps([len(sessions), item], sort_keys=True)
            session['id'] = uuid.uuid5(uuid.NAMESPACE_OID, seed).hex
        ids.add(session['id'])
        sessions.append(session)
    return sessions, ignored, damaged


def load(path):
    """The valid sessions of the file."""
    return read_file(path)[0]


def _keep_copy(path):
    """Copy a badly formatted file aside before it is rewritten."""
    prefix = '%s.broken-%s-' % (os.path.basename(path),
                                time.strftime('%Y%m%d-%H%M%S'))
    with open(path, 'rb') as source:
        content = source.read()
    fd, _copy = tempfile.mkstemp(dir=os.path.dirname(path), prefix=prefix)
    with os.fdopen(fd, 'wb') as handle:
        handle.write(content)


def save(path, sessions):
    """Replace the sessions of the file without losing what was not understood.

    Ignored entries are written back, and a badly formatted file is copied to
    <name>.broken-<time>-* first.
    """
    _sessions, ignored, damaged = read_file(path)
    if damaged:
        _keep_copy(path)
    write(path, list(sessions) + ignored)


def write(path, data):
    """Write JSON atomically, readable by the owner only."""
    folder = os.path.dirname(path)
    os.makedirs(folder, exist_ok=True)
    fd, temporary = tempfile.mkstemp(dir=folder, prefix='.ssh_servers-')
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as handle:
            json.dump(data, handle, ensure_ascii=False, indent=2)
            handle.write('\n')
        os.replace(temporary, path)
    except BaseException:
        os.unlink(temporary)
        raise


def address(session):
    text = session['host']
    if session['user']:
        text = session['user'] + '@' + text
    if session['port']:
        text += ':' + session['port']
    return text


def matches(session, words):
    """Are all the words somewhere in the name, address or folder?"""
    text = ' '.join((session['name'], address(session), session['folder'],
                     session['description'])).casefold()
    return all(word in text for word in words)


def find(sessions, session_id):
    return next((s for s in sessions if s['id'] == session_id), None)


def name_key(name):
    """Names differing only in case or surrounding spaces are the same."""
    return name.strip().casefold()


def name_taken(sessions, session):
    """Does another session (different id) already use this name?"""
    key = name_key(session['name'])
    return any(s['id'] != session['id'] and name_key(s['name']) == key
               for s in sessions)


def validate(session):
    """Return the message for the first problem, or None."""
    if not session['name'].strip():
        return tr('v_name')
    if not session['host']:
        return tr('v_host')
    for key, label in (('host', 'host'), ('user', 'user')):
        value = session[key]
        if value.startswith('-') or any(c.isspace() for c in value):
            return tr('v_prefix', field=tr(label))
    if '@' in session['host']:
        return tr('v_user_in_host')
    for key, label in (('port', 'port'), ('keepalive', 'keepalive')):
        value = session[key]
        if value and not (value.isdigit() and 0 < int(value) <= 65535):
            return tr('v_number', field=tr(label))
    # A control character would be taken by the shell as Enter etc.
    # (the description never reaches the shell and may have lines and tabs)
    texts = [v.replace('\n', ' ').replace('\t', ' ') if k == 'description'
             else v for k, v in session.items() if isinstance(v, str)]
    if any(ord(c) < 32 or ord(c) == 127 for t in texts + session['options']
           for c in t):
        return tr('v_control')
    if session['after_command'] and session['remote_command']:
        return tr('v_both_commands')
    for option in session['options']:
        if '=' not in option:
            return tr('v_option', option=option)
    return None
