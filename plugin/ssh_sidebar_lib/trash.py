"""Removed sessions, so that they can be brought back (no Gtk here).

Their passwords are deleted from the keyring when they are removed, so a
restored session comes without them.
"""

import json
import os
import time

from ssh_sidebar_lib import files
from ssh_sidebar_lib import folders, settings, store

FILE = 'ssh_trash.json'
KEPT = 100
TIME = '%Y-%m-%d %H:%M'


def _path(data_file):
    return os.path.join(os.path.dirname(data_file), FILE)


def _age_in_days(removed):
    try:
        then = time.mktime(time.strptime(removed, TIME))
    except (ValueError, OverflowError):
        return 0  # cannot tell: keep it
    return (time.time() - then) / 86400


def purge(data_file):
    """Delete for good what is older than the preference allows.

    Does nothing unless the user turned it on. Returns how many were deleted.
    Failing to do so must not stop whatever is being done.
    """
    preferences = settings.load(os.path.dirname(data_file))
    if not preferences['trash_purge']:
        return 0
    try:
        with store.lock(data_file):
            entries = load(data_file)
            kept = [e for e in entries
                    if _age_in_days(e['removed']) < preferences['trash_days']]
            if len(kept) < len(entries):
                store.write(_path(data_file), kept)
            return len(entries) - len(kept)
    except OSError:
        return 0


def _settings_of(data_file, folder):
    """{folder: defaults} of the folder and those above it."""
    found = {part: folders.own_defaults(data_file, part)
             for part in folders.chain(folders.clean(folder))}
    return {name: values for name, values in found.items() if values}


def load(data_file):
    """[{'removed': time, 'session': {...}}], the last removed first."""
    try:
        with open(_path(data_file), encoding='utf-8') as handle:
            data = json.load(handle)
    except (OSError, ValueError, RecursionError):
        return []
    return [e for e in data if isinstance(e, dict)
            and isinstance(e.get('removed'), str)
            and isinstance(e.get('session'), dict)
            and isinstance(e['session'].get('name'), str)
            and isinstance(e['session'].get('id'), str)
            ] if isinstance(data, list) else []


@store.locked
def remove(data_file, session_ids):
    """Take the sessions out of the file and keep them here."""
    wanted = set(session_ids)
    sessions = store.load(data_file)
    now = time.strftime(TIME)
    gone = [{'removed': now, 'session': s,
             'folders': _settings_of(data_file, s['folder'])}
            for s in sessions if s['id'] in wanted]
    if not gone:
        return 0
    # Kept first: a failure in between must not lose them
    # The limit drops old entries only, never what is being removed now
    store.write(_path(data_file),
                (gone + load(data_file))[:max(KEPT, len(gone))])
    store.save(data_file, [s for s in sessions if s['id'] not in wanted])
    purge(data_file)
    return len(gone)


def free_name(sessions, name):
    """The name, or "name (2)" and so on if it is taken."""
    taken = {store.name_key(s['name']) for s in sessions}
    result, number = name, 1
    while store.name_key(result) in taken:
        number += 1
        result = '%s (%d)' % (name, number)
    return result


@store.locked
def restore(data_file, session_ids):
    """Put them back. Returns the names they got."""
    wanted = set(session_ids)
    sessions = store.load(data_file)
    ids = {s['id'] for s in sessions}
    left, names, lost = [], [], {}
    for entry in load(data_file):
        old = entry['session']
        if old['id'] not in wanted or old['id'] in ids:
            left.append(entry)
            continue
        session = dict(store.new_session(), **{
            k: v for k, v in old.items()
            if k in store.DEFAULTS and type(v) is type(store.DEFAULTS[k])})
        session['has_password'] = session['has_passphrase'] = False
        session['name'] = free_name(sessions, session['name'])
        if store.validate(session):
            left.append(entry)
            continue
        kept = entry.get('folders')
        if files.damaged(folders.path_for(data_file), list):
            kept = None  # the folders file cannot be rewritten now
        for name, values in (kept.items() if isinstance(kept, dict) else ()):
            if (isinstance(values, dict) and not folders.find(data_file, name)
                    and not folders.check_defaults(values)):
                lost[name] = values
        sessions.append(session)
        ids.add(session['id'])
        names.append(session['name'])
    store.save(data_file, sessions)
    # A folder deleted meanwhile comes back with the settings it had
    for name in sorted(lost):
        folders.create(data_file, name)
        folders.set_defaults(data_file, name, lost[name])
    store.write(_path(data_file), left)
    return names


@store.locked
def delete(data_file, session_ids=None):
    """Delete for good: the given ones, or all. Returns how many."""
    entries = load(data_file)
    left = [] if session_ids is None else [
        e for e in entries if e['session']['id'] not in set(session_ids)]
    store.write(_path(data_file), left)
    return len(entries) - len(left)
