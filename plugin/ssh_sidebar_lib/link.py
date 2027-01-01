"""The connection of a terminal, shared with the files panel (no Gtk here).

The ssh typed in the terminal is a ControlMaster. The panel opens short
channels in it, so nothing is asked again and no second connection is made.
"""

import json
import os
import secrets
import stat
import subprocess
import time

from ssh_sidebar_lib import command, log, private, settings

# A socket path has 108 bytes, and ssh adds 17 characters while creating it
MAX_PATH = 88
# What the channel clients call the server: they never connect by themselves
NAME = 'ssh-sidebar'


def socket_folder():
    """A private folder short enough for sockets; OSError if there is none."""
    for base in (None, '/tmp'):
        folder = private.runtime(base)
        if len(os.fsencode(os.path.join(folder, 'c-' + 'x' * 12))) <= MAX_PATH:
            return folder
    raise OSError('no folder for sockets')


def new():
    """A link for a connection about to be typed."""
    return {'control': os.path.join(socket_folder(),
                                    'c-' + secrets.token_hex(6)),
            'token': secrets.token_hex(8)}


# It runs on the interface's thread and may be slow (DNS, "Match exec"):
# connecting to several terminals asks once
_answers = {}  # (arguments, times of the files) -> (when, output)
ANSWERS_KEPT = 20  # seconds: included files are not watched


def _read_configuration(args):
    """The output of "ssh -G", or None if it fails."""
    times = []
    for path in ('~/.ssh/config', '/etc/ssh/ssh_config'):
        try:
            times.append(os.stat(os.path.expanduser(path)).st_mtime_ns)
        except OSError:
            times.append(None)
    key = tuple(args), tuple(times), os.environ.get('HOME')
    found = _answers.get(key)
    if found and time.monotonic() - found[0] < ANSWERS_KEPT:
        return found[1]
    done = subprocess.run(args, capture_output=True, text=True, timeout=5,
                          errors='replace')
    if done.returncode:
        return None
    _answers[key] = time.monotonic(), done.stdout
    return done.stdout


def inspect(session):
    """What ssh makes of the session and of the user's configuration:
    {'remotecommand': ..., 'controlpath': ..., 'user': ..., 'hostname': ...},
    or None if it cannot be asked. -G only reads the configuration."""
    try:
        args = command.build_args(session)
        args.insert(1, '-G')
        output = _read_configuration(args)
    except (OSError, ValueError, subprocess.SubprocessError):
        return None
    if output is None:
        return None
    found = dict(line.split(' ', 1) for line in output.splitlines()
                 if ' ' in line)
    for name in ('remotecommand', 'controlpath'):
        if found.get(name) == 'none':
            del found[name]
    return found


def _wanted(session, config_dir, name):
    """Is "sftp" or "follow" on, for the session or in the preferences?"""
    general = 'on' if settings.load(config_dir)[name] else 'off'
    return (session[name] or general) == 'on'


def adapt(link, session, config_dir, found=None):
    """Adjust the link to what the configuration already says.

    A RemoteCommand there cannot go together with a command of ours, and a
    ControlPath of the user's own is used, not replaced.
    """
    found = inspect(session) if found is None else found
    if found is None:
        return None
    link['follow'] = _wanted(session, config_dir, 'follow') \
        and command.can_follow(session) and 'remotecommand' not in found
    link['mux'] = 'controlpath' not in found
    if not link['mux']:
        link['control'] = found['controlpath']
    return link


def for_session(session, config_dir):
    """What to note about a connection of this (effective) session.

    A link if the files panel is wanted, else {'off': True}; None if no socket
    can be made or ssh cannot be asked (the connection is then as without the
    panel).
    """
    if not _wanted(session, config_dir, 'sftp'):
        return {'off': True}
    try:
        found = new()
    except OSError as ex:
        log.error('files_no_socket', ex)
        return None
    answer = inspect(session)
    if answer is None \
            or adapt(found, session, config_dir, answer) is None:
        return None
    user = session['user'] or answer.get('user') or ''
    # Shown by the panel: which server this is
    found['name'] = session['name']
    found['session'] = session.get('id')  # to connect again
    found['color'] = session.get('color')
    found['address'] = '%s@%s' % (user, answer.get('hostname')
                                  or session['host'])
    # The address alone may be the same for two servers (port, jump host)
    found['identity'] = json.dumps(
        [session.get('id')] + [answer.get(key) for key in (
            'user', 'hostname', 'port', 'proxyjump', 'proxycommand',
            'hostkeyalias')])
    return found


def identity(link):
    """What tells one server from another, the same across connections."""
    return link.get('identity') or link.get('address') or ''


def usable(link):
    """Is there a socket, in a folder only this user can write to?"""
    try:
        folder = os.path.dirname(link['control']) or '.'
        if link.get('mux', True):
            private.folder(folder)
        else:  # the user's own folder: checked, never created
            there = os.stat(folder)
            if there.st_uid != os.getuid() or there.st_mode & 0o022:
                return False
        found = os.lstat(link['control'])
    except (OSError, KeyError):
        return False
    return stat.S_ISSOCK(found.st_mode) and found.st_uid == os.getuid()


def client(link, *options):
    """The start of an ssh command that only uses the terminal's connection.

    No configuration is read, and if the connection is gone ssh fails
    (ProxyCommand) instead of making a new one.
    """
    return ['ssh', '-F', '/dev/null',
            '-o', 'ControlPath=' + link['control'].replace('%', '%%'),
            '-o', 'ControlMaster=no', '-o', 'ProxyCommand=false',
            '-o', 'BatchMode=yes', '-o', 'ForwardAgent=no',
            '-o', 'ForwardX11=no', '-o', 'ClearAllForwardings=yes',
            '-o', 'PermitLocalCommand=no', '-T', *options]


def sftp_command(link):
    return client(link, '-s') + ['--', NAME, 'sftp']


def exec_command(link, command):
    return client(link) + ['--', NAME, command]


def alive(link):
    """Does the master answer?"""
    if not usable(link):
        return False
    try:
        return subprocess.run(
            client(link, '-O', 'check') + ['--', NAME], capture_output=True,
            timeout=10).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def folder_of(link, uri):
    """The folder in an OSC 7 URI of this link, or None.

    Only URIs with the token of the connection count: the local shell and other
    servers send their own.
    """
    prefix = 'file://%s.ssh_sidebar/' % link.get('token')
    if not uri or not uri.startswith(prefix):
        return None
    raw = _unquote(uri[len(prefix) - 1:])
    if b'\0' in raw:
        return None
    return raw.decode('utf-8', 'surrogateescape')


def _unquote(text):
    from urllib.parse import unquote_to_bytes
    return unquote_to_bytes(text.encode('utf-8', 'surrogateescape'))
