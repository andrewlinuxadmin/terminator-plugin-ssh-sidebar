#!/usr/bin/env python3
"""Create and list the sidebar's SSH sessions from the command line."""

import argparse
import getpass
import os
import shlex
import sys

if __package__ in (None, ''):  # run as a script
    sys.path.insert(
        0, os.path.dirname(os.path.dirname(os.path.realpath(__file__))))

from ssh_sidebar_lib import store


def default_file():
    """The file Terminator reads, wherever this script is run from."""
    config = os.environ.get('XDG_CONFIG_HOME') or os.path.expanduser(
        '~/.config')
    return os.path.join(config, 'terminator', 'ssh_servers.json')


def parser():
    top = argparse.ArgumentParser(
        prog='cli.py', description="Manage the SSH sidebar's sessions.")
    top.add_argument('--file', default=default_file(),
                     help='sessions file (default: %(default)s)')
    commands = top.add_subparsers(dest='command', required=True)
    commands.add_parser('list', help='list the saved sessions')

    add = commands.add_parser(
        'add', help='create a session',
        description='Passwords are never taken as arguments: they would stay '
                    'in the shell history. They are kept in the keyring.')
    add.add_argument('name', help='unique name shown in the sidebar')
    add.add_argument('destination', help='host or user@host')
    add.add_argument('-p', '--port', default='')
    add.add_argument('-u', '--user', default='')
    add.add_argument('-i', '--identity', default='', help='private key file')
    x11 = add.add_mutually_exclusive_group()
    x11.add_argument('-X', dest='x11', action='store_const', const='X',
                     default='', help='forward X11')
    x11.add_argument('-Y', dest='x11', action='store_const', const='Y',
                     help='trusted X11 forwarding')
    add.add_argument('-A', dest='agent', action='store_true',
                     help='forward the ssh-agent')
    add.add_argument('-C', dest='compress', action='store_true',
                     help='compression')
    add.add_argument('-v', dest='verbose', action='store_true',
                     help='verbose mode')
    add.add_argument('-J', '--jump', default='', help='jump host')
    for flag, dest, text in (('-L', 'local_forwards', 'local forward'),
                             ('-R', 'remote_forwards', 'remote forward'),
                             ('-D', 'dynamic_forwards', 'SOCKS proxy')):
        add.add_argument(flag, dest=dest, action='append', default=[],
                         help=text + ' (may be repeated)')
    add.add_argument('-o', dest='options', action='append', default=[],
                     metavar='Key=value', help='ssh option (may be repeated)')
    add.add_argument('--keepalive', default='', metavar='SECONDS')
    add.add_argument('--remote-command', default='', metavar='COMMAND',
                     help='run it and disconnect when it ends')
    add.add_argument('--after-command', default='', metavar='COMMAND',
                     help='run it after connecting and stay connected')
    add.add_argument('--extra-args', default='', metavar='ARGS',
                     help='other ssh arguments, e.g. --extra-args="-4"')
    password = add.add_mutually_exclusive_group()
    password.add_argument('--ask-password', action='store_true',
                          help='prompt for the password')
    password.add_argument('--password-stdin', action='store_true',
                          help='read the password from standard input')
    add.add_argument('--ask-passphrase', action='store_true',
                     help='prompt for the key passphrase')
    return top


def session_from(args):
    session = store.new_session()
    for key in ('name', 'port', 'user', 'identity', 'x11', 'agent',
                'compress', 'verbose', 'jump', 'keepalive', 'remote_command',
                'after_command',
                'extra_args'):
        value = getattr(args, key)
        session[key] = value.strip() if isinstance(value, str) else value
    host = args.destination.strip()
    if '@' in host:
        if session['user']:
            raise ValueError('give the user once: -u or user@host')
        session['user'], host = host.rsplit('@', 1)
    session['host'] = host
    for key in ('local_forwards', 'remote_forwards', 'dynamic_forwards'):
        session[key] = ' '.join(getattr(args, key))
    session['options'] = [option.strip() for option in args.options]
    return session


def read_secrets(args):
    """{kind: value} typed or piped by the user."""
    secrets = {}
    if args.ask_password:
        secrets['password'] = getpass.getpass('Password: ')
    elif args.password_stdin:
        secrets['password'] = sys.stdin.readline().rstrip('\r\n')
    if args.ask_passphrase:
        secrets['passphrase'] = getpass.getpass('Key passphrase: ')
    if not all(secrets.values()):
        raise ValueError('empty password')
    return secrets


def add_session(path, session, secrets):
    """Validate, put the secrets in the keyring and save."""
    problem = store.validate(session)
    if problem:
        raise ValueError(problem)
    shlex.split(session['extra_args'])
    if store.name_taken(store.load(path), session):
        raise ValueError('a session named "%s" already exists'
                         % session['name'])
    stored = []
    try:
        if secrets:
            from ssh_sidebar_lib import vault
            from ssh_sidebar_lib.i18n import tr
            for kind, value in secrets.items():
                vault.store(session['id'], kind,
                            tr('vault_label_' + kind, name=session['name']),
                            value)
                stored.append(kind)
                session['has_' + kind] = True
        # Read again: Terminator may have saved while the keyring was busy
        sessions = store.load(path)
        store.save(path, sessions + [session])
    except BaseException:
        for kind in stored:  # do not leave orphans in the keyring
            vault.clear(session['id'], kind)
        raise


def main(argv=None):
    args = parser().parse_args(argv)
    path = os.path.abspath(args.file)
    try:
        if args.command == 'list':
            sessions, ignored, damaged = store.read_file(path)
            if ignored or damaged:
                print('warning: %d invalid entries ignored%s' % (
                    len(ignored), '; the file has formatting errors'
                    if damaged else ''), file=sys.stderr)
            for session in sorted(sessions, key=lambda s: s['name'].lower()):
                address = session['host']
                if session['user']:
                    address = session['user'] + '@' + address
                if session['port']:
                    address += ':' + session['port']
                print('%s\t%s' % (session['name'], address))
            return 0
        session = session_from(args)
        add_session(path, session, read_secrets(args))
    except (KeyboardInterrupt, EOFError):
        return 130
    except Exception as ex:  # invalid data, unreadable file, locked keyring
        print('error: %s' % ex, file=sys.stderr)
        return 1
    print('Session "%s" added.' % session['name'])
    return 0


if __name__ == '__main__':
    sys.exit(main())
