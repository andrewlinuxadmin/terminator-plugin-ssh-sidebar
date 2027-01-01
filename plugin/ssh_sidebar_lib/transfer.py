"""Import and export sessions as JSON (no Gtk).

An imported file is not trusted: each session is checked field by field, gets a
new id, and a saved password is never reused for a different destination,
whether the import changes the session or the folders it is in.
"""

import contextlib
import json
import shlex

from ssh_sidebar_lib import destination, folders, migrate, risk, store
from ssh_sidebar_lib.i18n import tr

FORMAT = 'terminator-ssh-sidebar'
VERSION = 1
# key in the JSON (and kind in the keyring) -> field saying one is saved
SECRETS = {'password': 'has_password', 'passphrase': 'has_passphrase'}
FIELDS = [key for key in store.DEFAULTS
          if key != 'id' and key not in SECRETS.values()]


def folder_defaults(path, sessions):
    """[{name, defaults}] of the folders of the sessions that have defaults."""
    used = {folders.key(part) for s in sessions
            for part in folders.chain(folders.clean(s['folder']))}
    return [{'name': f['name'], 'defaults': f['defaults']}
            for f in folders.load(path, sessions)
            if f['defaults'] and folders.key(f['name']) in used]


def read_folder_defaults(source):
    """[(folder, defaults)] that the file gives; [] if it has none."""
    try:
        with open(source, encoding='utf-8', errors='replace') as handle:
            data = json.load(handle)
        entries = list(data['folders'])
    except (OSError, ValueError, KeyError, TypeError, RecursionError):
        return []
    return [(folders.clean(e['name']), e['defaults']) for e in entries
            if isinstance(e, dict) and isinstance(e.get('name'), str)
            and isinstance(e.get('defaults'), dict)]


def _strings(defaults):
    options = defaults.get('options')
    if not isinstance(options, list):
        return []
    return [o for o in options if isinstance(o, str)]


def folder_exposures(entries):
    """[(folder, parts that would open this computer to the server)]."""
    return [(name, parts) for name, parts in (
        (name, risk.exposed({'options': _strings(defaults)}))
        for name, defaults in entries) if parts]


def folder_commands(entries):
    """[(folder, parts that would run or load something on this computer)]."""
    found = []
    for name, defaults in entries:
        parts = risk.found({'options': _strings(defaults)})
        if parts:
            found.append((name, parts))
    return found


def new_defaults(entries, path, safe=False, private=False):
    """[(folder, defaults, does the folder exist?)] that an import would set.

    Only for folders that have none. safe leaves out the options that run
    programs here. Ask before the sessions are imported: they create folders.
    """
    found = []
    for name, defaults in entries:
        name = folders.clean(name)
        if safe and isinstance(defaults.get('options'), list):
            part = risk.removed({'options': _strings(defaults)})
            if private:
                part = risk.unexposed(part)
            defaults = dict(defaults, options=part['options'])
        defaults = folders.usable(defaults)
        if (name and defaults and not folders.check_defaults(defaults)
                and not folders.own_defaults(path, name)):
            found.append((name, defaults, bool(folders.find(path, name))))
    return found


def describe_defaults(defaults):
    """One line that shows everything a folder would give."""
    return ', '.join(
        ['%s: %s' % (tr(key).split(' (')[0],
                     tr('sftp_' + value) if key in ('sftp', 'follow') else value)
         for key, value in defaults.items() if key != 'options']
        + ['-o ' + option for option in defaults.get('options', [])])


class _NoVault:
    """For trying an import: the keyring is left alone."""

    def store(self, *_args):
        pass

    def clear(self, *_args):
        pass


def forgotten(path, actions, defaults=()):
    """The names of the sessions whose saved secrets apply() would forget."""
    with destination.trial(path) as copy:
        return apply(copy, actions, _NoVault(), defaults)['forgotten']


def build(sessions, lookup=None, folder_list=()):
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
            'config_format': migrate.FORMAT, 'sessions': exported,
            **({'folders': list(folder_list)} if folder_list else {})}, missing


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
    session['folder'] = folders.clean(session['folder'])
    if (session['x11'] not in ('', 'X', 'Y')
            or session['sftp'] not in store.SFTP
            or session['follow'] not in store.SFTP
            or not all(isinstance(o, str) and risk.option_name(o)
                       for o in session['options'])
            or store.validate(session) or risk.bad_names(session)):
        return None
    try:
        if ('', ) in [(v,) for _f, v in risk.parse(session['extra_args'])]:
            return None
    except ValueError:
        return None
    secrets = {kind: item[kind] for kind in SECRETS
               if isinstance(item.get(kind), str) and item[kind]}
    return session, secrets


# What the releases up to 0.3.0 wrote in every session of an export
FIELDS_1 = frozenset("""name folder description host port user identity x11
    agent compress verbose jump keepalive local_forwards remote_forwards
    dynamic_forwards options extra_args remote_command after_command""".split())


def _released_before_2(sessions):
    """Is it an export of 0.3.0 or older? A file written by hand rarely has
    every field, and an export of today says its format."""
    return isinstance(sessions, list) and bool(sessions) and all(
        isinstance(s, dict) and FIELDS_1 <= set(s)
        and not set(s) & {'profile', 'color', 'favorite'} for s in sessions)


def _converted(data):
    """The sessions of an export, in the current format of the configuration.

    A file that does not say its format is taken as written by hand today.
    """
    sessions = data.get('sessions')
    since = data.get('config_format')
    if since is None:
        since = 1 if _released_before_2(sessions) else migrate.FORMAT
    if isinstance(sessions, list) and type(since) is int and since >= 1:
        documents = {'ssh_servers.json': sessions}
        migrate.convert(documents, since)
        sessions = documents['ssh_servers.json']
    return sessions


def _label(item, number):
    name = item.get('name') or item.get('host') if isinstance(item, dict) else None
    return name if isinstance(name, str) else '#%d' % number


def read(path, skipped=None):
    """Return (valid items, invalid count). ValueError if the file is unusable.

    The names of the invalid ones are appended to "skipped".
    """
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
    if skipped is not None:
        skipped += [_label(item, number)
                    for number, (item, found) in enumerate(zip(data, parsed), 1)
                    if not found]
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


def _write(path, result, defaults, lost=None):
    """Put the sessions and folder settings in the files, without "lost"."""
    lost = lost or {}
    ids = {session['id'] for session in result}
    with store.lock(path):
        others = [s for s in store.load(path) if s['id'] not in ids]
        sessions = others + [dict(session) for session in result]
        for session in sessions:
            for kind in lost.get(session['id'], ()):
                session[SECRETS[kind]] = False
        store.save(path, sessions)
    for name, values, _exists in defaults:
        if not folders.find(path, name):
            folders.create(path, name)
        folders.set_defaults(path, name, values)


def apply(path, actions, vault, defaults=()):
    """Write the actions, then give the folders in "defaults" their settings.

    defaults: what new_defaults() returned. Returns counts of what happened.
    """
    store.load(path)  # unreadable file: stop before touching the keyring
    done = {'added': 0, 'replaced': 0, 'dropped': 0, 'failed': 0,
            'forgotten': []}  # names of the sessions that lost a secret
    before = destination.snapshot(path)
    result, supplied, previous = [], set(), []
    for session, secrets, old in actions:
        session = dict(session)
        if old:
            session['id'] = old['id']
            with contextlib.suppress(Exception):
                previous.append((session, destination.remember(
                    vault, old, secrets)))
        for kind, flag in SECRETS.items():
            session[flag] = bool(old and old[flag])
            if kind in secrets:
                try:
                    vault.store(
                        session['id'], kind,
                        tr('vault_label_' + kind, name=session['name']),
                        secrets[kind])
                    session[flag] = True
                    supplied.add((session['id'], kind))
                except Exception:  # keyring locked, refused etc.
                    done['failed'] += 1
        done['replaced' if old else 'added'] += 1
        result.append(session)
    # Saved secrets that the file did not bring must not follow a new address.
    # They stop being used before anything is written: an import may fail or be
    # interrupted halfway
    with destination.trial(path) as copy:
        _write(copy, result, defaults)
        moved = destination.moved(copy, before)
    lost = {}  # id -> the kinds to forget
    for session in moved:
        kinds = [kind for kind, flag in SECRETS.items()
                 if session[flag] and (session['id'], kind) not in supplied]
        if kinds:
            lost[session['id']] = kinds
            done['dropped'] += len(kinds)
            done['forgotten'].append(session['name'])
    try:
        _write(path, result, defaults, lost)
    except BaseException:
        for session, values in previous:
            destination.put_back(
                vault, session['id'], values,
                lambda kind: tr('vault_label_' + kind, name=session['name']))
        raise
    for session_id, kinds in lost.items():
        for kind in kinds:
            try:
                vault.clear(session_id, kind)
            except Exception:  # left in the keyring, but no longer used
                done['failed'] += 1
    return done
