"""Where a saved password would be sent (no Gtk here).

A password belongs to the destination it was typed for. Anything that changes
the effective destination of a session with a saved secret (editing it, moving
it, its folders, an import) must keep or forget that secret on purpose.
"""

import contextlib
import os
import shutil
import tempfile

from ssh_sidebar_lib import folders, store

# What decides where the password goes and who is in the middle
FIELDS = ('host', 'user', 'port', 'identity', 'jump', 'options', 'extra_args')
SECRETS = ('password', 'passphrase')  # as the keyring calls them
FILES = ('ssh_servers.json', 'ssh_folders.json')


def of(path, session, listed=None):
    """The effective destination of the session, to compare."""
    effective = folders.effective(path, session, listed)
    return tuple(effective[key] for key in FIELDS)


def has_secret(session):
    return any(session['has_' + kind] for kind in SECRETS)


def snapshot(path):
    """{id: destination} of the sessions that have a saved secret."""
    return {s['id']: of(path, s) for s in store.load(path) if has_secret(s)}


def moved(path, before):
    """The sessions with a secret that now go elsewhere than in "before"."""
    return [s for s in store.load(path) if s['id'] in before
            and has_secret(s) and of(path, s) != before[s['id']]]


@contextlib.contextmanager
def trial(path):
    """A copy of the data file and its folders, to try a change on."""
    with tempfile.TemporaryDirectory() as folder:
        source = os.path.dirname(os.path.abspath(path))
        copy = os.path.join(folder, os.path.basename(path))
        with store.lock(path):
            for name, target in ((os.path.basename(path), copy),
                                 (FILES[1], folders.path_for(copy))):
                with contextlib.suppress(FileNotFoundError):
                    shutil.copyfile(os.path.join(source, name), target)
        yield copy


def affected(path, operation):
    """The sessions whose secret operation(data_file) would send elsewhere."""
    before = snapshot(path)
    if not before:
        return []

    def goes(source):
        return {s['id']: store.address(folders.effective(source, s))
                for s in store.load(source)}

    was = goes(path)
    with trial(path) as copy:
        operation(copy)
        now = goes(copy)
        # "was" and "goes": where, to say it to the user
        return [dict(s, was=was.get(s['id'], ''), goes=now[s['id']])
                for s in moved(copy, before)]


def remember(vault, session, kinds):
    """The secrets of the session in the keyring, to put back if a save fails.

    One that cannot be read is left out: it is then not touched afterwards.
    """
    found = {}
    for kind in kinds:
        if not session['has_' + kind]:
            found[kind] = None
            continue
        with contextlib.suppress(Exception):
            value = vault.lookup(session['id'], kind)
            if value is not None:  # nothing may mean the access was refused
                found[kind] = value
    return found


def put_back(vault, session_id, previous, label):
    """Undo the changes to the keyring. label(kind) names a restored secret."""
    for kind, value in previous.items():
        with contextlib.suppress(Exception):  # the first error is what counts
            if value is None:
                vault.clear(session_id, kind)
            else:
                vault.store(session_id, kind, label(kind), value)


def forget(path, ids, vault, keep=frozenset()):
    """Delete the saved secrets of these sessions.

    The sessions stop using the secrets first, so that nothing interrupted can
    leave one going to the new address. The keyring comes then, without the
    lock: it may wait for the user. If it refuses, the error is raised. keep: (id, kind) of secrets just given for the new
    destination.
    """
    wanted = set(ids)
    refused, used = None, []
    with store.lock(path):
        sessions = store.load(path)
        for session in sessions:
            if session['id'] in wanted:
                for kind in SECRETS:
                    if (session['has_' + kind]
                            and (session['id'], kind) not in keep):
                        session['has_' + kind] = False
                        used.append((session['id'], kind))
        store.save(path, sessions)
    for session_id, kind in used:
        try:
            vault.clear(session_id, kind)
        except Exception as ex:
            refused = ex
    if refused:
        raise refused
