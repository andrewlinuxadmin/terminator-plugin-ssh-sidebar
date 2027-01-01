"""A session from the command line of an ssh that is running (no Gtk here).

The command line is not trusted: whatever it holds goes through the session form
and what may run programs is shown before (risk.py). A password is never there
to be taken: ssh does not accept one as an argument.
"""

import base64
import os
import re
import shlex

from ssh_sidebar_lib import command, risk, store

# -o names that have their own field
FIELDS = {'port': 'port', 'user': 'user', 'proxyjump': 'jump',
          'serveraliveinterval': 'keepalive'}
FLAGS = {'A': ('agent', True), 'C': ('compress', True), 'v': ('verbose', True),
         'X': ('x11', 'X'), 'Y': ('x11', 'Y')}
VALUES = {'p': 'port', 'l': 'user', 'J': 'jump', 'i': 'identity'}
FORWARDS = {'L': 'local_forwards', 'R': 'remote_forwards',
            'D': 'dynamic_forwards'}


def split(argv):
    """(parts as risk.parse gives them, destination, remote command, how
    many parts came before the destination)."""
    parts, destination, index, at = [], None, 1, 0
    while index < len(argv):
        token = argv[index]
        index += 1
        if token == '--':
            if destination is None and index < len(argv):
                destination, at = argv[index], len(parts)
                index += 1
            break
        if len(token) > 1 and token[0] == '-':
            for position, flag in enumerate(token[1:], 1):
                if flag not in risk._WITH_VALUE:
                    parts.append((flag, None))
                    continue
                value = token[position + 1:]
                if not value and index < len(argv):
                    value = argv[index]
                    index += 1
                parts.append((flag, value))
                break
        elif destination is None:
            destination, at = token, len(parts)  # options may follow
        else:
            index -= 1
            break
    return parts, destination, argv[index:], at


def _own(option, sockets):
    """Is it what the files panel added to the line?"""
    name, _, value = option.partition('=')
    name = name.lower()
    return sockets and os.path.dirname(value) == sockets and name == 'controlpath'


def _command(words):
    """The command typed by the user, without the scripts of the plugin."""
    line = ' '.join(words)
    # How the plugin writes it; 0.7 began with "exec"
    script = line[len(command.WITHOUT_SH):] \
        if line.startswith(command.WITHOUT_SH) else line
    if script.startswith(("sh -c 's=$(printf ", "exec sh -c 's=$(echo ")):
        return '', _followed(script)  # following the folder
    if script.startswith(('sh -c ', 'exec sh -c ')):
        try:
            inside = _argument(script)
            first = inside.split('\n')[0]
            if first.startswith('c=') and 'SSH_SIDEBAR' not in line \
                    and 'command eval "$c"' in inside:
                return '', shlex.split(inside[2:])[0]  # "Run on connect"
        except (ValueError, IndexError):
            pass
    return line, ''


def _argument(line):
    """What "sh -c" is given."""
    words = shlex.split(line)
    return words[words.index('-c') + 1]


def _followed(line):
    """The "Run on connect" inside the script that follows the folder."""
    try:
        inside = _argument(line)
        octal = re.match(r's=\$\(printf "((?:\\[0-7]{3})+)"\)', inside)
        if octal:
            script = bytes(int(code, 8) for code
                           in octal.group(1)[1:].split('\\')).decode()
        else:
            coded = re.match(r's=\$\(echo ([A-Za-z0-9+/=]+) ', inside).group(1)
            script = base64.b64decode(coded, validate=True).decode()
        if not script.startswith('c=') or '.ssh_sidebar' not in script:
            return ''
        return shlex.split(script[2:])[0]
    except (ValueError, IndexError, AttributeError):
        return ''


def _local(path, cwd):
    """A file ssh was given, as it is found from anywhere."""
    if not cwd or not path or path.startswith(('/', '~', '%', '$')) \
            or path == 'none':
        return path
    return os.path.normpath(os.path.join(cwd, path))


def from_argv(argv, sockets=None, cwd=None):
    """A new session with what the ssh command line says, or None.

    sockets: the folder of the panel's sockets, whose options are left out.
    cwd: where it runs, for the files it names.
    """
    if not argv or os.path.basename(argv[0]) != 'ssh':
        return None
    parts, destination, words, at = split(argv)
    if not destination:
        return None
    session = store.new_session()
    options, extra, keys = [], [], []
    ours = any(flag == 'o' and _own(value or '', sockets)
               for flag, value in parts)
    seen_t = False
    address = destination
    if address.startswith('ssh://'):
        address = address[len('ssh://'):].rstrip('/')
        head, colon, port = address.rpartition(':')
        if colon and port.isdigit():
            address = head
        else:
            port = ''
    else:
        port = ''
    user, _at, host = address.rpartition('@')
    # As ssh: what comes first in the line wins
    named = {'user': user, 'port': port}
    for number, (flag, value) in enumerate(parts + [(None, None)]):
        if number == at:
            for key, found in named.items():
                session[key] = session[key] or found
        if flag is None:
            break
        if flag in FLAGS:
            key, found = FLAGS[flag]
            session[key] = found
        elif flag in VALUES and flag != 'i':
            session[VALUES[flag]] = session[VALUES[flag]] or value or ''
        elif flag == 'i':
            keys.append(_local(value or '', cwd))
        elif flag in FORWARDS:
            key = FORWARDS[flag]
            if value and not any(c.isspace() for c in value):
                session[key] = ' '.join(filter(None, (session[key], value)))
            else:
                extra.append((flag, value))
        elif flag == 't':
            seen_t = True
        elif flag == 'o':
            name = risk.option_name(value or '')
            if ours and (name or '') in ('controlmaster', 'controlpersist',
                                         'controlpath'):
                continue
            if name in FIELDS:
                found = risk.PLAIN.fullmatch(value.strip()).group(2)
                session[FIELDS[name]] = session[FIELDS[name]] or found
            elif name == 'identityfile':
                found = risk.PLAIN.fullmatch(value.strip()).group(2)
                options.append('IdentityFile=' + _local(found, cwd))
            else:
                options.append(value or '')
        else:
            extra.append((flag, value))
    if keys:
        session['identity'] = keys[0]
        options += ['IdentityFile=' + key for key in keys[1:]]
    session['host'] = host.strip('[]')
    session['name'] = session['host']
    session['options'] = options
    session['extra_args'] = risk._join(extra)
    command, after = _command(words)
    session['remote_command'], session['after_command'] = command, after
    if seen_t and not (command or after or words):
        session['extra_args'] = ' '.join(filter(None, (
            session['extra_args'], '-t')))
    return session
