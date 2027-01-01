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
if [ "${SHELL##*/}" = bash ] && f=$(mktemp 2>/dev/null); then
    { printf '%%s\n' 'rm -f -- "$BASH_SOURCE"' \
        '[ -r /etc/profile ] && . /etc/profile' \
        'for f in ~/.bash_profile ~/.bash_login ~/.profile ~/.bashrc; do [ -r "$f" ] && { . "$f"; break; }; done'
      printf '%%s\n' "$c"; } > "$f" && exec "$SHELL" --rcfile "$f" -i
fi
command eval "$c"
exec "${SHELL:-/bin/sh}" -l
"""


# Before the script: without sh the login shell is all there is. The script goes
# without "exec", which a restricted shell does not let through
WITHOUT_SH = 'sh -c "exit 0" || exec $SHELL -l; '


def after_connecting(line):
    """The remote command that runs line and keeps the session open."""
    return WITHOUT_SH + 'sh -c ' + shlex.quote(
        AFTER_SCRIPT % shlex.quote(line))


# The files panel follows the terminal through OSC 7, sent before each prompt as
# file://<token>.ssh_sidebar/<folder>. The "_" makes it no valid host name, so
# Terminator does not take the server's folder for a local one when it splits the
# terminal: it falls back to the folder of the local shell.
FOLLOW_HOST = '.ssh_sidebar'

CWD_FUNCTION = r'''__ssh_sidebar_cwd() {
    local LC_ALL=C s=$PWD e= c n i
    for (( i = 0; i < ${#s}; i++ )); do
        c=${s:$i:1}
        case $c in
            [a-zA-Z0-9/._~-]) ;;
            *) printf -v n '%%d' "'$c"; printf -v c '%%%%%%02X' $(( n & 255 )) ;;
        esac
        e=$e$c
    done
    printf '\033]7;file://%(host)s%%s\007' "$e"
}
'''

# The shell of a followed connection is not a login shell, where "logout" fails
BASH_HOOK = r'''logout() {
    [ -r ~/.bash_logout ] && . ~/.bash_logout
    builtin exit "$@"
}
if [[ $(declare -p PROMPT_COMMAND 2>/dev/null) == 'declare -a'* ]]; then
    PROMPT_COMMAND+=(__ssh_sidebar_cwd)
else
    PROMPT_COMMAND=${PROMPT_COMMAND:+$PROMPT_COMMAND$'\n'}__ssh_sidebar_cwd
fi
'''

# Read by zsh from a temporary ZDOTDIR; it removes itself and gives ZDOTDIR back,
# so that the other files of the user are read as usual
ZSH_ENV = r'''rm -f -- "$ZDOTDIR/.zshenv"; rmdir -- "$ZDOTDIR" 2>/dev/null
if (( ${+SSH_SIDEBAR_ZDOTDIR} )); then
    export ZDOTDIR=$SSH_SIDEBAR_ZDOTDIR; unset SSH_SIDEBAR_ZDOTDIR
else
    unset ZDOTDIR
fi
[[ -r ${ZDOTDIR:-$HOME}/.zshenv ]] && source "${ZDOTDIR:-$HOME}/.zshenv"
%(function)sautoload -Uz add-zsh-hook && add-zsh-hook precmd __ssh_sidebar_cwd
'''

# Like AFTER_SCRIPT, with the hook. sshd shows no "message of the day" when it is
# given a command, so the script does.
FOLLOW_SCRIPT = r'''c=%(command)s
[ -r /etc/motd ] && [ ! -e "$HOME/.hushlogin" ] && cat /etc/motd 2>/dev/null
if [ "${SHELL##*/}" = bash ] && command -v cat >/dev/null 2>&1 \
        && f=$(mktemp 2>/dev/null); then
    { printf '%%s\n' 'rm -f -- "$BASH_SOURCE"' \
        '[ -r /etc/profile ] && . /etc/profile' \
        'for f in ~/.bash_profile ~/.bash_login ~/.profile ~/.bashrc; do [ -r "$f" ] && { . "$f"; break; }; done'
      cat <<'SSH_SIDEBAR_END'
%(bash)sSSH_SIDEBAR_END
      printf '%%s\n' "$c"; } > "$f" && exec "$SHELL" --rcfile "$f" -i
fi
command eval "$c"
if [ "${SHELL##*/}" = zsh ] && d=$(mktemp -d 2>/dev/null); then
    # An empty or cut .zshenv there would hide the files of the user
    if cat > "$d/.zshenv" <<'SSH_SIDEBAR_END'
%(zsh)sSSH_SIDEBAR_END
    then
        [ -n "${ZDOTDIR+x}" ] && export SSH_SIDEBAR_ZDOTDIR="$ZDOTDIR"
        export ZDOTDIR="$d"
    fi
fi
exec "${SHELL:-/bin/sh}" -l
'''


def follow_script(line, token):
    """The sh script of a connection that the files panel can follow."""
    function = CWD_FUNCTION % {'host': token + FOLLOW_HOST}
    return FOLLOW_SCRIPT % {
        'command': shlex.quote(line), 'bash': function + BASH_HOOK,
        'zsh': ZSH_ENV % {'function': function}}


def following(line, token):
    """The remote command of follow_script().

    One line with nothing a csh or fish login shell would change: the script
    goes as octal escapes, which the printf of sh turns back.
    """
    script = ''.join('\\%03o' % byte
                     for byte in follow_script(line, token).encode())
    return WITHOUT_SH + (
        'sh -c \'s=$(printf "%s") && eval "$s"; exec "${SHELL:-/bin/sh}" -l\''
        % script)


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


def mux_args(link, extra_args=''):
    """Lets the files panel open channels in this same connection.

    With a ControlPath of the user's own (mux False) only that same path is
    repeated, so that the panel can tell this ssh: how it is shared is theirs.
    """
    path = ['-o', 'ControlPath=' + link['control'].replace('%', '%%')]
    if not link.get('mux', True):
        return path
    # With -M given too, "ControlMaster=yes" would make ssh ask for each channel
    master = [] if any(flag == 'M' for flag, _v in risk.parse(extra_args)) \
        else ['-o', 'ControlMaster=yes']
    return master + path + ['-o', 'ControlPersist=no']


def can_follow(session):
    return not session['remote_command']


def build_args(session, link=None):
    """link: {'control': socket path, 'token': ...} for the files panel, with
    what link.adapt() found: 'follow' and 'mux'."""
    args = ['ssh']
    if link:  # first: ssh keeps the first value it gets
        args += mux_args(link, session['extra_args'])
    follow = bool(link) and link.get('follow', False) and can_follow(session)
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
    if session['remote_command'] or session['after_command'] or follow:
        args.append('-t')   # commands such as top and tmux need a terminal
    destination = session['host']
    if session['user']:
        destination = session['user'] + '@' + destination
    args += ['--', destination]
    if follow:
        args.append(following(session['after_command'], link['token']))
    elif session['after_command']:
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


def shell_line(session, data_file, link=None, new=False):
    """The line to be typed in the shell. It never contains the password.

    With a saved password, ssh is started through askpass.py, which prepares the
    environment so that ssh asks it for the password.

    new: the line goes to a terminal opened for it. askpass.py then clears the
    screen of the long line and says only where it connects.
    """
    args = build_args(session, link)
    prefix = [ASKPASS] + (['--new'] if new else [])
    if data_file != default_data_file():
        prefix += ['--file', data_file]
    launcher = prefix
    if link:
        launcher = prefix + ['--link', link['control'], link['token']]
    # fish and csh quote these differently: the launcher runs ssh without them
    # With a link too: the launcher recreates the folder of the socket if the
    # line is run again from the shell's history after a reboot
    if session['after_command'] or link or any(
            c in arg for arg in args for c in "'\\!"):
        # (and the scripts of after_command and of following are long)
        args = launcher + ['--run', session['id']]
    elif session['has_password'] or session['has_passphrase']:
        args = prefix + ['--ssh', session['id']] + args
    return ' '.join(shlex.quote(arg) for arg in args)
