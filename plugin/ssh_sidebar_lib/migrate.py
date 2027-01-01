"""Keep the configuration files in step with the plugin version (no Gtk here).

The files have a format number, FORMAT, which changes only when their contents
change. ssh_sidebar_format.json records it, with the newest plugin version that
used it. A plugin with a newer format copies every configuration file to
<name>.until-<that version>.json and then applies the STEPS in order.

To change the format:

1. add 1 to FORMAT;
2. write a function and put it in STEPS under the new number. It receives
   {file name: parsed JSON} of the files that exist and changes it in place.
   It must accept data that already has the new form;
3. test it with files as the previous release wrote them.
"""

import json
import os
import re
import shutil

from ssh_sidebar_lib import store
from ssh_sidebar_lib.version import VERSION

FORMAT = 2
STATE = 'ssh_sidebar_format.json'
FILES = ('ssh_servers.json', 'ssh_folders.json', 'ssh_sidebar.json')
LAST_UNRECORDED = '0.3.0'  # releases up to here did not write STATE


def _to_2(documents):
    """"/" now separates folder levels: it leaves the names that had it."""
    found = [(entry, field)
             for file_name, field in (('ssh_servers.json', 'folder'),
                                      ('ssh_folders.json', 'name'))
             if isinstance(documents.get(file_name), list)
             for entry in documents[file_name]
             if isinstance(entry, dict) and isinstance(entry.get(field), str)]
    taken = {e[f].strip().casefold() for e, f in found if '/' not in e[f]}
    renamed = {}
    for entry, field in found:
        old = entry[field].strip().casefold()
        if '/' not in old:
            continue
        if old not in renamed:
            new = entry[field].strip().replace('/', '-')
            while new.casefold() in taken:
                new += ' (2)'
            taken.add(new.casefold())
            renamed[old] = new
        entry[field] = renamed[old]


STEPS = {2: _to_2}  # {new format: function(documents)}


class UpgradeError(Exception):
    """The files were left as they were."""


class Result:
    def __init__(self, status='current', version='', backups=()):
        self.status = status    # 'current', 'upgraded' or 'newer'
        self.version = version  # the last one that used the old files
        self.backups = list(backups)


def _number(version):
    return tuple(int(n) for n in re.findall(r'\d+', version))


def _read_state(folder):
    """(format, version), or None if not recorded or not readable."""
    try:
        with open(os.path.join(folder, STATE), encoding='utf-8') as handle:
            data = json.load(handle)
        found, version = data['format'], data['version']
    except (OSError, ValueError, KeyError, TypeError):
        return None
    if (type(found) is not int or not isinstance(version, str)
            or not re.fullmatch(r'\d+(\.\d+)*', version)):
        return None
    return found, version


def _backup(folder, names, version):
    """Copy the files aside; an existing copy is never overwritten."""
    copies = {}
    for name in names:
        stem = name[:-len('.json')]
        target = os.path.join(folder, '%s.until-%s.json' % (stem, version))
        number = 1
        while os.path.exists(target) and not _same(target, folder, name):
            number += 1
            target = os.path.join(
                folder, '%s.until-%s-%d.json' % (stem, version, number))
        shutil.copy2(os.path.join(folder, name), target)
        copies[name] = target
    return copies


def _same(target, folder, name):
    with open(target, 'rb') as one, \
            open(os.path.join(folder, name), 'rb') as other:
        return one.read() == other.read()


def _is_new(folder):
    """Do the files have what only format 2 writes?"""
    for name, keys in (('ssh_servers.json', ('profile', 'color', 'favorite')),
                       ('ssh_folders.json', ('defaults',))):
        try:
            with open(os.path.join(folder, name), encoding='utf-8') as handle:
                entries = json.load(handle)
        except (OSError, ValueError, RecursionError):
            continue
        if isinstance(entries, list) and any(
                isinstance(e, dict) and any(k in e for k in keys)
                for e in entries):
            return True
    return False


def convert(documents, since, steps=None, current=None):
    """Apply to the documents the steps after the format "since"."""
    steps = STEPS if steps is None else steps
    current = FORMAT if current is None else current
    for number in range(since + 1, current + 1):
        steps[number](documents)


def upgrade(folder, steps=None, current=None, version=VERSION):
    """Bring the configuration in folder to the current format.

    OSError or UpgradeError if it cannot, leaving the files as they were.
    """
    current = FORMAT if current is None else current
    names = [n for n in FILES if os.path.isfile(os.path.join(folder, n))]
    state = _read_state(folder)

    def record(format_number, plugin_version):
        store.write(os.path.join(folder, STATE),
                    {'format': format_number, 'version': plugin_version})

    if state is None:
        if not names:  # a first install
            record(current, version)
            return Result()
        state = 1, LAST_UNRECORDED
        # The record was lost or not copied along: converting data that already
        # has the new form would flatten its folders
        if os.path.exists(os.path.join(folder, STATE)) or _is_new(folder):
            state = current, version
            record(current, version)
    since, used_by = state

    if since > current:  # an older plugin over newer files: only protect them
        missing = [n for n in names if not os.path.exists(os.path.join(
            folder, '%s.until-%s.json' % (n[:-len('.json')], used_by)))]
        copies = _backup(folder, missing, used_by)
        return Result('newer', used_by, copies.values())

    if since == current:
        newest = max(used_by, version, key=_number)
        if _read_state(folder) != (current, newest):
            record(current, newest)
        return Result()

    documents = {}
    for name in names:
        try:
            with open(os.path.join(folder, name), encoding='utf-8') as handle:
                documents[name] = json.load(handle)
        except (ValueError, RecursionError) as ex:
            raise UpgradeError('%s cannot be read: %s' % (name, ex))
    original = json.dumps(documents, sort_keys=True)
    try:
        convert(documents, since, steps, current)
    except Exception as ex:
        raise UpgradeError('conversion failed: %r' % ex)

    copies = _backup(folder, names, used_by)
    if json.dumps(documents, sort_keys=True) != original:
        try:
            for name, data in documents.items():
                store.write(os.path.join(folder, name), data)
        except BaseException:
            for name, copy in copies.items():
                shutil.copy2(copy, os.path.join(folder, name))
            raise
    record(current, version)
    return Result('upgraded', used_by, copies.values())
