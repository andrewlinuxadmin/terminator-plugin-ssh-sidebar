"""An unprivileged sshd on 127.0.0.1 with throwaway keys, for tests.

Nothing of the user is read: no ~/.ssh, agent or keyring, and the commands on
the "server" get a temporary HOME.
"""

import os
import shutil
import socket
import subprocess
import tempfile
import time

SSHD = shutil.which('sshd') or '/usr/sbin/sshd'
SERVERS = ('/usr/libexec/openssh/sftp-server', '/usr/lib/openssh/sftp-server',
           '/usr/lib/ssh/sftp-server')
SFTP_SERVER = next((p for p in SERVERS if os.path.exists(p)), None)
# What a server made with "path=True" has; hide() takes some away
TOOLS = ('sh', 'bash', 'cat', 'stat', 'find', 'mkdir', 'rmdir', 'rm', 'mv',
         'cp', 'chmod', 'chown', 'readlink', 'mktemp', 'head', 'sha256sum',
         'tar', 'gzip', 'base64', 'true',
         # what login scripts of distributions call
         'id', 'env', 'grep', 'sed', 'tr', 'xargs', 'basename', 'dirname',
         'uname', 'hostname', 'tty', 'ls')
AVAILABLE = bool(os.path.exists(SSHD) and SFTP_SERVER
                 and shutil.which('ssh') and shutil.which('ssh-keygen'))


def _free_port():
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        return sock.getsockname()[1]


class Server:
    """mode: 'sftp', 'noftp' (no subsystem) or 'onlysftp'."""

    def __init__(self, mode='sftp', *lines_too, path=False):
        self.temporary = tempfile.TemporaryDirectory(prefix='sshd-')
        self.folder = self.temporary.name
        self.home = os.path.join(self.folder, 'home')
        os.mkdir(self.home, 0o700)
        self.processes = []
        for name in ('host', 'user'):
            subprocess.run(['ssh-keygen', '-q', '-t', 'ed25519', '-N', '', '-f',
                            self._path(name)], check=True)
        shutil.copy(self._path('user.pub'), self._path('authorized'))
        self.port = _free_port()
        lines = [
            'Port %d' % self.port, 'ListenAddress 127.0.0.1',
            'HostKey ' + self._path('host'),
            'AuthorizedKeysFile ' + self._path('authorized'),
            'PidFile ' + self._path('pid'), 'StrictModes no', 'UsePAM no',
            'PasswordAuthentication no', 'KbdInteractiveAuthentication no',
            'PermitUserRC no', 'PrintMotd no',
            'SetEnv HOME=%s BASH_ENV= ENV=' % self.home]
        # -d: SFTP starts there and not in the real home of the user
        server = '%s -d %s' % (
            'internal-sftp' if mode == 'onlysftp' else SFTP_SERVER, self.home)
        if mode != 'noftp':
            lines.append('Subsystem sftp ' + server)
        if mode == 'onlysftp':
            lines.append('ForceCommand ' + server)
        else:  # sshd starts in the real home of the user, whatever HOME says
            limit = ''
            if path:  # commands come from a folder of the test only
                os.mkdir(self._path('bin'))
                self.restore()
                limit = 'PATH=%s; export PATH\nSHELL=%s; export SHELL\n' % (
                    self._path('bin'), self._path('bin/bash'))
            with open(self._path('wrapper'), 'w') as handle:
                handle.write(limit + 'cd "$HOME" || exit 1\n'
                             '[ -n "$SSH_ORIGINAL_COMMAND" ] && exec '
                             '"${SHELL:-/bin/sh}" -c "$SSH_ORIGINAL_COMMAND"\n'
                             'exec "${SHELL:-/bin/sh}" -l\n')
            lines.append('ForceCommand /bin/sh ' + self._path('wrapper'))
        lines += lines_too
        with open(self._path('config'), 'w') as handle:
            handle.write('\n'.join(lines) + '\n')
        with open(self._path('log'), 'wb') as log:
            self.processes.append(subprocess.Popen(
                [SSHD, '-D', '-e', '-f', self._path('config')],
                stdout=log, stderr=log))
        self._wait(self._listening)

    def restore(self):
        for name in TOOLS:
            link = self._path('bin/' + name)
            if not os.path.lexists(link) and shutil.which(name):
                os.symlink(shutil.which(name), link)

    def hide(self, *names):
        for name in names:
            os.remove(self._path('bin/' + name))

    def _path(self, name):
        return os.path.join(self.folder, name)

    def _listening(self):
        with socket.socket() as sock:
            return sock.connect_ex(('127.0.0.1', self.port)) == 0

    def _wait(self, done):
        end = time.monotonic() + 15
        while not done():
            if time.monotonic() > end or self.processes[0].poll() is not None:
                with open(self._path('log'), errors='replace') as handle:
                    raise AssertionError('sshd: ' + handle.read()[-2000:])
            time.sleep(0.02)

    def options(self):
        """ssh options that use only what is in the temporary folder."""
        return ['-F', '/dev/null', '-i', self._path('user'),
                '-o', 'IdentitiesOnly=yes', '-o', 'IdentityAgent=none',
                '-o', 'UserKnownHostsFile=' + self._path('known'),
                '-o', 'GlobalKnownHostsFile=/dev/null',
                '-o', 'StrictHostKeyChecking=accept-new',
                '-o', 'BatchMode=yes', '-p', str(self.port)]

    def master(self, control):
        """What the terminal's ssh is to the panel."""
        process = subprocess.Popen(
            ['ssh', '-o', 'ControlMaster=yes', '-o', 'ControlPath=' + control,
             '-o', 'ControlPersist=no', *self.options(), '-N', '127.0.0.1'],
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL)
        self.processes.append(process)
        self._wait(lambda: os.path.exists(control))
        return process

    def close(self):
        for process in reversed(self.processes):
            process.terminate()
            try:
                process.wait(10)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()
        # The shell of a connection ends after sshd does, and may still be
        # writing its history in the folder
        end = time.monotonic() + 15
        while True:
            try:
                return self.temporary.cleanup()
            except OSError:
                if time.monotonic() > end:
                    raise
            time.sleep(0.02)
