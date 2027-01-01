"""Build the ssh command line from a session."""

import os
import re
import shlex
import subprocess

from ssh_sidebar_lib import risk
from ssh_sidebar_lib.i18n import tr

ASKPASS = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                       'askpass.py')


# Run on the server by sh: the command, then an interactive shell that stays. With
# bash the command runs inside that shell (aliases and variables are kept); other
# shells only inherit what it exports, and the current directory.
AFTER_SCRIPT = r"""c=%s
if [ "${SHELL##*/}" = bash ] && f=$(mktemp); then
    { printf '%%s\n' 'rm -f -- "$BASH_SOURCE"' \
        '[ -r /etc/profile ] && . /etc/profile' \
        'for f in ~/.bash_profile ~/.bash_login ~/.profile ~/.bashrc; do [ -r "$f" ] && { . "$f"; break; }; done'
      printf '%%s\n' "$c"; } > "$f"
    exec "$SHELL" --rcfile "$f" -i
fi
command eval "$c"
exec "${SHELL:-/bin/sh}" -l
"""


def after_connecting(line):
    """The remote command that runs line and keeps the session open."""
    return 'exec sh -c ' + shlex.quote(AFTER_SCRIPT % shlex.quote(line))


def check_options(options):
    """The problem with the -o options before saving them, or None.

    The format has to be Key=value; then ssh itself says if it knows the option
    and accepts the value (-G only reads the configuration, nothing connects).
    """
    for option in options:
        if not re.fullmatch(r'[A-Za-z][A-Za-z0-9]*=(?!\s)[^=\s].*', option):
            # "-o Key value", "Key value" and "Key = value" have a clear fix
            parts = re.fullmatch(
                r'(?:-o\s*)?([A-Za-z][A-Za-z0-9]*)(?:\s*=\s*|\s+)([^=\s].*)',
                option)
            if parts:
                return tr('v_option_format', option=option,
                          suggestion='%s=%s' % parts.groups())
            return tr('v_option', option=option)
        try:
            done = subprocess.run(
                ['ssh', '-F', '/dev/null', '-G', '-o', option, '--',
                 'host.invalid'], capture_output=True, text=True, timeout=10)
        except (OSError, subprocess.TimeoutExpired):
            continue  # cannot ask: the format is all that can be checked
        if done.returncode:
            errors = done.stderr.strip().splitlines() or ['?']
            errors[-1] = re.sub(r'^command-line: line \d+: ', '', errors[-1])
            return tr('v_option_ssh', option=option, error=errors[-1])
    return None


def check_extra(text):
    """The problem with the extra arguments before saving them, or None.

    ValueError if the quotes do not close.
    """
    for flag, value in risk.parse(text):
        if value == '':
            return tr('v_extra_value', flag='-' + flag)
    words = risk.stray(text)
    return tr('v_extra_word', word=words[0]) if words else None


def build_args(session):
    args = ['ssh']
    if session['port']:
        args += ['-p', session['port']]
    if session['identity']:
        args += ['-i', session['identity']]
    if session['x11'] in ('X', 'Y'):
        args.append('-' + session['x11'])
    for key, flag in (('agent', '-A'), ('compress', '-C'), ('verbose', '-v')):
        if session[key]:
            args.append(flag)
    if session['jump']:
        args += ['-J', session['jump']]
    for key, flag in (('local_forwards', '-L'), ('remote_forwards', '-R'),
                      ('dynamic_forwards', '-D')):
        for spec in session[key].split():
            args += [flag, spec]
    if session['keepalive']:
        args += ['-o', 'ServerAliveInterval=' + session['keepalive']]
    for option in session['options']:
        args += ['-o', option]
    if risk.stray(session['extra_args']):
        raise ValueError(tr('v_extra_word',
                            word=risk.stray(session['extra_args'])[0]))
    problem = check_extra(session['extra_args'])
    if problem:
        raise ValueError(problem)
    args += shlex.split(session['extra_args'])
    if session['remote_command'] or session['after_command']:
        args.append('-t')   # commands such as top and tmux need a terminal
    destination = session['host']
    if session['user']:
        destination = session['user'] + '@' + destination
    args += ['--', destination]
    if session['after_command']:
        args.append(after_connecting(session['after_command']))
    elif session['remote_command']:
        args.append(session['remote_command'])
    return args


def preview(session):
    """The command for people to read, without the script around it."""
    after = session['after_command']
    args = build_args(dict(session, after_command=''))
    if after:
        args.insert(args.index('--'), '-t')
        args.append(after + '; exec $SHELL')
    return ' '.join(shlex.quote(arg) for arg in args)


def default_data_file():
    folder = os.path.dirname(ASKPASS)  # <config>/plugins/ssh_sidebar_lib
    return os.path.join(os.path.dirname(os.path.dirname(folder)),
                        'ssh_servers.json')


def shell_line(session, data_file):
    """The line to be typed in the shell. It never contains the password.

    With a saved password, ssh is started through askpass.py, which prepares the
    environment so that ssh asks it for the password.
    """
    args = build_args(session)
    prefix = [ASKPASS]
    if data_file != default_data_file():
        prefix += ['--file', data_file]
    # fish and csh quote these differently: the launcher runs ssh without them
    if session['after_command'] or any(
            c in arg for arg in args for c in "'\\!"):
        # (and the script of after_command is long)
        args = prefix + ['--run', session['id']]
    elif session['has_password'] or session['has_passphrase']:
        args = prefix + ['--ssh', session['id']] + args
    return ' '.join(shlex.quote(arg) for arg in args)
