"""Folders that organize the sessions (no Gtk here).

A session keeps the name of its folder in its 'folder' field. The folders file
also lists them, so that empty folders exist and remember being collapsed.
"""

import json
import os

from ssh_sidebar_lib import store


def path_for(data_file):
    return os.path.join(os.path.dirname(data_file), 'ssh_folders.json')


def _listed(data_file):
    """{name key: {'name', 'collapsed'}} of the folders file, if readable."""
    try:
        with open(path_for(data_file), encoding='utf-8') as handle:
            data = json.load(handle)
    except (OSError, ValueError, RecursionError):
        return {}
    found = {}
    for item in data if isinstance(data, list) else []:
        name = item.get('name') if isinstance(item, dict) else None
        if isinstance(name, str) and name.strip():
            found.setdefault(store.name_key(name), {
                'name': name.strip(),
                'collapsed': item.get('collapsed') is True})
    return found


def load(data_file, sessions):
    """Every folder, sorted: the listed ones and those the sessions name."""
    found = _listed(data_file)
    for session in sessions:
        name = session['folder'].strip()
        if name:
            found.setdefault(store.name_key(name),
                             {'name': name, 'collapsed': False})
    return sorted(found.values(), key=lambda f: f['name'].casefold())


def _write(data_file, found):
    store.write(path_for(data_file), list(found.values()))


def find(data_file, name):
    """The folder with this name as it is written, or None."""
    key = store.name_key(name)
    return next((f['name'] for f in load(data_file, store.load(data_file))
                 if store.name_key(f['name']) == key), None)


def create(data_file, name):
    """Add an empty folder. False if the name is empty or already used."""
    name = name.strip()
    if not name or find(data_file, name):
        return False
    found = _listed(data_file)
    found[store.name_key(name)] = {'name': name, 'collapsed': False}
    _write(data_file, found)
    return True


def set_collapsed(data_file, name, collapsed):
    found = _listed(data_file)
    key = store.name_key(name)
    found.setdefault(key, {'name': name})['collapsed'] = collapsed
    _write(data_file, found)


def set_all_collapsed(data_file, collapsed, opened=None):
    """Close or open every folder; "opened" names one to leave open."""
    every = load(data_file, store.load(data_file))
    key = None if opened is None else store.name_key(opened)
    for folder in every:
        folder['collapsed'] = collapsed and store.name_key(folder['name']) != key
    _write(data_file, {store.name_key(f['name']): f for f in every})


def keep_one_open(data_file):
    """Close all but the first open folder."""
    every = load(data_file, store.load(data_file))
    opened = [f['name'] for f in every if not f['collapsed']]
    if len(opened) > 1:
        set_all_collapsed(data_file, True, opened[0])


def _refile(data_file, name, new_name):
    """Change the folder of every session of a folder."""
    sessions = store.load(data_file)
    key = store.name_key(name)
    changed = False
    for session in sessions:
        if session['folder'] and store.name_key(session['folder']) == key:
            session['folder'] = new_name
            changed = True
    if changed:
        store.save(data_file, sessions)


def rename(data_file, name, new_name):
    """False if the new name is empty or belongs to another folder."""
    new_name = new_name.strip()
    key, new_key = store.name_key(name), store.name_key(new_name)
    if not new_name or (new_key != key and find(data_file, new_name)):
        return False
    _refile(data_file, name, new_name)
    found = _listed(data_file)
    old = found.pop(key, {'collapsed': False})
    found[new_key] = {'name': new_name, 'collapsed': old['collapsed']}
    _write(data_file, found)
    return True


def delete(data_file, name):
    """Remove the folder; its sessions stay, without a folder."""
    _refile(data_file, name, '')
    found = _listed(data_file)
    if found.pop(store.name_key(name), None):
        _write(data_file, found)


def move(data_file, session_id, name):
    """Put a session in a folder ('' for none). True if it changed."""
    sessions = store.load(data_file)
    session = store.find(sessions, session_id)
    if not session or store.name_key(session['folder']) == store.name_key(name):
        return False
    session['folder'] = name
    store.save(data_file, sessions)
    return True
