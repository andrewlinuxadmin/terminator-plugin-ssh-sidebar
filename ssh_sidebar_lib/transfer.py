"""Import and export sessions as JSON (no Gtk).

An imported file is not trusted: each session is checked field by field, gets a
new id, and a saved password is never reused for a different destination.
"""

import json
import shlex

from ssh_sidebar_lib import migrate, store
from ssh_sidebar_lib.i18n import tr

FORMAT = 'terminator-ssh-sidebar'
VERSION = 1
# key in the JSON (and kind in the keyring) -> field saying one is saved
SECRETS = {'password': 'has_password', 'passphrase': 'has_passphrase'}
FIELDS = [key for key in store.DEFAULTS
          if key != 'id' and key not in SECRETS.values()]
# Fields that decide where the password would be sent
DESTINATION = ('host', 'user', 'port', 'identity', 'jump', 'options',
               'extra_args')


def build(sessions, lookup=None):
    """Build the JSON. With lookup(id, kind), include passwords in plain text.

    Returns (data, how many passwords were not found in the keyring).
    """
    exported, missing = [], 0
    for session in sessions:
        item = {key: session[key] for key in FIELDS}
        for kind, flag in SECRETS.items():
            if lookup and session[flag]:
                value = lookup(session['id'], kind)
                if value is None:
                    missing += 1
                else:
                    item[kind] = value
        exported.append(item)
    return {'format': FORMAT, 'version': VERSION,
            'config_format': migrate.FORMAT, 'sessions': exported}, missing


def parse_item(item):
    """(session, secrets) from an item of the file, or None."""
    if not isinstance(item, dict):
        return None
    session = store.new_session()
    for key in FIELDS:
        if key in item:
            if type(item[key]) is not type(store.DEFAULTS[key]):
                return None
            session[key] = item[key]
    session['name'] = session['name'].strip()
    session['folder'] = session['folder'].strip()
    if (session['x11'] not in ('', 'X', 'Y')
            or not all(isinstance(o, str) for o in session['options'])
            or store.validate(session)):
        return None
    try:
        shlex.split(session['extra_args'])
    except ValueError:
        return None
    secrets = {kind: item[kind] for kind in SECRETS
               if isinstance(item.get(kind), str) and item[kind]}
    return session, secrets


def _converted(data):
    """The sessions of an export, in the current format of the configuration."""
    sessions = data.get('sessions')
    since = data.get('config_format', 1)
    if isinstance(sessions, list) and type(since) is int and since >= 1:
        documents = {'ssh_servers.json': sessions}
        migrate.convert(documents, since)
        sessions = documents['ssh_servers.json']
    return sessions


def read(path):
    """Return (valid items, invalid count). ValueError if the file is unusable."""
    with open(path, encoding='utf-8', errors='replace') as handle:
        text = handle.read()
    damaged = 0
    try:
        data = json.loads(text)
        if isinstance(data, dict) and data.get('format') == FORMAT:
            data = _converted(data)
    except (ValueError, RecursionError):
        # Badly formatted: use the entries that can still be read
        data = [item for item in store.salvage(text) if parse_item(item)]
        damaged = 1  # reported as at least one invalid entry
        data = data or None
    if not isinstance(data, list):
        raise ValueError(tr('import_invalid_file'))
    parsed = [parse_item(item) for item in data]
    valid = [item for item in parsed if item]
    return valid, len(parsed) - len(valid) + damaged


def plan(existing, items, decide):
    """Settle repeated names.

    decide(name) returns 'replace', 'ignore' or None (cancel everything).
    Returns (actions, ignored count), or None if cancelled. Each action is
    (new session, secrets, replaced session or None).
    """
    saved = {}
    for session in existing:
        saved.setdefault(store.name_key(session['name']), session)
    actions, ignored = {}, 0
    for session, secrets in items:
        key = store.name_key(session['name'])
        old = saved.get(key)
        if old or key in actions:
            answer = decide(session['name'])
            if answer is None:
                return None
            if answer != 'replace':
                ignored += 1
                continue
        if old and not session['folder']:  # stays where the user put it
            session = dict(session, folder=old['folder'])
        actions[key] = (session, secrets, old)
    return list(actions.values()), ignored


def same_destination(first, second):
    return all(first[key] == second[key] for key in DESTINATION)


def apply(path, actions, vault):
    """Write the actions. Returns counts of what happened."""
    store.load(path)  # unreadable file: stop before touching the keyring
    done = {'added': 0, 'replaced': 0, 'dropped': 0, 'failed': 0}
    result = []
    for session, secrets, old in actions:
        session = dict(session)
        if old:
            session['id'] = old['id']
        for kind, flag in SECRETS.items():
            session[flag] = False
            had = bool(old and old[flag])
            if kind in secrets:
                try:
                    vault.store(
                        session['id'], kind,
                        tr('vault_label_' + kind, name=session['name']),
                        secrets[kind])
                    session[flag] = True
                except Exception:  # keyring locked, refused etc.
                    done['failed'] += 1
                    session[flag] = had and same_destination(old, session)
            elif had and same_destination(old, session):
                session[flag] = True
            elif had:
                done['dropped'] += 1
                try:
                    vault.clear(session['id'], kind)
                except Exception:
                    pass  # left orphaned in the keyring, but no longer used
        done['replaced' if old else 'added'] += 1
        result.append(session)
    ids = {session['id'] for session in result}
    others = [s for s in store.load(path) if s['id'] not in ids]
    store.save(path, others + result)
    return done
