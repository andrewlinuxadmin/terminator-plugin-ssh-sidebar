"""Build the ssh command line from a session."""

import os
import shlex

ASKPASS = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                       'askpass.py')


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
    args += shlex.split(session['extra_args'])
    if session['remote_command']:
        args.append('-t')   # commands such as top and tmux need a terminal
    destination = session['host']
    if session['user']:
        destination = session['user'] + '@' + destination
    args += ['--', destination]
    if session['remote_command']:
        args.append(session['remote_command'])
    return args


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
    if session['has_password'] or session['has_passphrase']:
        prefix = [ASKPASS]
        if data_file != default_data_file():
            prefix += ['--file', data_file]
        args = prefix + ['--ssh', session['id']] + args
    return ' '.join(shlex.quote(arg) for arg in args)
