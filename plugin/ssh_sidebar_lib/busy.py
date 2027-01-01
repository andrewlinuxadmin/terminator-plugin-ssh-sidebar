"""Is a terminal waiting at its shell, or running something else?"""

import os

SHELLS = ('ash', 'bash', 'csh', 'dash', 'elvish', 'fish', 'ksh', 'nu', 'pwsh',
          'sh', 'tcsh', 'xonsh', 'zsh')


def _read(pid, name):
    with open('/proc/%d/%s' % (pid, name), encoding='utf-8',
              errors='replace') as handle:
        return handle.read()


def _runs_a_script(pid):
    """Was this shell started to run a script or a command?"""
    arguments = _read(pid, 'cmdline').split('\0')[1:]
    for argument in arguments:
        if argument.startswith('--') or not argument:
            continue
        if argument.startswith('-'):
            if 'c' in argument:
                return True
            continue
        return True  # a file name
    return False


def command_line(terminal):
    """The arguments of what runs in the foreground; None if not known."""
    try:
        group = os.tcgetpgrp(terminal.vte.get_pty().get_fd())
        return _read(group, 'cmdline').split('\0')[:-1]
    except (OSError, AttributeError, TypeError, ValueError):
        return None


def folder(terminal):
    """Where what runs in the foreground is; None if not known."""
    try:
        group = os.tcgetpgrp(terminal.vte.get_pty().get_fd())
        return os.readlink('/proc/%d/cwd' % group)
    except (OSError, AttributeError, TypeError, ValueError):
        return None


def program(terminal):
    """What is running in the foreground, or None if a shell is waiting.

    None too when it cannot be known.
    """
    try:
        group = os.tcgetpgrp(terminal.vte.get_pty().get_fd())
        name = _read(group, 'comm').strip()
        if name.lstrip('-') not in SHELLS:
            return name
        # Another shell than the terminal's own: a script, or a nested shell
        if group != getattr(terminal, 'pid', group) and _runs_a_script(group):
            return name
    except (OSError, AttributeError, TypeError, ValueError):
        pass
    return None
