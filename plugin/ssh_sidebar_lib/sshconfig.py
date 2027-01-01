"""Find the hosts of ~/.ssh/config that make sense as sessions (no Gtk here).

A session connects to the alias itself, so ssh keeps applying the whole
configuration. The file is only read here to list the aliases; what each one
means is asked to ssh (ssh -G), which knows wildcards, Include and Match.
"""

import concurrent.futures
import glob
import os
import re
import shlex
import subprocess

from ssh_sidebar_lib import store

DEFAULT = '~/.ssh/config'
MAX_DEPTH = 16  # of Include
# Code hosting: ssh is only used by git there, there is no shell
GIT_SERVERS = ('github.com', 'gitlab.com', 'bitbucket.org', 'codeberg.org',
               'git.sr.ht', 'dev.azure.com', 'visualstudio.com',
               'source.developers.google.com')


def _lines(path, depth, seen):
    """(keyword, [arguments]) of the file and of what it includes."""
    real = os.path.realpath(path)
    if depth > MAX_DEPTH or real in seen:
        return
    seen.add(real)
    with open(path, encoding='utf-8', errors='replace') as handle:
        content = handle.read()
    for line in content.splitlines():
        line = line.strip()
        if not line or line.startswith('#'):
            continue
        # "Keyword value" or "Keyword=value"; later "=" belong to the value
        keyword, rest = re.match(r'([^\s=]*)\s*=?\s*(.*)', line).groups()
        try:
            arguments = shlex.split(rest, comments=True)
        except ValueError:  # unclosed quote
            continue
        keyword = keyword.lower()
        if keyword != 'include':
            yield keyword, arguments
            continue
        for pattern in arguments:
            pattern = os.path.expanduser(pattern)
            if not os.path.isabs(pattern):  # relative to ~/.ssh, as in ssh
                pattern = os.path.join(os.path.expanduser('~/.ssh'), pattern)
            for included in sorted(glob.glob(pattern)):
                try:
                    yield from _lines(included, depth + 1, seen)
                except OSError:
                    pass


def aliases(path):
    """(aliases that name one host, patterns that do not)."""
    names, patterns = [], []
    for keyword, arguments in _lines(path, 0, set()):
        if keyword != 'host':
            continue
        concrete = [a for a in arguments
                    if a and not any(c in a for c in '*?!')]
        if concrete:
            # Other names on the same line are the same host
            names.append(concrete[0])
        else:
            patterns.append(' '.join(arguments))
    return list(dict.fromkeys(names)), list(dict.fromkeys(patterns))


def effective(alias, path=None):
    """What ssh would use for the alias, or None if it refuses it."""
    args = ['ssh'] + (['-F', path] if path else []) + ['-G', '--', alias]
    try:
        done = subprocess.run(args, capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.TimeoutExpired):
        return None
    if done.returncode:
        return None
    return dict(line.split(' ', 1) for line in done.stdout.splitlines()
                if ' ' in line)


def _is_git(values):
    host = values.get('hostname', '').lower()
    return values.get('user') == 'git' or any(
        host == server or host.endswith('.' + server)
        for server in GIT_SERVERS)


def _no_shell(values):
    """Only for tunnels, or runs a command and leaves."""
    tty = values.get('requesttty')
    command = values.get('remotecommand', 'none')
    return (values.get('sessiontype') == 'none' or tty in ('no', 'false')
            or (command != 'none' and tty not in ('yes', 'force', 'true')))


def address(user, host, port):
    text = user + '@' + host if user else host
    return text if port in ('', '22') else text + ':' + port


def registered(hosts, sessions):
    """Aliases of scan() hosts that the sidebar already has, under any name."""
    names = {store.name_key(s['name']) for s in sessions}
    targets = {s['host'] for s in sessions}
    addresses = {address(s['user'], s['host'], s['port']) for s in sessions}
    return {alias for alias, where in hosts
            if store.name_key(alias) in names or alias in targets
            or where in addresses}


def scan(path=None):
    """(hosts, left out) of the configuration; OSError if it cannot be read.

    hosts: [(alias, "user@hostname:port")]; left out: [(name, reason)] with
    reason 'pattern', 'git', 'no_shell' or 'invalid'.
    """
    names, patterns = aliases(path or os.path.expanduser(DEFAULT))
    hosts, left_out = [], [(p, 'pattern') for p in patterns]

    def read(alias):
        session = dict(store.new_session(), name=alias, host=alias)
        return None if store.validate(session) else effective(alias, path)

    with concurrent.futures.ThreadPoolExecutor(8) as pool:
        found = list(pool.map(read, names))
    for alias, values in zip(names, found):
        if values is None:
            left_out.append((alias, 'invalid'))
        elif _is_git(values):
            left_out.append((alias, 'git'))
        elif _no_shell(values):
            left_out.append((alias, 'no_shell'))
        else:
            hosts.append((alias, address(
                values.get('user', ''), values.get('hostname', alias),
                values.get('port', '22'))))
    return hosts, left_out


def items(chosen, path=None):
    """The sessions for transfer.plan: [(session, no secrets)].

    Aliases of another file than the default only resolve with -F.
    """
    extra = ''
    if path and os.path.realpath(path) != os.path.realpath(
            os.path.expanduser(DEFAULT)):
        extra = '-F ' + shlex.quote(os.path.abspath(path))
    return [(dict(store.new_session(), name=alias, host=alias,
                  extra_args=extra), {}) for alias in chosen]
