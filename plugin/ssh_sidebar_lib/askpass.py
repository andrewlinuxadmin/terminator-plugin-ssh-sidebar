#!/usr/bin/python3
"""SSH_ASKPASS program: hands ssh the password kept in the keyring.

With SSH_ASKPASS_REQUIRE=force ssh sends ALL its questions here. Only the
password of the session's own destination leaves the keyring; everything else
(a jump host's password, host key confirmation, 2FA code) is asked on the
terminal.
"""

import getpass
import os
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from ssh_sidebar_lib import command, folders, i18n, log, names  # noqa: E402
from ssh_sidebar_lib import private  # noqa: E402
from ssh_sidebar_lib import link as links  # noqa: E402
from ssh_sidebar_lib import store  # noqa: E402
from ssh_sidebar_lib.i18n import tr  # noqa: E402


def targets(session):
    """The "user@host" forms ssh may use when asking for the password.

    With a ~/.ssh/config alias, ssh asks using the real HostName.
    """
    args = command.build_args(session)
    args.insert(1, '-G')
    output = subprocess.run(args, capture_output=True, text=True).stdout
    found = dict(line.split(' ', 1) for line in output.splitlines()
                 if ' ' in line)
    user = session['user'] or found.get('user') or getpass.getuser()
    hosts = {session['host'], found.get('hostname') or session['host']}
    return {('%s@%s' % (user, host)).lower() for host in hosts}


def secret_kind(prompt, session):
    text = prompt.lower()
    if session['has_password']:
        for target in targets(session):
            if text == target + "'s password: ":
                return 'password'
            # keyboard-interactive: "(user@host) Password: "
            prefix = '(%s) ' % target
            if text.startswith(prefix) and text[len(prefix):].strip() in (
                    'password:', 'senha:'):
                return 'password'
    if session['has_passphrase'] and session['identity']:
        path = os.path.expanduser(session['identity'])
        # the whole question, as ssh writes it (it cuts long paths)
        if prompt == "Enter passphrase for key '%.100s': " % path:
            return 'passphrase'
    return None


def first_attempt(kind):
    """False if this same ssh already got the secret (that is, it failed)."""
    parent = os.getppid()
    with open('/proc/%d/stat' % parent) as handle:
        started = handle.read().rsplit(')', 1)[1].split()[19]
    folder = private.runtime()
    marker = os.path.join(folder, '%d-%s-%s' % (parent, started, kind))
    try:
        os.close(os.open(marker, os.O_CREAT | os.O_EXCL, 0o600))
    except FileExistsError:
        return False
    return True


def question(prompt):
    """What is asked, without saying who or what for (for the log)."""
    text = prompt.lower()
    for word in ('passphrase', 'password', 'senha', 'yes/no', 'code'):
        if word in text:
            return word
    return 'other'


def from_vault(prompt):
    # A jump host is another ssh: it inherits the environment, and its question
    # may read the same as that of the destination
    if str(os.getppid()) != os.environ.get('SSH_SIDEBAR_PID'):
        log.write('askpass', result='another_ssh_asks')
        return None
    session = store.find(store.load(os.environ['SSH_SIDEBAR_FILE']),
                         os.environ['SSH_SIDEBAR_SESSION'])
    if folders.unreliable(os.environ['SSH_SIDEBAR_FILE']):
        # What the folders give is unknown: the address may be another one
        sys.stderr.write(tr('askpass_error', error='ssh_folders.json') + '\n')
        log.write('askpass', result='folders_unreadable')
        return None
    if session:
        session = folders.effective(os.environ['SSH_SIDEBAR_FILE'], session)
    kind = session and secret_kind(prompt, session)
    if not kind or not first_attempt(kind):
        log.write('askpass', session=bool(session), question=question(prompt),
                  result='already_tried' if kind else 'not_for_the_keyring')
        return None
    from ssh_sidebar_lib import vault
    value = vault.lookup(session['id'], kind)
    log.write('askpass', question=kind,
              result='not_in_keyring' if value is None else 'answered')
    if value is None:
        sys.stderr.write(tr('askpass_missing') + '\n')
    return value


def ask_on_terminal(prompt):
    mode = os.environ.get('SSH_ASKPASS_PROMPT', '')
    with open('/dev/tty', 'r+b', buffering=0) as tty:
        if mode == 'none':  # notice, e.g. "touch your security key"
            tty.write((prompt + '\n').encode())
            return ''
        # A server's own questions come as "(user@host) ...": never echoed
        host_key = not prompt.startswith('(') and (
            '(yes/no' in prompt or "type 'yes'" in prompt)
        if mode == 'confirm' or host_key:
            tty.write(prompt.encode())
            answer = tty.readline().decode().strip()
            if mode == 'confirm' and answer.lower() not in ('y', 'yes', 's'):
                raise SystemExit(1)
            return 'yes' if mode == 'confirm' else answer
    return getpass.getpass(prompt)


def _safe_link(link, session, config_dir):
    """The link, adapted to the configuration, if the folder of its socket can be used, else None: ssh would
    not connect at all with a ControlPath in a folder that is gone."""
    control = link['control']
    if links.adapt(link, session, config_dir) is None:
        return None
    if link['mux']:
        try:
            private.folder(os.path.dirname(control))
        except OSError as ex:
            sys.stderr.write(tr('askpass_error', error=ex) + '\n')
            return None
    return link


def launch(argv):
    """askpass.py [--new] [--file FILE] [--link SOCKET TOKEN] --ssh ID ssh ...|--run ID

    Starts ssh. With --run its arguments come from the saved session, and --link
    says where the files panel finds this connection.
    """
    data_file = command.default_data_file()
    new = argv[0] == '--new'
    if new:
        argv = argv[1:]
    if argv[0] == '--file':
        data_file, argv = argv[1], argv[2:]
    link = None
    if argv[0] == '--link':
        link = {'control': argv[1], 'token': argv[2]}
        argv = argv[3:]
    action, session_id, args = argv[0], argv[1], argv[2:]
    use_askpass = True
    if action == '--run':
        session = store.find(store.load(data_file), session_id)
        if not session:
            sys.exit(tr('askpass_error', error=tr('session_gone')))
        found = folders.effective(data_file, session)
        args = command.build_args(found, link and _safe_link(
            link, found, os.path.dirname(data_file)))
        use_askpass = session['has_password'] or session['has_passphrase']
    if use_askpass:
        os.environ.update(SSH_ASKPASS=command.ASKPASS,
                          SSH_ASKPASS_REQUIRE='force',
                          SSH_SIDEBAR_FILE=data_file,
                          SSH_SIDEBAR_SESSION=session_id,
                          SSH_SIDEBAR_PID=str(os.getpid()))  # ssh keeps it
    log.setup(os.path.dirname(data_file))
    log.write('ssh_start', mode=action.lstrip('-'), askpass=use_askpass)
    if new:
        announce(args)
    os.execvp(args[0], args)


def announce(args):
    """In a terminal just opened: the typed line gives way to where it goes."""
    if not sys.stdout.isatty() or '--' not in args:
        return
    end = args.index('--')
    words = ['ssh']
    if '-p' in args[:end]:
        words += ['-p', args[args.index('-p') + 1]]
    words.append(args[end + 1])
    sys.stdout.write('\033[H\033[2J%s\r\n' % names.shown(' '.join(words)))
    sys.stdout.flush()


def main():
    if sys.argv[1:2] in (['--new'], ['--file'], ['--link'],
                          ['--ssh'], ['--run']):
        launch(sys.argv[1:])
    prompt = sys.argv[1] if len(sys.argv) > 1 else ''
    value = None
    if not os.environ.get('SSH_ASKPASS_PROMPT'):
        try:
            log.setup(os.path.dirname(os.environ['SSH_SIDEBAR_FILE']))
            i18n.load(os.path.dirname(os.environ['SSH_SIDEBAR_FILE']))
            value = from_vault(prompt)
        except Exception as ex:  # locked keyring etc.: ask on the terminal
            log.error('askpass_failed', ex)
            sys.stderr.write(tr('askpass_error', error=ex) + '\n')
    if value is None:
        try:
            value = ask_on_terminal(prompt)
        except (KeyboardInterrupt, EOFError, OSError):
            return 1
    print(value)
    return 0


if __name__ == '__main__':
    sys.exit(main())
