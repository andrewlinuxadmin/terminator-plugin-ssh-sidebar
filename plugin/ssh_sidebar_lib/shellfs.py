"""The same operations with commands, for servers without SFTP (no Gtk here).

The command line of ssh is always the same, and holds nothing of the user: the
script, with every path quoted, is the first line of the input. This way no
login shell (csh, fish) can read it differently, and the server's process list
shows no names.
"""

import base64
import math
import shlex

from ssh_sidebar_lib import link, names, pipes
from ssh_sidebar_lib.i18n import tr

# "read" takes one line and leaves the rest of the input to the script
BOOT = ("exec sh -c 'IFS= read -r x; x=$(printf %s \"$x\" | base64 -d) "
        "&& [ -n \"$x\" ] || exit 97; eval \"$x\"'")
# What login scripts print before it is not part of the answer
MARK = b'\x01ssh-sidebar\x01'
MAX_NOISE = 64 * 1024
MAX_LISTING = 16 * 1024 * 1024
EXISTS = 17  # exit status of the scripts: the target is there

# mode (hexadecimal), size and time; GNU and BusyBox first, then BSD
STAT = ('s() { stat $f -c "%f %s %Y" "$1" 2>/dev/null '
        '|| stat $f -f "%Xp %z %m" "$1"; }; ')

# One process for the whole folder where find can print (GNU): mode in octal,
# size, time, type and what a link leads to, then the name
LIST = STAT.replace('%', '%%') + '''cd %s || exit 2
if find . -maxdepth 0 -printf '' 2>/dev/null; then
    exec find . -mindepth 1 -maxdepth 1 -printf '@%%m %%s %%T@ %%y %%Y\\000%%f\\000'
fi
f=
for n in * .[!.]* ..?*; do
    [ -e "$n" ] || [ -L "$n" ] || continue
    d=0; [ -d "$n" ] && d=1
    m=$(s "./$n") || continue
    printf '%%s %%s\\000%%s\\000' "$m" "$d" "$n"
done
'''


class Error(OSError):
    def __init__(self, message, status=None):
        super().__init__(message)
        self.status = status


class Missing(Error):
    pass


class NoShell(Error):
    """The account cannot run commands."""


class Exists(Error):
    pass


class Incomplete(Error):
    """A write in place that failed: the file may be cut short."""

    def __init__(self, backup=''):
        super().__init__(tr('files_incomplete_backup', path=backup) if backup
                         else tr('files_incomplete'))
        self.backup = backup


class NoBackup(Error):
    """No copy of the file can be kept, so it was not written into. With
    "ask", writing without one is a choice of the user."""

    def __init__(self, ask=False):
        super().__init__(tr('files_no_copy'))
        self.ask = ask


class Refused(Error):
    """The connection takes no more channels (MaxSessions)."""


def refused(stderr):
    """Does ssh say the server would not open one more channel?"""
    return 'session request failed' in stderr or 'open failed' in stderr


def start(connection, script, cancel=None):
    """The script running on the server, its output past the mark."""
    child = pipes.Pipes(link.exec_command(connection, BOOT), cancel)
    try:
        full = "printf '\\001ssh-sidebar\\001'\n" + script
        child.send(base64.b64encode(
            full.encode('utf-8', 'surrogateescape')) + b'\n')
        while MARK not in child.received:
            if len(child.received) > MAX_NOISE:
                raise NoShell('the account cannot run commands')
            child.fill()
        del child.received[:child.received.index(MARK) + len(MARK)]
    except (EOFError, BrokenPipeError):
        try:
            child.finish()
        except OSError:
            pass
        child.close()
        if refused(bytes(child.errors).decode('utf-8', 'replace')):
            raise Refused('the connection takes no more channels') from None
        raise NoShell('the account cannot run commands') from None
    except BaseException:
        child.close()
        raise
    return child


def _check(child, status):
    if status:
        text = bytes(child.errors).decode('utf-8', 'replace').strip()
        message = text.splitlines()[-1][:200] if text else 'error %d' % status
        raise (Exists if status == EXISTS else Error)(message, status)


def run(connection, script, cancel=None, write=None, read=None, limit=None):
    """Run the script. read(count) feeds it; write(data) gets its output.

    Without write, the output is returned (at most "limit" bytes).
    """
    child = start(connection, script, cancel)
    output = bytearray()

    def drain():
        if not child.received:
            return
        if write:
            write(bytes(child.received))
        else:
            output.extend(child.received)
            if len(output) > (limit or MAX_NOISE):
                raise Error('the answer of the server is too large')
        child.received.clear()

    try:
        if read:
            while True:
                data = read(65536)
                if not data:
                    break
                try:
                    child.send(data)
                except BrokenPipeError:
                    break  # the command failed: its status says why
                drain()
        child.close_input()
        while not child.eof:
            drain()
            try:
                child.fill()
            except EOFError:
                break
        drain()
        _check(child, child.finish())
    finally:
        child.close()
    return bytes(output)


def q(path):
    return shlex.quote(path)


def _checked(mode, size, mtime):
    """(mode, size, time) the server said, or ValueError if it cannot be."""
    if not (0 <= mode <= 0o177777 and 0 <= size < 2 ** 63
            and -2 ** 63 <= mtime < 2 ** 63):
        raise ValueError('impossible attributes')
    return mode, size, mtime


def _entry(fields):
    return _checked(int(fields[0], 16), int(fields[1]), int(fields[2]))


# The types of "find -printf %y"
TYPES = {b'd': 0o040000, b'f': 0o100000, b'l': 0o120000, b'p': 0o010000,
         b's': 0o140000, b'b': 0o060000, b'c': 0o020000}


def _found(fields):
    """(mode, size, time), is or leads to a folder: of a line of find."""
    permissions = int(fields[0][1:], 8)
    mtime = float(fields[2])
    if not (0 <= permissions <= 0o7777 and math.isfinite(mtime)):
        raise ValueError('impossible attributes')
    mode = TYPES.get(fields[3], 0) | permissions
    return _checked(mode, int(fields[1]), int(mtime)), fields[4] == b'd'


class Client:
    """The methods of sftp.Client, with commands."""

    def __init__(self, connection, cancel=None):
        self.link, self.cancel = connection, cancel

    def close(self):
        pass

    def _run(self, script, **values):
        return run(self.link, script, self.cancel, **values)

    def realpath(self, path):
        out = self._run('cd %s && printf "%%s\\000" "$(pwd)"\n' % q(path))
        return out.split(b'\0')[0].decode('utf-8', 'surrogateescape')

    def stat(self, path, follow=True):
        script = STAT + 'f=%s\n[ -e %s ] || [ -L %s ] || exit 2\ns %s\n' % (
            '-L' if follow else '', q(path), q(path), q(path))
        try:
            return _entry(self._run(script).split())
        except Error as ex:
            if ex.status == 2:
                raise Missing(str(ex), 2) from None
            raise
        except (ValueError, IndexError):
            raise Error('invalid answer of the server') from None

    def listdir(self, path):
        """As sftp.Client, plus whether each one is or leads to a folder."""
        parts = self._run(LIST % q(path), limit=MAX_LISTING).split(b'\0')
        found = []
        try:
            for index in range(0, len(parts) - 1, 2):
                fields = parts[index].split()
                name = parts[index + 1].decode('utf-8', 'surrogateescape')
                if fields[0].startswith(b'@'):
                    found.append((name, *_found(fields)))
                else:
                    found.append((name, _entry(fields), fields[3] == b'1'))
        except (ValueError, IndexError):
            raise Error('invalid answer of the server') from None
        return found

    def mkdir(self, path):
        self._run('mkdir %s\n' % q(path))

    def rmdir(self, path):
        self._run('rmdir %s\n' % q(path))

    def remove(self, path):
        self._run('rm -f %s\n' % q(path))

    def remove_tree(self, path):
        """rm does not follow links."""
        self._run('rm -rf %s\n' % q(path))

    def rename(self, old, new):
        self._run('if [ -e %(new)s ] || [ -L %(new)s ]; then echo exists >&2; '
                  'exit %(code)d; fi\nmv %(old)s %(new)s\n'
                  % {'old': q(old), 'new': q(new), 'code': EXISTS})

    def chmod(self, path, mode):
        self._run('chmod %o %s\n' % (mode, q(path)))

    def chmod_tree(self, path, added, files, folders):
        """Symbolic modes, never through a link: "chmod -R" and "find" pass
        over those they meet.

        What is added goes first, from the top down. What is taken from folders
        goes last, from the bottom up: a folder that can no longer be read or
        entered has nothing left to be done inside.
        """
        if added:
            self._run('chmod -R %s -- %s\n' % (q(added), q(path)))
        if files:
            self._run('find %s -type f -exec chmod %s {} +\n'
                      % (q(path), q(files)))
        if folders:
            self._run('find %s -depth -type d -exec chmod %s {} +\n'
                      % (q(path), q(folders)))

    def ownership(self, path):
        """(user, group), by name where there is one; None if "stat" cannot
        say. A link tells its own."""
        out = self._run('stat -c "%%u %%g %%U %%G" -- %s 2>/dev/null '
                        '|| true\n' % q(path))
        words = out.decode('utf-8', 'replace').split()
        if len(words) != 4:
            return None
        return tuple(number if name == 'UNKNOWN' else name
                     for number, name in zip(words, words[2:]))

    def chown(self, path, spec, recursive=False):
        """Never through a link: -h, and -P on the way down."""
        self._run('chown -h %s-- %s %s\n' % (
            '-R -P ' if recursive else '', q(spec), q(path)))

    def resolve(self, path):
        """The file a link leads to, through every link."""
        out = self._run('readlink -f %s\n' % q(path))
        return out.decode('utf-8', 'surrogateescape').rstrip('\n')

    def readlink(self, path):
        out = self._run('readlink %s\n' % q(path))
        return out.decode('utf-8', 'surrogateescape').rstrip('\n')

    def scratch(self, folder):
        """Where new contents can wait: "folder" if it takes files, else a
        private temporary one, to be removed; None if there is neither."""
        out = self._run('if [ -w %s ]; then echo here; else mktemp -d '
                        '2>/dev/null || true; fi\n' % q(folder))
        out = out.decode('utf-8', 'surrogateescape').rstrip('\n')
        if out == 'here':
            return folder
        return out if out.startswith('/') else None

    def install(self, temporary, target, mode):
        """Write the contents of "temporary" into "target", which stays the
        same file. A copy is kept while it is written, and put back if that
        fails."""
        backup = temporary + '~'
        script = (
            't=%s n=%s b=%s\n'
            'fail() { echo "$1" >&2; exit 4; }\n'
            '[ -f "$t" ] && [ ! -L "$t" ] && [ -w "$t" ] '
            '|| fail "the file cannot be written"\n'
            '(umask 077; cp -p "$t" "$b" 2>/dev/null || cp "$t" "$b") '
            '|| { rm -f "$b"; fail "no copy could be kept: nothing changed"; }\n'
            'if ! cat "$n" > "$t"; then\n'
            '  cat "$b" > "$t" && rm -f "$b" && fail "not written: the file is '
            'as it was"\n'
            '  exit 6\n'
            'fi\n'
            'rm -f "$b" "$n"\n') % (q(target), q(temporary), q(backup))
        if mode & 0o7000:  # writing clears set-id bits
            script += 'chmod %o "$t" 2>/dev/null || true\n' % mode
        try:
            self._run(script)
        except Error as ex:
            if ex.status == 4:
                raise
            raise Incomplete(names.shown(backup)) from ex
        except OSError as ex:  # no answer
            raise Incomplete(names.shown(backup)) from ex

    def digest(self, path, length):
        """The SHA-256 of the first bytes of the file, or None if the server
        cannot say."""
        out = self._run('command -v sha256sum >/dev/null || exit 0\n'
                        '[ -f %s ] || exit 2\nhead -c %d %s | sha256sum\n'
                        % (q(path), length, q(path)))
        words = out.split()
        return words[0].decode('ascii', 'replace') if words else None

    def read(self, path, write):
        self._run('[ -f %s ] || exit 2\nexec cat %s\n' % (q(path), q(path)),
                  write=write)

    def write(self, path, read, mode, new, offset=0):
        """As sftp.Client.write. The size is checked: a lost connection looks
        like the end of the file to the server."""
        sent = [offset]

        def counted(count):
            data = read(count)
            sent[0] += len(data)
            return data

        quoted = q(path)
        if new:  # "set -C" does not replace what appeared meanwhile
            script = ('umask 077\n(set -C; : > %s) || exit %d\n'
                      'cat > %s && chmod %o %s\n'
                      % (quoted, EXISTS, quoted, mode, quoted))
        else:
            script = 'cat %s %s\n' % ('>>' if offset else '>', quoted)
        self._run(script, read=counted)
        if self.stat(path)[1] != sent[0]:
            raise Error('the file is incomplete on the server')
