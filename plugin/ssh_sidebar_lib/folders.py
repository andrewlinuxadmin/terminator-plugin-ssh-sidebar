"""Folders that organize the sessions (no Gtk here).

A session keeps the path of its folder in its 'folder' field; "/" separates the
levels. The folders file also lists them, so that empty folders exist, remember
being collapsed and hold the defaults of their sessions.
"""

import json
import os
import re

from ssh_sidebar_lib import files, risk, store
from ssh_sidebar_lib.i18n import tr

# Fields a folder can give to the sessions that leave them empty
# Written beside "defaults" in the file (see _listed)
OUTSIDE = ('sftp', 'follow')
DEFAULT_FIELDS = ('user', 'port', 'identity', 'jump', 'profile', 'color',
                  'sftp', 'follow')
# What a field and a -o option both set, so that the nearest one counts
FIELD_KEYS = {'user': 'user', 'port': 'port', 'jump': 'proxy'}
# Options that add up instead of replacing each other
CUMULATIVE = ('identityfile', 'certificatefile', 'localforward',
              'remoteforward', 'dynamicforward', 'sendenv')


def path_for(data_file):
    return os.path.join(os.path.dirname(data_file), 'ssh_folders.json')


clean = store.clean_folder


def parent(name):
    return name.rpartition('/')[0]


def leaf(name):
    return name.rpartition('/')[2]


def depth(name):
    """0 for no folder, 1 for a folder at the top."""
    return name.count('/') + 1 if name else 0


def chain(name):
    """The folder and those above it, the topmost first."""
    parts = name.split('/') if name else []
    return ['/'.join(parts[:n]) for n in range(1, len(parts) + 1)]


def key(name):
    return store.name_key(clean(name))


def inside(name, folder):
    """Is name the folder itself or one below it?"""
    return key(name) == key(folder) or key(name).startswith(key(folder) + '/')


def _defaults(value):
    if not isinstance(value, dict):
        return {}
    if type(value.get('port')) is int:  # written by hand
        value = dict(value, port=str(value['port']))
    value = {k: v.strip() if isinstance(v, str) else v
             for k, v in value.items()}
    found = {k: v for k, v in value.items()
             if k in DEFAULT_FIELDS and isinstance(v, str) and v
             and not (k in OUTSIDE and v not in store.SFTP)
             and not (k == 'jump' and risk.BAD_JUMP.search(v))}
    options = value.get('options')
    if isinstance(options, list):
        options = [o.strip() for o in options
                   if isinstance(o, str) and o.strip()]
        if options:
            found['options'] = options
    return found


def option_key(option):
    """What a "Key=value" sets; ProxyJump and ProxyCommand exclude each other."""
    name = re.split(r'[\s=]', option.strip(), maxsplit=1)[0].lower()
    return 'proxy' if name in ('proxyjump', 'proxycommand') else name


# ssh flags of the extra arguments that set what a folder may also set
FLAG_KEYS = {'p': 'port', 'l': 'user', 'J': 'proxy'}


def claimed(values):
    """What these fields, options and extra arguments settle."""
    keys = {FIELD_KEYS[f] for f in FIELD_KEYS if values.get(f)}
    keys.update(option_key(o) for o in values.get('options') or [])
    for flag, value in risk.flags(values.get('extra_args', '')):
        if flag in FLAG_KEYS:
            keys.add(FLAG_KEYS[flag])
        elif flag == 'o':
            keys.add(option_key(value))
    return keys - set(CUMULATIVE)


def _jumps_through(jump, host):
    """Is host one of the hops of "[user@]host[:port],..."?"""
    for hop in jump.split(','):
        hop = hop.strip()
        if hop.startswith('ssh://'):
            hop = hop[len('ssh://'):].rstrip('/')
        hop = hop.rsplit('@', 1)[-1]
        if hop.startswith('['):
            hop = hop[1:].partition(']')[0]
        elif hop.count(':') == 1:
            hop = hop.partition(':')[0]
        if host and hop.casefold() == host.casefold():
            return True
    return False


def _through_itself(option, host):
    name, _, value = option.partition('=')
    return name.strip().lower() == 'proxyjump' and _jumps_through(value, host)


def _listed(data_file):
    """{key: {'name', 'collapsed', 'defaults'}} of the folders file."""
    try:
        with open(path_for(data_file), encoding='utf-8') as handle:
            data = json.load(handle)
    except (OSError, ValueError, RecursionError):
        return {}
    found = {}
    for item in data if isinstance(data, list) else []:
        name = item.get('name') if isinstance(item, dict) else None
        if isinstance(name, str) and clean(name):
            defaults = _defaults(item.get('defaults'))
            # Written beside "defaults": releases up to 0.6.0 would take an
            # unknown default for a damaged file and stop using all of them
            defaults.update(_defaults({k: item.get(k) for k in OUTSIDE}))
            found.setdefault(key(name), {
                'name': clean(name),
                'collapsed': item.get('collapsed') is True,
                'defaults': defaults})
    return found


def load(data_file, sessions):
    """Every folder, each followed by those inside it, in name order."""
    found = _listed(data_file)
    named = [f['name'] for f in found.values()]
    named += [clean(s['folder']) for s in sessions]
    for name in named:
        for part in chain(name):
            found.setdefault(store.name_key(part), {
                'name': part, 'collapsed': False, 'defaults': {}})
    return sorted(found.values(),
                  key=lambda f: f['name'].casefold().split('/'))


def _write(data_file, found):
    """ValueError if the file there cannot be understood: rewriting it would
    lose the settings, and with them where saved passwords are sent."""
    path = path_for(data_file)
    if files.damaged(path, list):
        raise ValueError(tr('folders_damaged', file=os.path.basename(path)))
    if _lossy(path):
        files.keep_copy(path)
    data = [_stored(f) for f in found.values()]
    store.write(path_for(data_file), data)


def _stored(folder):
    """The folder as it is written to the file."""
    entry = {'name': folder['name'], 'collapsed': folder['collapsed']}
    defaults = dict(folder.get('defaults') or {})
    outside = {k: defaults.pop(k) for k in OUTSIDE if k in defaults}
    if defaults:
        entry['defaults'] = defaults
    entry.update(outside)
    return entry


def _lossy(path):
    """Does the file have folder settings that reading it drops?"""
    try:
        with open(path, encoding='utf-8') as handle:
            items = json.load(handle)
    except (OSError, ValueError, RecursionError):
        return False
    for item in items if isinstance(items, list) else []:
        defaults = item.get('defaults') if isinstance(item, dict) else None
        if defaults is None:
            continue
        if not isinstance(defaults, dict):
            return True
        kept = _defaults(defaults)
        options = defaults.get('options', [])
        if (set(defaults) - {'options'} - set(kept)
                or not isinstance(options, list)
                or not all(isinstance(o, str) for o in options)):
            return True
    return False


def unreliable(data_file):
    """Is there a folders file whose settings cannot all be known?"""
    path = path_for(data_file)
    if not os.path.lexists(path):
        return False
    try:
        with open(path, 'rb') as handle:
            empty = not handle.read(64).strip()
    except OSError:
        return True
    return empty or files.damaged(path, list) or _lossy(path)


def _every(data_file):
    """{key: folder} of all folders, also those only the sessions name."""
    return {key(f['name']): f
            for f in load(data_file, store.load(data_file))}


def _check_name(name):
    if any(ord(c) < 32 or ord(c) == 127 for c in name):
        raise ValueError(tr('v_control'))


def find(data_file, name):
    """The folder with this path as it is written, or None."""
    found = _every(data_file).get(key(name))
    return found['name'] if found else None


@store.locked
def create(data_file, name):
    """Add an empty folder. False if the name is empty or already used.

    ValueError for control characters.
    """
    _check_name(name)
    name = clean(name)
    if not name or find(data_file, name):
        return False
    above = find(data_file, parent(name)) if parent(name) else None
    if above:  # as it is already written
        name = above + '/' + leaf(name)
    found = _listed(data_file)
    found[key(name)] = {'name': name, 'collapsed': False, 'defaults': {}}
    _write(data_file, found)
    return True


@store.locked
def set_collapsed(data_file, name, collapsed):
    found = _listed(data_file)
    every = _every(data_file)
    folder = found.setdefault(key(name), every.get(key(name)) or {
        'name': clean(name), 'defaults': {}})
    folder['collapsed'] = collapsed
    _write(data_file, found)


@store.locked
def set_all_collapsed(data_file, collapsed, opened=None):
    """Close or open every folder; "opened" stays open, with those above it."""
    every = _every(data_file)
    keep = {key(part) for part in chain(clean(opened or ''))}
    for folder_key, folder in every.items():
        folder['collapsed'] = collapsed and folder_key not in keep
    _write(data_file, every)


@store.locked
def keep_one_open(data_file):
    """Leave open a single branch: the first open folder at each level."""
    every = load(data_file, store.load(data_file))
    branch = ''
    for folder in every:  # parents come before what they contain
        if not folder['collapsed'] and parent(folder['name']).casefold() == \
                branch.casefold():
            branch = folder['name']
    if any(not f['collapsed'] for f in every):
        set_all_collapsed(data_file, True, branch)


def _move_tree(data_file, old, new):
    """Rename the folder "old" and what is inside; new '' is no folder."""
    depth_old = depth(old)

    def renamed(name):
        return clean('/'.join([new] + name.split('/')[depth_old:]))

    sessions = store.load(data_file)
    changed = False
    for session in sessions:
        if session['folder'] and inside(session['folder'], old):
            session['folder'] = renamed(clean(session['folder']))
            changed = True
    if changed:
        store.save(data_file, sessions)
    found = _listed(data_file)
    moved = [found.pop(k) for k in list(found)
             if inside(found[k]['name'], old)]
    for folder in moved:
        folder['name'] = renamed(folder['name'])
        if folder['name']:
            kept = found.setdefault(key(folder['name']), folder)
            kept['name'] = folder['name']
    _write(data_file, found)


@store.locked
def rename(data_file, name, new_name):
    """Rename or move. False if the new path is empty, taken or inside."""
    _check_name(new_name)
    new_name = clean(new_name)
    if not new_name or (key(new_name) != key(name) and (
            find(data_file, new_name) or inside(new_name, name))):
        return False
    every = _every(data_file)
    _write(data_file, every)  # folders only sessions name keep their state
    _move_tree(data_file, clean(name), new_name)
    return True


@store.locked
def delete(data_file, name):
    """Remove the folder; what it holds goes to the folder above."""
    every = _every(data_file)
    every.pop(key(name), None)
    for folder in every.values():  # the subfolders survive
        folder.setdefault('collapsed', False)
    _write(data_file, every)
    _move_tree(data_file, clean(name), parent(clean(name)))


@store.locked
def move(data_file, session_id, name):
    """Put a session in a folder ('' for none). True if it changed."""
    sessions = store.load(data_file)
    session = store.find(sessions, session_id)
    if not session or key(session['folder']) == key(name):
        return False
    session['folder'] = clean(name)
    store.save(data_file, sessions)
    return True


def own_defaults(data_file, name):
    folder = _listed(data_file).get(key(name))
    return dict(folder['defaults']) if folder else {}


def usable(values):
    """The part of "values" that works as defaults of a folder."""
    return _defaults(values)


def check_defaults(values):
    """The message for what is wrong in the defaults, or None."""
    from ssh_sidebar_lib import command
    defaults = _defaults(values)
    probe = dict(store.new_session(), name='x', host='x', **defaults)
    return (command.check_options(defaults.get('options', []))
            or store.validate(probe)
            or (tr('v_shell_chars') if risk.bad_names(probe) else None))


@store.locked
def set_defaults(data_file, name, values):
    every = _every(data_file)
    folder = every.get(key(name))
    if folder:
        folder['defaults'] = _defaults(values)
        _write(data_file, every)


def displayed(data_file, sessions):
    """The sessions with what the list shows taken from their folders."""
    listed = _listed(data_file)
    result = []
    for session in sessions:
        found = effective(data_file, session, listed)
        result.append(dict(session, **{
            key: found[key] for key in ('user', 'port', 'color')}))
    return result


def inherited(data_file, folder, host='', listed=None):
    """What the folders give a session of "folder", the nearest winning.

    {field: (value, folder that gives it)}, and under 'options' a list of
    (option, folder). listed: what _listed() returned, to read the file once
    for many sessions.
    """
    listed = _listed(data_file) if listed is None else listed
    result, options = {}, []
    for part in chain(clean(folder)):  # the nearest overrides
        found = listed.get(key(part), {})
        name = found.get('name')
        defaults = dict(found.get('defaults', {}))
        # A jump host does not jump through itself
        if _jumps_through(defaults.get('jump', ''), host):
            defaults.pop('jump')
        if defaults.get('options'):
            defaults['options'] = [o for o in defaults['options']
                                   if not _through_itself(o, host)]
        taken = claimed(defaults)
        result = {f: v for f, v in result.items()
                  if FIELD_KEYS.get(f) not in taken}
        given = defaults.pop('options', [])
        # The nearest first: ssh keeps the first value of an option
        options = [(o, name) for o in given] + [
            (o, f) for o, f in options
            if option_key(o) not in taken and o not in given]
        for field, value in defaults.items():
            result[field] = value, name
    if options:
        result['options'] = options
    return result


def apply(session, given):
    """The session with what inherited() returned, where it says nothing."""
    own = claimed(session)
    result = dict(session)
    for field, value in given.items():
        if field == 'options':
            result['options'] = session['options'] + [
                o for o, _folder in value
                if option_key(o) not in own and o not in session['options']]
        elif not session[field] and FIELD_KEYS.get(field) not in own:
            result[field] = value[0]
    return result


def effective(data_file, session, listed=None):
    """The session with what it leaves empty taken from its folders."""
    return apply(session, inherited(data_file, session['folder'],
                                    session['host'], listed))
