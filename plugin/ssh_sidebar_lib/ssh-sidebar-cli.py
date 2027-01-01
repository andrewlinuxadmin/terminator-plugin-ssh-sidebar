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
        completion, destination, files, folders, migrate, recent, risk, store,
        transfer, trash)
from ssh_sidebar_lib.version import VERSION

TEXT_FIELDS = ('name', 'folder', 'port', 'user', 'identity', 'jump',
               'keepalive', 'remote_command', 'after_command', 'description',
               'extra_args', 'profile', 'color')
SFTP_CHOICES = ('on', 'off', 'inherit')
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
    command.add_argument('-p', '--port', help='port of the server')
    command.add_argument('-u', '--user', help='user on the server')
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
    command.add_argument('--profile', metavar='NAME',
                         help='Terminator profile of its tabs and splits')
    command.add_argument('--color', metavar='#RRGGBB',
                         help='mark beside the name in the sidebar')
    command.add_argument('--sftp', choices=SFTP_CHOICES,
                         help='files panel of the sidebar (inherit: as the '
                              'folder or the preferences say)')
    command.add_argument('--follow', choices=SFTP_CHOICES,
                         help='the files panel follows "cd" (changes what is '
                              'run on the server)')
    command.add_argument('--favorite', action='store_true',
                         help='list it under Favorites')
    if editing:
        command.add_argument('--no-favorite', dest='favorite',
                             action='store_false',
                             help='take it out of Favorites')
    command.add_argument('-J', '--jump', metavar='HOST', help='jump host')
    for flag, dest, text in (('-L', 'local_forwards', 'local forward'),
                             ('-R', 'remote_forwards', 'remote forward'),
                             ('-D', 'dynamic_forwards', 'SOCKS proxy')):
        command.add_argument(flag, dest=dest, action='append', metavar='SPEC',
                             help=text + ' (may be repeated)')
    command.add_argument('-o', dest='options', action='append',
                         metavar='Key=value',
                         help='ssh option (may be repeated)')
    command.add_argument('--keepalive', metavar='SECONDS',
                         help='seconds between keep-alive messages')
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


def _password_choice(command):
    """For changes of folders that would send saved passwords elsewhere."""
    choice = command.add_mutually_exclusive_group()
    choice.add_argument('--keep-password', action='store_true',
                        default=False, help='keep saved passwords although '
                        'their destination changes')
    choice.add_argument('--forget-password', action='store_true',
                        default=False, help='delete them')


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
    show.add_argument('name', help='session name')
    show.add_argument('--json', action='store_true', help='print JSON')

    connect = add_command('connect', 'connect to a session in this terminal')
    connect.add_argument('name', help='session name')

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
    edit.add_argument('--keep-password', action='store_true',
                      help='keep the saved secrets although they will be '
                           'sent to a new destination')

    duplicate = add_command(
        'duplicate', 'copy a session (without its saved passwords)')
    duplicate.add_argument('name', help='session to copy')
    duplicate.add_argument('new_name', nargs='?',
                           help='default: the name and a number')

    removed = add_command('trash', 'removed sessions')
    actions = removed.add_subparsers(dest='action', required=True,
                                     metavar='ACTION')
    actions.add_parser('list', help='list them, the latest first')
    actions.add_parser(
        'restore', help='put a session back').add_argument('trashed')
    for action, text in (('delete', 'delete one for good'),
                         ('empty', 'delete all for good')):
        parser_ = actions.add_parser(action, help=text)
        if action == 'delete':
            parser_.add_argument('trashed')
        parser_.add_argument('-y', '--yes', action='store_true',
                             help='do not ask')

    remove = add_command('remove', 'move a session to the trash')
    remove.add_argument('name', help='session name')
    remove.add_argument('-y', '--yes', action='store_true',
                        help='do not ask')
    remove.add_argument('--permanent', action='store_true',
                        help='delete for good instead of moving to the trash')

    folder = add_command('folder', 'manage folders')
    actions = folder.add_subparsers(dest='action', required=True,
                                    metavar='ACTION')
    actions.add_parser('list', help='list the folders')
    actions.add_parser('add', help='create a folder').add_argument(
        'folder', help='folder path, such as Work/Web')
    shown = actions.add_parser('show', help='list the sessions of a folder')
    shown.add_argument('folder', help='folder path')
    shown.add_argument('--json', action='store_true', help='print JSON')
    rename = actions.add_parser('rename', help='rename a folder')
    rename.add_argument('folder', help='folder path')
    rename.add_argument('new_name', help='new path')
    _password_choice(rename)
    removal = actions.add_parser(
        'remove', help='delete a folder, keeping its sessions')
    removal.add_argument('folder', help='folder path')
    removal.add_argument('-y', '--yes', action='store_true', default=False,
                         help='do not ask')
    _password_choice(removal)
    defaults = actions.add_parser(
        'defaults', help='show or change what the sessions of a folder get',
        argument_default=argparse.SUPPRESS)
    defaults.add_argument('folder', help='folder path')
    defaults.add_argument('-u', '--user', help='user of its sessions')
    defaults.add_argument('-p', '--port', help='port of its sessions')
    defaults.add_argument('-i', '--identity', metavar='FILE',
                          help='private key file')
    defaults.add_argument('-J', '--jump', metavar='HOST', help='jump host')
    defaults.add_argument('--profile', metavar='NAME',
                          help='Terminator profile')
    defaults.add_argument('--color', metavar='#RRGGBB', help='mark in the list')
    defaults.add_argument('--sftp', choices=SFTP_CHOICES,
                          help='files panel of its sessions')
    defaults.add_argument('--follow', choices=SFTP_CHOICES,
                          help='the files panel follows "cd" in its sessions')
    defaults.add_argument('-o', dest='options', action='append',
                          metavar='Key=value',
                          help='ssh option (may be repeated; replaces them '
                               'all; -o "" removes them)')
    defaults.add_argument('--clear', action='store_true',
                          help='remove all the defaults of the folder')
    _password_choice(defaults)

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
    imports.add_argument('--allow-commands', action='store_true',
                         help='keep options that run programs on this '
                              'computer, such as ProxyCommand')
    imports.add_argument('--folder-defaults', action='store_true',
                         help='also give the settings of the file to folders '
                              'that already exist')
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
    for name in files.damaged_config(os.path.dirname(path)):
        warn('%s has formatting errors; a copy is kept before it is rewritten'
             % name)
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


def _sftp(choice):
    return '' if choice == 'inherit' else choice


def apply_options(session, args, path):
    """Put into the session the fields given on the command line."""
    given = vars(args)
    for key in TEXT_FIELDS:
        if key in given:
            session[key] = given[key].strip()
    for key in ('x11', 'agent', 'compress', 'verbose', 'favorite'):
        if key in given:
            session[key] = given[key]
    for key in ('sftp', 'follow'):
        if key in given:
            session[key] = _sftp(given[key])
    if 'folder' in given and session['folder']:  # as it is already written
        session['folder'] = folders.clean(session['folder'])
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


def save_session(path, session, secrets, forget=(), expected=store.ANY):
    """Validate, put the secrets in the keyring and save (new or existing)."""
    from ssh_sidebar_lib import command, risk
    from ssh_sidebar_lib.i18n import tr
    problem = (command.check_options(session['options'])
               or store.validate(session)
               or command.check_extra(session['extra_args'])
               or (risk.bad_names(session) and tr('v_shell_chars')))
    if problem:
        raise Failure(problem)
    if store.name_taken(store.load(path), session):
        raise Failure('a session named "%s" already exists' % session['name'])
    vault, previous = None, {}

    def label(kind):
        from ssh_sidebar_lib.i18n import tr
        return tr('vault_label_' + kind, name=session['name'])

    if secrets or forget:
        from ssh_sidebar_lib import destination, vault
    try:
        if vault:
            previous = destination.remember(
                vault, session, set(secrets) | set(forget))
        for kind, value in secrets.items():
            vault.store(session['id'], kind, label(kind), value)
            session['has_' + kind] = True
        for kind in forget:
            if session['has_' + kind]:
                vault.clear(session['id'], kind)
                session['has_' + kind] = False
        # Read again: Terminator may have saved while the keyring was busy
        store.put(path, session, expected)
    except BaseException:
        if previous:  # the keyring goes back to what the file still says
            destination.put_back(vault, session['id'], previous, label)
        raise


# Commands --------------------------------------------------------------------

def cmd_list(args, path):
    stored = load(path)
    sessions = folders.displayed(path, stored)  # with what folders give
    every = folders.load(path, stored)
    if args.folder is not None:  # with what is inside it
        wanted = folders.key(args.folder)
        sessions = [s for s in sessions
                    if (folders.inside(s['folder'], args.folder) if wanted
                        else not s['folder'])]
        every = [f for f in every
                 if wanted and folders.inside(f['name'], args.folder)]
    words = ' '.join(args.words).casefold().split()
    sessions = [s for s in sessions if store.matches(s, words)]
    if args.json:
        ids = {s['id'] for s in sessions}
        data = transfer.build([s for s in stored if s['id'] in ids])[0]
        print(json.dumps(data['sessions'], ensure_ascii=False, indent=2))
    elif not sys.stdout.isatty():  # stable format for scripts
        for session in sessions:
            print('\t'.join(filter(None, (
                printable(session['name']), store.address(session),
                printable(session['folder'])))))
    else:
        if words:  # only the folders of what was found
            used = {folders.key(part) for s in sessions
                    for part in folders.chain(s['folder'])}
            every = [f for f in every if folders.key(f['name']) in used]
        if not sessions and not every:
            print('No session found.')
            return
        table(('NAME', 'ADDRESS', 'DESCRIPTION'), grouped(sessions, every))


def cmd_show(args, path):
    from ssh_sidebar_lib import command
    session = find(load(path), args.name)
    try:
        line = command.preview(folders.effective(path, session))
    except ValueError as ex:  # the fields are needed to fix it
        line = 'cannot be built: %s' % ex
    given = folders.inherited(path, session['folder'], session['host'])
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
    own = folders.claimed(session)
    for option, folder in given.pop('options', []):
        if folders.option_key(option) not in own:
            rows.append(('option', printable('%s (from the folder "%s")'
                                             % (option, folder))))
    for key, (value, folder) in given.items():
        if not session[key] and folders.FIELD_KEYS.get(key) not in own:
            rows.append((key, printable('%s (from the folder "%s")'
                                        % (value, folder))))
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
    recent.add(path, session['id'])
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
    for kind in forget:
        if (getattr(args, 'ask_' + kind, False)
                or getattr(args, kind + '_stdin', False)):
            raise Failure('give a new %s or forget it, not both' % kind)
    secrets = read_secrets(args)
    if session == before and not secrets and not forget:
        raise Failure('nothing to change (see "edit --help")')
    kept = [kind for kind in transfer.SECRETS
            if before['has_' + kind] and kind not in secrets
            and kind not in forget]
    if (kept and not getattr(args, 'keep_password', False)
            and destination.of(path, before) != destination.of(path, session)):
        raise Failure('this changes where the saved %s is sent: add '
                      '--keep-password, or %s' % (
                          ' and '.join(kept),
                          ' '.join('--forget-' + kind for kind in kept)))
    save_session(path, session, secrets, forget, expected=before)
    print('Session "%s" changed.' % session['name'])


def guarded(args, path, operation):
    """operation(data_file), minding where saved passwords would then go."""
    moved = destination.affected(path, operation)
    if moved and not (args.keep_password or args.forget_password):
        raise Failure('this changes where the saved password of %s is sent: '
                      'add --keep-password or --forget-password' % ', '.join(
                          '"%s"' % s['name'] for s in moved))
    result = operation(path)
    if moved and args.forget_password:
        from ssh_sidebar_lib import vault
        try:
            destination.forget(path, [s['id'] for s in moved], vault)
        except Exception as ex:
            warn('the password stayed in the keyring (%s), but the session no '
                 'longer uses it' % ex)
    return result


def confirmed(args, question):
    if args.yes:
        return True
    if not sys.stdin.isatty():
        raise Failure('use --yes to delete without a terminal')
    return input(question + ' [y/N] ').strip().lower() in ('y', 'yes')


def cmd_duplicate(args, path):
    with store.lock(path):
        sessions = store.load(path)
        source = find(sessions, args.name)
        name = (args.new_name or '').strip()
        if not name:
            name = trash.free_name(sessions, source['name'])
        copy = dict(store.new_session(), **{
            key: value for key, value in source.items()
            if key not in ('id', 'has_password', 'has_passphrase')})
        copy['name'] = name
        save_session(path, copy, {})
    print('Session "%s" added.' % name)


def cmd_trash(args, path):
    trash.purge(path)
    entries = trash.load(path)
    if args.action == 'list':
        if not entries:
            print('No removed sessions.', file=sys.stderr)
        for entry in entries:
            session = entry['session']
            print('\t'.join((printable(session['name']),
                             store.address(session), entry['removed'])))
        return
    if args.action == 'empty':
        if confirmed(args, 'Delete %d sessions for good?' % len(entries)):
            print('%d sessions deleted for good.' % trash.delete(path))
        return
    key = store.name_key(args.trashed)
    found = [e['session'] for e in entries  # the latest of that name
             if store.name_key(e['session']['name']) == key]
    if not found:
        raise Failure('no session named "%s" in the trash' % args.trashed)
    if args.action == 'delete':
        others = len(found) - 1
        note = (' The latest one; %d older stay.' % others) if others else ''
        if confirmed(args, 'Delete "%s" for good?%s' % (args.trashed, note)):
            trash.delete(path, [found[0]['id']])
            print('Session "%s" deleted for good.%s' % (args.trashed, note))
        return
    names = trash.restore(path, [found[0]['id']])
    if not names:
        raise Failure('"%s" cannot be restored: it is invalid or already '
                      'there' % args.trashed)
    print('Session "%s" restored, without saved passwords.' % names[0])


def cmd_remove(args, path):
    session = find(load(path), args.name)
    if not args.yes:
        if not sys.stdin.isatty():
            raise Failure('use --yes to delete without a terminal')
        if input('Remove the session "%s"? [y/N] '
                 % session['name']).strip().lower() not in ('y', 'yes'):
            print('Kept.')
            return
    for kind, flag in transfer.SECRETS.items():
        if session[flag]:
            from ssh_sidebar_lib import vault
            vault.clear(session['id'], kind)
    if args.permanent:
        with store.lock(path):
            store.save(path, [s for s in store.load(path)
                              if s['id'] != session['id']])
        print('Session "%s" deleted for good.' % session['name'])
    else:
        trash.remove(path, [session['id']])
        print('Session "%s" removed; "trash restore" brings it back.'
              % session['name'])


def cmd_folder(args, path):
    sessions = load(path)
    if args.action == 'list':
        for folder in folders.load(path, sessions):
            key = folders.key(folder['name'])
            count = sum(folders.key(s['folder']) == key for s in sessions)
            print('%s\t%d' % (printable(folder['name']), count))
        return
    if args.action == 'add':
        if not folders.create(path, args.folder):
            raise Failure('the name is empty' if not folders.clean(args.folder)
                          else 'a folder with that name already exists')
        print('Folder "%s" created.' % args.folder.strip())
        return
    name = folders.find(path, args.folder)
    if not name:
        raise Failure('no folder named "%s"' % args.folder)
    if args.action == 'show':  # the same output as "list --folder"
        cmd_list(argparse.Namespace(folder=name, words=[], json=args.json),
                 path)
    elif args.action == 'rename':
        if not guarded(args, path, lambda data: folders.rename(
                data, name, args.new_name)):
            raise Failure('the name is empty' if not folders.clean(args.new_name)
                          else 'a folder with that name already exists')
        print('Folder "%s" renamed to "%s".' % (name, args.new_name.strip()))
    elif args.action == 'defaults':
        folder_defaults(args, path, name)
    else:
        lost = [f for f in folders.load(path, sessions)
                if f['defaults'] and folders.inside(f['name'], name)]
        if lost and not confirmed(args, 'The settings of %s are lost, and its '
                                  'sessions may connect differently. Delete?'
                                  % ', '.join('"%s"' % f['name']
                                              for f in lost)):
            print('Kept.')
            return
        guarded(args, path, lambda data: folders.delete(data, name))
        print('Folder "%s" deleted; what it held went to the folder above.'
              % name)


def folder_defaults(args, path, name):
    given = vars(args)
    changes = {key: given[key].strip() for key in folders.DEFAULT_FIELDS
               if key in given}
    for key in ('sftp', 'follow'):
        if key in changes:
            changes[key] = _sftp(changes[key])
    if 'options' in given:
        changes['options'] = [o.strip() for o in given['options']
                              if o.strip()]
    if not changes and 'clear' not in given:
        for key, value in folders.own_defaults(path, name).items():
            for each in value if key == 'options' else [value]:
                print('%s\t%s' % (key, printable(each)))
        above = folders.inherited(path, folders.parent(name))
        options = above.pop('options', [])
        for key, (value, folder) in above.items():
            print('%s\t%s\t(from "%s")' % (key, printable(value),
                                            printable(folder)))
        for option, folder in options:
            print('options\t%s\t(from "%s")' % (printable(option),
                                                printable(folder)))
        return
    values = {} if 'clear' in given else folders.own_defaults(path, name)
    values.update(changes)
    problem = folders.check_defaults(values)
    if problem:
        raise Failure(problem)
    guarded(args, path, lambda data: folders.set_defaults(data, name, values))
    print('Settings of the folder "%s" changed.' % name)


def _is_stdout(path):
    try:
        return os.path.samestat(os.stat(path), os.fstat(1))
    except OSError:
        return False


def cmd_export(args, path):
    lookup = None
    if args.with_passwords:
        from ssh_sidebar_lib import vault
        lookup = vault.lookup
        warn('the export has passwords in plain text')
    sessions = load(path)
    data, missing = transfer.build(sessions, lookup,
                                   transfer.folder_defaults(path, sessions))
    if missing:
        warn('%d passwords were not found in the keyring' % missing)
    if args.output != '-' and _is_stdout(args.output):
        args.output = '-'  # a message would end up in the middle of the JSON
    if args.output == '-':
        print(json.dumps(data, ensure_ascii=False, indent=2))
    else:
        store.write(os.path.abspath(args.output), data, keep_damaged=False,
                    follow=False)
        print('%d sessions exported to %s' % (len(data['sessions']),
                                              args.output))


def cmd_import(args, path):
    invalid, defaults = 0, []
    if args.ssh_config:
        from ssh_sidebar_lib import sshconfig
        other = args.input and os.path.realpath(args.input) != os.path.realpath(
            os.path.expanduser(sshconfig.DEFAULT))
        # Reading a configuration runs what it says (Match exec), and ssh has
        # too many ways of writing it to tell beforehand
        if other and not args.allow_commands:
            raise Failure('%s is not your ~/.ssh/config, and it may run '
                          'programs: use --allow-commands if you trust it'
                          % printable(args.input))
        hosts, _left_out = sshconfig.scan(args.input)
        if not args.replace:
            known = sshconfig.registered(hosts, load(path))
            hosts = [h for h in hosts if h[0] not in known]
        items = sshconfig.items([alias for alias, _address in hosts],
                                args.input)
    elif args.input:
        skipped = []
        items, invalid = transfer.read(args.input, skipped)
        for name in skipped:
            warn('skipped as invalid: "%s"' % printable(name))
        defaults = transfer.read_folder_defaults(args.input)
    else:
        raise Failure('give a file, or --ssh-config')
    if not args.ssh_config and not args.allow_commands:
        for session, _secrets in items:
            for part in risk.found(session):
                warn('%s: removed "%s", which may run programs on this '
                     'computer (keep it with --allow-commands)' % (printable(session['name']),
                                                 printable(part)))
        for name, parts in transfer.folder_commands(defaults):
            warn('folder %s: removed "%s", which runs on this computer (keep '
                 'it with --allow-commands)' % (printable(name),
                                                printable(', '.join(parts))))
        items = [(risk.removed(session), secrets)
                 for session, secrets in items]
    for name, parts in transfer.folder_exposures(defaults):
        warn('folder %s: "%s" lets the other side reach this computer'
             % (printable(name), printable(', '.join(parts))))
    for session, _secrets in items if not args.ssh_config else ():
        for command_line in (session['remote_command'],
                             session['after_command']):
            if command_line:
                warn('%s: runs on the server: "%s"'
                     % (printable(session['name']), printable(command_line)))
        for part in risk.exposed(session):
            warn('%s: "%s" lets the other side reach this computer'
                 % (printable(session['name']), printable(part)))
    actions, ignored = transfer.plan(
        store.load(path), items,
        lambda _name: 'replace' if args.replace else 'ignore')
    new = []
    for name, values, exists in transfer.new_defaults(
            defaults, path, not args.allow_commands):
        text = printable('%s: %s' % (name, transfer.describe_defaults(values)))
        if exists and not args.folder_defaults:
            warn('existing folder not changed (use --folder-defaults): ' + text)
        else:
            new.append((name, values, exists))
            print('folder settings: ' + text)
    if args.dry_run:
        for session, _secrets, old in actions:
            print('%s %s' % ('replace' if old else 'add',
                             printable(session['name'])))
        for name in transfer.forgotten(path, actions, new):
            print('saved password removed (destination changes): '
                  + printable(name))
        print('%d to import, %d kept as they are, %d invalid. Nothing was '
              'changed.' % (len(actions), ignored, invalid))
        return
    vault = None
    if new or any(secrets or old for _session, secrets, old in actions):
        from ssh_sidebar_lib import vault
    done = transfer.apply(path, actions, vault, new)
    print('Added: %d, replaced: %d, kept: %d, invalid: %d' % (
        done['added'], done['replaced'], ignored, invalid))
    if done['dropped']:
        warn('%d saved passwords were removed, the destination changed: %s'
             % (done['dropped'],
                printable(', '.join(done['forgotten']))))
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
    from ssh_sidebar_lib import i18n
    language = i18n.preference()
    i18n.use('en')  # the command line speaks one language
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
    except OSError as ex:
        text = '%s: %s' % (ex.filename, ex.strerror) if ex.filename else ex
        print('error: %s' % text, file=sys.stderr)
        return 1
    except Exception as ex:  # invalid data, locked keyring
        print('error: %s' % ex, file=sys.stderr)
        return 1
    finally:
        i18n.use(language)
    return 0


if __name__ == '__main__':
    sys.exit(main())
