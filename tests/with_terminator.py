#!/usr/bin/env python3
"""Run the tests against a chosen Terminator version, apart from the system one.

    tests/with_terminator.py              latest release
    tests/with_terminator.py 2.1.4        that release
    tests/with_terminator.py --unit-only  no Terminator windows
    tests/with_terminator.py --visible    on the real screen
    tests/with_terminator.py --x11        force X11 under Wayland
    tests/with_terminator.py --list       number the tests
    tests/with_terminator.py --test 41    only that test
    tests/with_terminator.py --terminator-latest   print the newest one

The source of the release is downloaded from GitHub into the cache folder;
nothing is installed. The tests get a temporary HOME and temporary
configuration, data and runtime folders, and their own D-Bus session, so the
user's Terminator, plugin settings, sessions and keyring are left alone.
"""

import argparse
import hashlib
import json
import os
import re
import shutil
import signal
import site
import subprocess
import sys
import tarfile
import tempfile
import time
import urllib.request

import run

HERE = os.path.dirname(os.path.abspath(__file__))
PROJECT = 'gnome-terminator/terminator'
LATEST = 'https://api.github.com/repos/%s/releases/latest' % PROJECT
ARCHIVE = 'https://github.com/%s/archive/refs/tags/%%s.tar.gz' % PROJECT
TAG = r'v?\d+(\.\d+)*'
ANSWER = 'latest.json'  # in the cache folder
FRESH = 24 * 3600  # seconds


def default_cache():
    return os.path.join(
        os.environ.get('XDG_CACHE_HOME') or os.path.expanduser('~/.cache'),
        'terminator-ssh-sidebar', 'versions')


def download(url):
    request = urllib.request.Request(
        url, headers={'User-Agent': 'terminator-ssh-sidebar'})
    with urllib.request.urlopen(request, timeout=60) as answer:
        return answer.read()


def _cached(cache):
    """The newest tag already downloaded, or None."""
    try:
        names = os.listdir(cache)
    except OSError:
        return None
    tags = [n for n in names if re.fullmatch(r'v\d+(\.\d+)*', n)
            and os.path.isfile(os.path.join(cache, n, 'terminator'))]
    return max(tags, key=lambda t: [int(p) for p in t[1:].split('.')],
               default=None)


def _remembered(cache):
    """GitHub's last answer, as (tag, seconds ago), or None."""
    try:
        with open(os.path.join(cache, ANSWER), encoding='utf-8') as handle:
            answer = json.load(handle)
        tag, age = answer['tag'], time.time() - answer['time']
        return (tag, age) if re.fullmatch(TAG, tag) else None
    except (OSError, ValueError, TypeError, KeyError):
        return None


def _remember(tag, cache):
    try:
        os.makedirs(cache, exist_ok=True)
        with tempfile.NamedTemporaryFile(
                'w', dir=cache, delete=False, encoding='utf-8') as handle:
            json.dump({'tag': tag, 'time': time.time()}, handle)
        os.replace(handle.name, os.path.join(cache, ANSWER))
    except OSError as ex:  # the next run asks again
        print('Answer of GitHub not kept: %s' % ex, file=sys.stderr)


def latest(cache, ask=False):
    """The tag of the newest release; GitHub is asked once a day, or if ask."""
    known = _remembered(cache)
    if known and not ask and 0 <= known[1] < FRESH:
        return known[0]
    try:
        tag = json.loads(download(LATEST))['tag_name']
    except OSError:
        tag = known[0] if known else _cached(cache)
        if not tag:
            raise
        print('GitHub did not answer: using %s, the newest Terminator known '
              'here.' % tag, file=sys.stderr)
        return tag
    if re.fullmatch(TAG, tag):
        _remember(tag, cache)
    return tag


def tag_of(version, cache):
    """The release tag for "latest", "2.1.4" or "v2.1.4"."""
    if version == 'latest':
        version = latest(cache)
    if not re.fullmatch(TAG, version):
        raise SystemExit('not a version number: %s' % version)
    return 'v' + version.lstrip('v')


def fetch(tag, cache):
    """The folder with the source of the release, downloading it once."""
    target = os.path.join(cache, tag)
    if os.path.isfile(os.path.join(target, 'terminator')):
        return target
    os.makedirs(cache, exist_ok=True)
    print('Downloading Terminator %s...' % tag)
    with tempfile.TemporaryDirectory(dir=cache) as temporary:
        archive = os.path.join(temporary, 'source.tar.gz')
        with open(archive, 'wb') as handle:
            handle.write(download(ARCHIVE % tag))
        with tarfile.open(archive) as source:
            source.extractall(os.path.join(temporary, 'x'), filter='data')
        top, = os.listdir(os.path.join(temporary, 'x'))
        shutil.rmtree(target, ignore_errors=True)  # an incomplete copy
        os.rename(os.path.join(temporary, 'x', top), target)
    return target


def isolated_environment(home, source, visible):
    """The environment of the tests: nothing of the user's is writable."""
    environment = dict(os.environ)
    environment[run.SESSION] = run.session_type()  # before hiding the display
    folders = {'HOME': '', 'XDG_CONFIG_HOME': 'config',
               'XDG_DATA_HOME': 'data', 'XDG_CACHE_HOME': 'cache',
               'XDG_STATE_HOME': 'state'}
    if not visible:  # the real one holds the Wayland socket
        folders['XDG_RUNTIME_DIR'] = 'runtime'
        for name in ('DISPLAY', 'WAYLAND_DISPLAY'):
            environment.pop(name, None)
    elif not environment.get('XAUTHORITY'):
        environment['XAUTHORITY'] = os.path.expanduser('~/.Xauthority')
    for name, folder in folders.items():
        environment[name] = os.path.join(home, folder)
        os.makedirs(environment[name], mode=0o700, exist_ok=True)
    # No GVfs or accessibility services started for the temporary session
    environment.update(
        GIO_USE_VFS='local', GIO_USE_VOLUME_MONITOR='unix',
        GVFS_DISABLE_FUSE='1', NO_AT_BRIDGE='1',
        PYTHONPATH=source, PYTHONUSERBASE=site.getuserbase(),
        PYTHONDONTWRITEBYTECODE='1', HISTFILE=os.devnull,
        SSH_SIDEBAR_TERMINATOR=os.path.join(source, 'terminator'))
    for name in ('SSH_AUTH_SOCK', 'TERMINATOR_UUID'):
        environment.pop(name, None)
    return environment


def stop_leftovers(home):
    """Stop the services that the temporary D-Bus session left running."""
    mark = home.encode()
    for entry in os.listdir('/proc') if os.path.isdir('/proc') else ():
        if not entry.isdigit() or int(entry) == os.getpid():
            continue
        try:
            with open('/proc/%s/environ' % entry, 'rb') as handle:
                ours = mark in handle.read()
            if ours:
                os.kill(int(entry), signal.SIGTERM)
        except OSError:
            pass  # gone already, or someone else's


def snapshot(folder):
    """A digest of each file, to show that the tests changed nothing."""
    found = {}
    for where, folders, files in os.walk(folder):
        folders[:] = [f for f in folders if f != '__pycache__']
        for name in files:
            path = os.path.join(where, name)
            try:
                with open(path, 'rb') as handle:
                    found[path] = hashlib.sha256(handle.read()).hexdigest()
            except OSError:
                pass
    return found


def user_configuration():
    base = (os.environ.get('XDG_CONFIG_HOME')
            or os.path.expanduser('~/.config'))
    return os.path.join(base, 'terminator')


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    parser.add_argument('version', nargs='?', default='latest',
                        help='release to test with, such as 2.1.4 '
                             '(default: latest)')
    parser.add_argument('--unit-only', action='store_true',
                        help='skip the tests that start Terminator')
    parser.add_argument('--visible', action='store_true',
                        help='use the real screen instead of a headless one')
    parser.add_argument('-t', '--test', type=int, metavar='NUMBER',
                        help='run only the test with this number')
    parser.add_argument('-l', '--list', action='store_true',
                        help='print the tests and their numbers')
    parser.add_argument('--x11', action='store_true',
                        help='force X11 in a Wayland session (automatic under '
                             'X.org)')
    parser.add_argument('-j', '--jobs', type=int,
                        help='processes at a time (default: one per core)')
    parser.add_argument('--cache', metavar='DIR', default=default_cache(),
                        help='where downloads are kept (default: %(default)s)')
    parser.add_argument('--terminator-latest', action='store_true',
                        help='ask GitHub now, and only print the newest '
                             'Terminator release')
    args = parser.parse_args(argv)
    cache = os.path.abspath(args.cache)
    if args.terminator_latest:  # nothing is downloaded or tested
        print(latest(cache, ask=True).lstrip('v'))
        return 0

    source = fetch(tag_of(args.version, cache), cache)
    before = snapshot(user_configuration())
    with tempfile.TemporaryDirectory(prefix='ssh-sidebar-test-',
                                     ignore_cleanup_errors=True) as home:
        environment = isolated_environment(home, source, args.visible)
        loaded = subprocess.run(
            [sys.executable, '-B', '-c',
             'import terminatorlib, terminatorlib.version as v\n'
             'print(v.APP_VERSION, terminatorlib.__file__)'],
            env=environment, cwd=home, capture_output=True, text=True)
        if source not in loaded.stdout:
            raise SystemExit('the downloaded Terminator was not loaded:\n'
                             + loaded.stdout + loaded.stderr)
        print('Testing with Terminator %s from %s' % (
            loaded.stdout.split()[0], source), flush=True)
        command = [sys.executable, '-B', os.path.join(HERE, 'run.py')]
        if not args.unit_only:
            command.append('--integration')
        if args.x11:
            command.append('--x11')
        if args.jobs is not None:
            command += ['--jobs', str(args.jobs)]
        if args.list:
            command.append('--list')
        elif args.test is not None:
            command += ['--test', str(args.test)]
        if args.list:  # nothing runs: no compositor needed
            pass
        elif not args.visible:
            command.append('--headless')
        elif shutil.which('dbus-run-session'):
            command[:0] = ['dbus-run-session', '--']
        try:
            code = subprocess.run(command, env=environment).returncode
        finally:
            stop_leftovers(home)
    if snapshot(user_configuration()) != before:
        print('WARNING: files in %s changed while the tests ran'
              % user_configuration())
        return code or 1
    print('User configuration unchanged: %s' % user_configuration())
    return code


if __name__ == '__main__':
    sys.exit(main())
