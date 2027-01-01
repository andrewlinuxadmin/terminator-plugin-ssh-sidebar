#!/usr/bin/env python3
"""Fill the sidebar with random folders and sessions, then remove them.

Example: tools/sample-sessions.py 10 200

Some folders are created inside others, down to --depth levels.

Everything goes through ssh-sidebar-cli.py. Only what this script created is
removed, and only when you allow it. The hosts are under example.com.
"""

import argparse
import os
import random
import subprocess
import sys

CLI = os.path.join(os.path.dirname(os.path.abspath(__file__)), os.pardir,
                   'plugin', 'ssh_sidebar_lib', 'ssh-sidebar-cli.py')
FIRST = ('amber', 'blue', 'calm', 'dry', 'eager', 'fast', 'green', 'happy',
         'iron', 'jolly', 'kind', 'lunar', 'misty', 'noble', 'odd', 'proud')
SECOND = ('badger', 'cedar', 'delta', 'ember', 'falcon', 'grove', 'harbor',
          'island', 'jaguar', 'kestrel', 'lagoon', 'meadow', 'nebula', 'otter')
USERS = ('admin', 'deploy', 'root', 'ops', 'backup')


def random_name(used):
    while True:
        name = 'test-%s-%s-%04x' % (random.choice(FIRST),
                                    random.choice(SECOND),
                                    random.randrange(0x10000))
        if name not in used:
            used.add(name)
            return name


class Cli:
    def __init__(self, sessions_file):
        self.command = [sys.executable, CLI]
        if sessions_file:
            self.command += ['--file', sessions_file]

    def __call__(self, *args):
        """True if it worked; the errors of the command are shown."""
        return subprocess.run(self.command + list(args),
                              stdout=subprocess.DEVNULL).returncode == 0


def progress(number, total, action, kind, name):
    """One line per entry, shown at once even through a pipe."""
    print('[%*d/%d] %s %s %s' % (len(str(total)), number, total, action,
                                 kind, name), flush=True)


def nested_name(name, number, folders, depth):
    """Put the folder inside an earlier one, sometimes (the second always)."""
    parents = [f for f in folders if f.count('/') + 1 < depth]
    if parents and (number == 1 or random.random() < 0.5):
        return random.choice(parents) + '/' + name
    return name


def create(cli, folder_count, session_count, folders, sessions, depth):
    """Add to the two lists what is created, so a failure loses nothing."""
    used = set()
    total = folder_count + session_count
    for number in range(folder_count):
        name = nested_name(random_name(used), number, folders, depth)
        if not cli('folder', 'add', name):
            return False
        folders.append(name)
        progress(number + 1, total, 'created', 'folder', name)
    for number in range(session_count):
        name = random_name(used)
        args = ['add', name, '%s@%s.example.com' % (random.choice(USERS), name),
                '-p', str(random.choice((22, 2222, 2200)))]
        if folders:  # spread evenly, so that no folder stays empty
            args += ['--folder', folders[number % len(folders)]]
        if not cli(*args):
            return False
        sessions.append(name)
        where = ' in ' + folders[number % len(folders)] if folders else ''
        progress(folder_count + number + 1, total, 'created', 'session',
                 name + where)
    return True


def allowed():
    """Wait for an answer: True removes, False keeps."""
    while True:
        try:
            answer = input('Remove them now? [y/n] ').strip().lower()
        except (EOFError, KeyboardInterrupt):
            print()
            return False
        if answer in ('y', 'n'):
            return answer == 'y'


def remove(cli, folders, sessions):
    """Sessions first; a folder keeps any session that is not ours.

    They do not go to the trash, which would push out what you removed.
    """
    entries = [('session', name, ('remove', '-y', '--permanent'))
               for name in sessions]
    # Those inside before those around them
    entries += [('folder', name, ('folder', 'remove'))
                for name in reversed(folders)]
    failed = 0
    for number, (kind, name, command) in enumerate(entries, 1):
        ok = cli(*command, name)
        failed += not ok
        progress(number, len(entries), 'removed' if ok else 'NOT removed',
                 kind, name)
    print('Removed %d of %d entries.' % (len(entries) - failed, len(entries)))
    return not failed


def count(text):
    value = int(text)
    if value < 0:
        raise argparse.ArgumentTypeError('cannot be negative')
    return value


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    parser.add_argument('folders', type=count, help='number of folders')
    parser.add_argument('sessions', type=count,
                        help='total of sessions, spread over the folders')
    parser.add_argument('--depth', type=count, default=3,
                        help='levels of folders (default: 3; 1 is none inside)')
    parser.add_argument('--file', help='sessions file (default: your own)')
    args = parser.parse_args(argv)
    cli = Cli(args.file)
    folders, sessions = [], []
    complete = False
    try:
        complete = create(cli, args.folders, args.sessions, folders, sessions,
                          args.depth)
    except KeyboardInterrupt:
        print()
    print('Created %d folders and %d sessions, named test-*.'
          % (len(folders), len(sessions)))
    if not folders and not sessions:
        return 0 if complete else 1
    if not allowed():
        print('Kept. Remove them in the sidebar or with ssh-sidebar-cli.py.')
        return 0 if complete else 1
    return 0 if remove(cli, folders, sessions) and complete else 1


if __name__ == '__main__':
    sys.exit(main())
