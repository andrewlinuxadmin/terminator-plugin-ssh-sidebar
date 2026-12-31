#!/usr/bin/env python3
"""Manage the sidebar's SSH sessions from the command line."""

import argparse
import difflib
import getpass
import json
import os
import shlex
import shutil
import sys

if __package__ in (None, ''):  # run as a script (or through a link to it)
    sys.path.insert(
        0, os.path.dirname(os.path.dirname(os.path.realpath(__file__))))

from ssh_sidebar_lib import (
        completion, folders, migrate, store, transfer)
from ssh_sidebar_lib.version import VERSION

TEXT_FIELDS = ('name', 'folder', 'port', 'user', 'identity', 'jump',
               'keepalive', 'remote_command', 'after_command', 'description',
               'extra_args')
LIST_FIELDS = ('local_forwards', 'remote_forwards', 'dynamic_forwards')


class Failure(Exception):
    """A message for the user, without a traceback."""


def default_file():
    """The file Terminator reads, wherever this script is run from."""
    config = os.environ.get('XDG_CONFIG_HOME') or os.path.expanduser(
        '~/.config')
    return os.path.join(config, 'terminator', 'ssh_servers.json')


# Arguments -------------------------------------------------------------------

def _session_options(command, editing):
    """The options that set the fields; only those given end up in args."""
    command.add_argument('--folder', metavar='NAME',
                         help='folder of the sidebar, created if needed')
    command.add_argument('-p', '--port')
    command.add_argument('-u', '--user')
    command.add_argument('-i', '--identity', metavar='FILE',
                         help='private key file')
    x11 = command.add_mutually_exclusive_group()
    x11.add_argument('-X', dest='x11', action='store_const', const='X',
                     help='forward X11')
    x11.add_argument('-Y', dest='x11', action='store_const', const='Y',
                     help='trusted X11 forwarding')
    if editing:
        x11.add_argument('--no-x11', dest='x11', action='store_const',
                         const='', help='do not forward X11')
    for flag, name, text in (('-A', 'agent', 'forward the ssh-agent'),
                             ('-C', 'compress', 'compression'),
                             ('-v', 'verbose', 'verbose mode')):
        command.add_argument(flag, dest=name, action='store_true', help=text)
        if editing:
            command.add_argument('--no-' + name, dest=name,
                                 action='store_false', help='turn %s off' % flag)
    command.add_argument('-J', '--jump', metavar='HOST', help='jump host')
    for flag, dest, text in (('-L', 'local_forwards', 'local forward'),
                             ('-R', 'remote_forwards', 'remote forward'),
                             ('-D', 'dynamic_forwards', 'SOCKS proxy')):
        command.add_argument(flag, dest=dest, action='append', metavar='SPEC',
                             help=text + ' (may be repeated)')
    command.add_argument('-o', dest='options', action='append',
                         metavar='Key=value',
                         help='ssh option (may be repeated)')
    command.add_argument('--keepalive', metavar='SECONDS')
    command.add_argument('--remote-command', metavar='COMMAND',
                         help='run it and disconnect when it ends')
    command.add_argument('--after-command', metavar='COMMAND',
                         help='run it after connecting and stay connected')
    command.add_argument('--description', metavar='TEXT',
                         help='notes about the session')
    command.add_argument('--extra-args', metavar='ARGS',
                         help='other ssh arguments, e.g. --extra-args="-4"')
    password = command.add_mutually_exclusive_group()
    password.add_argument('--ask-password', action='store_true',
                          help='prompt for the password')
    password.add_argument('--password-stdin', action='store_true',
                          help='read the password from standard input')
    command.add_argument('--ask-passphrase', action='store_true',
                         help='prompt for the key passphrase')


def parser():
    top = argparse.ArgumentParser(
        prog=os.path.basename(sys.argv[0]) or 'ssh-sidebar-cli.py',
        description="Manage the SSH sidebar's sessions.",
        epilog='Run "COMMAND --help" for the options of a command.')
    top.add_argument('--file', metavar='FILE', default=default_file(),
                     help='sessions file (default: %(default)s)')
    top.add_argument('--version', action='version', version=VERSION)
    commands = top.add_subparsers(dest='command', required=True,
                                  metavar='COMMAND')

    def add_command(name, text, **kwargs):
        return commands.add_parser(name, help=text, description=text, **kwargs)

    listing = add_command('list', 'list the sessions')
    listing.add_argument('words', nargs='*', metavar='WORD',
                         help='only sessions containing all the words')
    listing.add_argument('--folder', metavar='NAME',
                         help='only this folder ("" for no folder)')
    listing.add_argument('--json', action='store_true', help='print JSON')

    show = add_command('show', 'show a session and its ssh command')
    show.add_argument('name')
    show.add_argument('--json', action='store_true', help='print JSON')

    connect = add_command('connect', 'connect to a session in this terminal')
    connect.add_argument('name')

    add = add_command('add', 'create a session', epilog=(
        'Passwords are never taken as arguments: they would stay in the shell '
        'history. They are kept in the keyring.'),
        argument_default=argparse.SUPPRESS)
    add.add_argument('name', help='unique name shown in the sidebar')
    add.add_argument('destination', help='host or user@host')
    _session_options(add, editing=False)

    edit = add_command('edit', 'change a session (only what is given)',
                       argument_default=argparse.SUPPRESS)
    edit.add_argument('session', metavar='name', help='session to change')
    edit.add_argument('--name', help='new name')
    edit.add_argument('-H', '--destination', metavar='HOST',
                      help='new host or user@host')
    _session_options(edit, editing=True)
    edit.add_argument('--forget-password', action='store_true',
                      help='delete the saved password')
    edit.add_argument('--forget-passphrase', action='store_true',
                      help='delete the saved passphrase')

    remove = add_command('remove', 'delete a session')
    remove.add_argument('name')
    remove.add_argument('-y', '--yes', action='store_true',
                        help='do not ask')

    folder = add_command('folder', 'manage folders')
    actions = folder.add_subparsers(dest='action', required=True,
                                    metavar='ACTION')
    actions.add_parser('list', help='list the folders')
    actions.add_parser('add', help='create a folder').add_argument('folder')
    shown = actions.add_parser('show', help='list the sessions of a folder')
    shown.add_argument('folder')
    shown.add_argument('--json', action='store_true', help='print JSON')
    rename = actions.add_parser('rename', help='rename a folder')
    rename.add_argument('folder')
    rename.add_argument('new_name')
    actions.add_parser(
        'remove', help='delete a folder, keeping its sessions'
    ).add_argument('folder')

    export = add_command('export', 'export the sessions as JSON')
    export.add_argument('output', nargs='?', default='-', metavar='FILE',
                        help='default: standard output')
    export.add_argument('--with-passwords', action='store_true',
                        help='include passwords, in PLAIN TEXT')

    imports = add_command('import', 'import sessions')
    imports.add_argument('input', nargs='?', metavar='FILE',
                         help='exported JSON file, or with --ssh-config an '
                              'OpenSSH configuration')
    imports.add_argument('--ssh-config', action='store_true',
                         help='import hosts from ~/.ssh/config')
    imports.add_argument('--replace', action='store_true',
                         help='replace sessions with the same name '
                              '(default: keep them)')
    imports.add_argument('--dry-run', action='store_true',
                         help='only say what would be done')

    shell = add_command(
        'completion', 'print the completion script of a shell',
        epilog='bash: source <(ssh-sidebar-cli.py completion bash)\n'
               'zsh:  source <(ssh-sidebar-cli.py completion zsh)\n'
               'fish: ssh-sidebar-cli.py completion fish | source',
        formatter_class=argparse.RawDescriptionHelpFormatter)
    shell.add_argument('shell', choices=completion.SHELLS)
    return top


# Helpers ---------------------------------------------------------------------

def paint(text, code):
    """Color for a terminal only; NO_COLOR turns it off."""
    if not sys.stdout.isatty() or os.environ.get('NO_COLOR'):
        return text
    return '\x1b[%sm%s\x1b[0m' % (code, text)


def warn(message):
    print('warning: ' + message, file=sys.stderr)


def load(path):
    sessions, ignored, damaged = store.read_file(path)
    if ignored or damaged:
        warn('%d invalid entries ignored%s' % (
            len(ignored),
            '; the file has formatting errors' if damaged else ''))
    return sorted(sessions, key=lambda s: s['name'].lower())


def load_quietly(path):
    """The sessions, without repeating the warnings of load()."""
    return store.load(path)


def find(sessions, name):
    key = store.name_key(name)
    for session in sessions:
        if store.name_key(session['name']) == key:
            return session
    close = difflib.get_close_matches(name, [s['name'] for s in sessions])
    raise Failure('no session named "%s"%s' % (
        name, '. Did you mean: %s?' % ', '.join(close) if close else ''))


def printable(text):
    """Text of the file made safe to write on a terminal."""
    return ''.join(c if c.isprintable() else ' ' for c in text)


def table(header, rows):
    """Aligned columns, the last one cut to the width of the terminal.

    A row that is a string is the heading of a group.
    """
    cells_of = [header] + [r for r in rows if not isinstance(r, str)]
    widths = [max(len(r[i]) for r in cells_of)
              for i in range(len(header) - 1)]
    room = shutil.get_terminal_size().columns - sum(widths) - 2 * len(widths)
    for index, row in enumerate([header, *rows]):
        if isinstance(row, str):
            print(paint(row, '1;34'))
            continue
        cells = [c.ljust(w) for c, w in zip(row, widths)]
        last = row[-1]
        if len(last) > max(room, 10):
            last = last[:max(room, 10) - 1] + '…'
        line = '  '.join([*cells, last]).rstrip()
        print(paint(line, '1') if index == 0 else line)


def grouped(sessions, listed):
    """Table rows with the sessions under their folders, as in the sidebar.

    listed: the folders to show, even empty. Those without folder come last.
    """
    def row(session, indent):
        return (indent + printable(session['name']),
                printable(store.address(session)),
                printable(session['description'].split('\n')[0]))

    rows = []
    for folder in listed:
        key = store.name_key(folder['name'])
        rows.append(printable(folder['name']) + '/')
        rows += [row(s, '  ') for s in sessions
                 if store.name_key(s['folder']) == key]
    loose = [row(s, '  ' if listed else '') for s in sessions
             if not s['folder'].strip()]
    if listed and loose:
        rows.append('No folder')
    return rows + loose


def read_secrets(args):
    """{kind: value} typed or piped by the user."""
    secrets = {}
    if getattr(args, 'ask_password', False):
        secrets['password'] = getpass.getpass('Password: ')
    elif getattr(args, 'password_stdin', False):
        secrets['password'] = sys.stdin.readline().rstrip('\r\n')
    if getattr(args, 'ask_passphrase', False):
        secrets['passphrase'] = getpass.getpass('Key passphrase: ')
    if not all(secrets.values()):
        raise Failure('empty password')
    return secrets


def apply_options(session, args, path):
    """Put into the session the fields given on the command line."""
    given = vars(args)
    for key in TEXT_FIELDS:
        if key in given:
            session[key] = given[key].strip()
    for key in ('x11', 'agent', 'compress', 'verbose'):
        if key in given:
            session[key] = given[key]
    if 'folder' in given and session['folder']:  # as it is already written
        session['folder'] = (folders.find(path, session['folder'])
                             or session['folder'])
    if 'destination' in given:
        host = given['destination'].strip()
        if '@' in host:
            if given.get('user'):
                raise Failure('give the user once: -u or user@host')
            session['user'], host = host.rsplit('@', 1)
        session['host'] = host
    for key in LIST_FIELDS:
        if key in given:
            session[key] = ' '.join(filter(None, given[key]))
    if 'options' in given:
        session['options'] = [o.strip() for o in given['options'] if o.strip()]
    return session


def save_session(path, session, secrets, forget=()):
    """Validate, put the secrets in the keyring and save (new or existing)."""
    from ssh_sidebar_lib import command
    problem = (command.check_options(session['options'])
               or store.validate(session))
    if problem:
        raise Failure(problem)
    shlex.split(session['extra_args'])
    if store.name_taken(store.load(path), session):
        raise Failure('a session named "%s" already exists' % session['name'])
    added = []  # kinds that were not in the keyring before
    vault = None
    if secrets or forget:
        from ssh_sidebar_lib import vault
    try:
        for kind, value in secrets.items():
            from ssh_sidebar_lib.i18n import tr
            vault.store(session['id'], kind,
                        tr('vault_label_' + kind, name=session['name']), value)
            if not session['has_' + kind]:
                added.append(kind)
                session['has_' + kind] = True
        for kind in forget:
            if session['has_' + kind]:
                vault.clear(session['id'], kind)
                session['has_' + kind] = False
        # Read again: Terminator may have saved while the keyring was busy
        others = [s for s in store.load(path) if s['id'] != session['id']]
        store.save(path, others + [session])
    except BaseException:
        for kind in added:  # do not leave orphans in the keyring
            vault.clear(session['id'], kind)
        raise


# Commands --------------------------------------------------------------------

def cmd_list(args, path):
    sessions = load(path)
    if args.folder is not None:
        key = store.name_key(args.folder)
        sessions = [s for s in sessions if store.name_key(s['folder']) == key]
    words = ' '.join(args.words).casefold().split()
    sessions = [s for s in sessions if store.matches(s, words)]
    if args.json:
        data = transfer.build(sessions)[0]['sessions']
        print(json.dumps(data, ensure_ascii=False, indent=2))
    elif not sys.stdout.isatty():  # stable format for scripts
        for session in sessions:
            print('\t'.join(filter(None, (
                printable(session['name']), store.address(session),
                printable(session['folder'])))))
    else:
        listed = folders.load(path, sessions)  # those of what is shown
        if args.folder is None and not words:  # and the empty ones
            listed = folders.load(path, load_quietly(path))
        elif args.folder is not None:
            listed = [f for f in folders.load(path, load_quietly(path))
                      if store.name_key(f['name'])
                      == store.name_key(args.folder)]
        else:
            used = {store.name_key(s['folder']) for s in sessions}
            listed = [f for f in listed
                      if store.name_key(f['name']) in used]
        if not sessions and not listed:
            print('No session found.')
            return
        table(('NAME', 'ADDRESS', 'DESCRIPTION'), grouped(sessions, listed))


def cmd_show(args, path):
    from ssh_sidebar_lib import command
    session = find(load(path), args.name)
    line = command.preview(session)
    if args.json:
        data = transfer.build([session])[0]['sessions'][0]
        print(json.dumps(dict(data, command=line), ensure_ascii=False,
                         indent=2))
        return
    rows = []
    for key in transfer.FIELDS:
        value = session[key]
        if value in ('', False, []):
            continue
        if isinstance(value, list):
            value = '\n'.join(value)
        elif value is True:
            value = 'yes'
        label = key.replace('_', ' ')
        for number, text in enumerate(str(value).split('\n')):
            rows.append(('' if number else label, printable(text)))
    for kind, flag in transfer.SECRETS.items():
        if session[flag]:
            rows.append((kind, 'saved in the keyring'))
    rows.append(('command', printable(line)))
    width = max(len(label) for label, _ in rows)
    for label, value in rows:
        print('%s  %s' % (paint(label.ljust(width), '1'), value))


def cmd_connect(args, path):
    from ssh_sidebar_lib import askpass
    session = find(load(path), args.name)
    sys.stdout.flush()
    askpass.launch(['--file', path, '--run', session['id']])


def cmd_add(args, path):
    session = apply_options(store.new_session(), args, path)
    save_session(path, session, read_secrets(args))
    print('Session "%s" added.' % session['name'])


def cmd_edit(args, path):
    session = dict(find(load(path), args.session))
    before = dict(session)
    apply_options(session, args, path)
    forget = [kind for kind in transfer.SECRETS
              if getattr(args, 'forget_' + kind, False)]
    secrets = read_secrets(args)
    if session == before and not secrets and not forget:
        raise Failure('nothing to change (see "edit --help")')
    save_session(path, session, secrets, forget)
    print('Session "%s" changed.' % session['name'])


def cmd_remove(args, path):
    session = find(load(path), args.name)
    if not args.yes:
        if not sys.stdin.isatty():
            raise Failure('use --yes to delete without a terminal')
        if input('Delete the session "%s"? [y/N] '
                 % session['name']).strip().lower() not in ('y', 'yes'):
            print('Kept.')
            return
    for kind, flag in transfer.SECRETS.items():
        if session[flag]:
            from ssh_sidebar_lib import vault
            vault.clear(session['id'], kind)
    store.save(path, [s for s in store.load(path) if s['id'] != session['id']])
    print('Session "%s" deleted.' % session['name'])


def cmd_folder(args, path):
    sessions = load(path)
    if args.action == 'list':
        for folder in folders.load(path, sessions):
            key = store.name_key(folder['name'])
            count = sum(store.name_key(s['folder']) == key for s in sessions)
            print('%s\t%d' % (printable(folder['name']), count))
        return
    if args.action == 'add':
        if not folders.create(path, args.folder):
            raise Failure('empty name, or the folder already exists')
        print('Folder "%s" created.' % args.folder.strip())
        return
    name = folders.find(path, args.folder)
    if not name:
        raise Failure('no folder named "%s"' % args.folder)
    if args.action == 'show':  # the same output as "list --folder"
        cmd_list(argparse.Namespace(folder=name, words=[], json=args.json),
                 path)
    elif args.action == 'rename':
        if not folders.rename(path, name, args.new_name):
            raise Failure('empty name, or the folder already exists')
        print('Folder "%s" renamed to "%s".' % (name, args.new_name.strip()))
    else:
        folders.delete(path, name)
        print('Folder "%s" deleted; its sessions were kept.' % name)


def cmd_export(args, path):
    lookup = None
    if args.with_passwords:
        from ssh_sidebar_lib import vault
        lookup = vault.lookup
        warn('the export has passwords in plain text')
    data, missing = transfer.build(load(path), lookup)
    if missing:
        warn('%d passwords were not found in the keyring' % missing)
    if args.output == '-':
        print(json.dumps(data, ensure_ascii=False, indent=2))
    else:
        store.write(os.path.abspath(args.output), data)
        print('%d sessions exported to %s' % (len(data['sessions']),
                                              args.output))


def cmd_import(args, path):
    invalid = 0
    if args.ssh_config:
        from ssh_sidebar_lib import sshconfig
        hosts, _left_out = sshconfig.scan(args.input)
        if not args.replace:
            known = sshconfig.registered(hosts, load(path))
            hosts = [h for h in hosts if h[0] not in known]
        items = sshconfig.items([alias for alias, _address in hosts])
    elif args.input:
        items, invalid = transfer.read(args.input)
    else:
        raise Failure('give a file, or --ssh-config')
    actions, ignored = transfer.plan(
        store.load(path), items,
        lambda _name: 'replace' if args.replace else 'ignore')
    if args.dry_run:
        for session, _secrets, old in actions:
            print('%s %s' % ('replace' if old else 'add',
                             printable(session['name'])))
        print('%d to import, %d kept as they are, %d invalid. Nothing was '
              'changed.' % (len(actions), ignored, invalid))
        return
    vault = None
    if any(secrets or old for _session, secrets, old in actions):
        from ssh_sidebar_lib import vault
    done = transfer.apply(path, actions, vault)
    print('Added: %d, replaced: %d, kept: %d, invalid: %d' % (
        done['added'], done['replaced'], ignored, invalid))
    if done['dropped']:
        warn('%d saved passwords were removed: the destination changed'
             % done['dropped'])
    if done['failed']:
        warn('%d passwords could not be stored' % done['failed'])


def installed_script():
    """The copy in Terminator's plugins folder, else the one running."""
    path = os.path.join(os.path.dirname(default_file()), 'plugins',
                        'ssh_sidebar_lib', 'ssh-sidebar-cli.py')
    return path if os.path.isfile(path) else os.path.realpath(__file__)


def cmd_completion(args, _path):
    sys.stdout.write(completion.script(args.shell, installed_script(),
                                       os.path.expanduser('~')))


def upgrade_config(folder):
    """Convert the files of an older version before using them."""
    result = migrate.upgrade(folder)
    if result.status == 'upgraded' and result.backups:
        warn('the configuration was converted; the files of version %s are '
             'in %s' % (result.version, ', '.join(sorted(result.backups))))
    elif result.status == 'newer':
        warn('the configuration is of a newer version (%s)' % result.version)


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if argv[:2] == ['__complete', '--']:  # asked by the completion scripts
        completion.answer(argv[2:], parser(), default_file())
        return 0
    if not argv:  # no arguments: the same as --help
        parser().print_help()
        return 0
    args = parser().parse_args(argv)
    path = os.path.abspath(args.file)
    try:
        if args.command != 'completion' and path == default_file():
            upgrade_config(os.path.dirname(path))
        globals()['cmd_' + args.command](args, path)
        sys.stdout.flush()
    except (KeyboardInterrupt, EOFError):
        return 130
    except BrokenPipeError:  # e.g. piped to head
        os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())
        return 0
    except Exception as ex:  # invalid data, unreadable file, locked keyring
        print('error: %s' % ex, file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
