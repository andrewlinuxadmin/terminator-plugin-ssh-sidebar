"""Read, write and validate ssh_servers.json (no passwords)."""

import json
import os
import tempfile
import uuid

from ssh_sidebar_lib.i18n import tr

DEFAULTS = {
    'id': '',
    'name': '',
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
    'has_password': False,
    'has_passphrase': False,
}


def new_session():
    session = dict(DEFAULTS, id=uuid.uuid4().hex)
    session['options'] = []
    return session


def load(path):
    """Return the list of sessions. ValueError if the file is invalid."""
    try:
        with open(path, encoding='utf-8') as handle:
            data = json.load(handle)
    except FileNotFoundError:
        return []
    if not isinstance(data, list) or not all(isinstance(s, dict) for s in data):
        raise ValueError(tr('invalid_file_title') + ': ' + path)
    sessions = []
    for item in data:
        session = dict(DEFAULTS, **item)
        session['id'] = session['id'] or uuid.uuid4().hex
        sessions.append(session)
    return sessions


def save(path, sessions):
    """Write atomically, readable by the owner only."""
    folder = os.path.dirname(path)
    os.makedirs(folder, exist_ok=True)
    fd, temporary = tempfile.mkstemp(dir=folder, prefix='.ssh_servers-')
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as handle:
            json.dump(sessions, handle, ensure_ascii=False, indent=2)
            handle.write('\n')
        os.replace(temporary, path)
    except BaseException:
        os.unlink(temporary)
        raise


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
    texts = [v for v in session.values() if isinstance(v, str)]
    if any(ord(c) < 32 or ord(c) == 127 for t in texts + session['options']
           for c in t):
        return tr('v_control')
    for option in session['options']:
        if '=' not in option:
            return tr('v_option', option=option)
    return None
