"""The files of the server of a terminal (no Gtk here).

One interface, over SFTP or, if the server refuses that, over commands. Each
channel is short lived, so that logging out in the terminal is not held.
"""

import collections
import contextlib
import hashlib
import io
import posixpath
import secrets
import stat

from ssh_sidebar_lib import log, names, pipes, sftp, shellfs

# mode: as of lstat; is_dir: also for a link to a folder
Entry = collections.namedtuple('Entry', 'name mode size mtime is_dir is_link')

MAX_DEPTH = 100
# The copy of a file being written into over SFTP is held in memory
MAX_COPY = 64 * 1024 * 1024
GROWTH = 1024 * 1024  # what it may have grown since it was asked for its size


class Gone(OSError):
    """The connection of the terminal ended."""


# The server would not open one more channel (MaxSessions)
Refused = shellfs.Refused


def _refused_or_gone(link, connection, ex):
    """Why SFTP could not start: raised here, unless commands may work."""
    if not link.alive(connection):
        raise Gone('the connection of the terminal ended') from None
    if shellfs.refused(ex.stderr):
        raise Refused('the connection takes no more channels') from None
    # Only "there is no SFTP here" is remembered: anything else may pass. Through
    # a shared connection ssh refuses a subsystem without saying a word
    if not ('subsystem request failed' in ex.stderr or ex.status in (126, 127)
            or ex.status == 255 and not ex.stderr.strip()):
        raise ex


def _entry(name, attributes, is_dir=None):
    mode, size, mtime = attributes
    mode = mode or 0
    link = stat.S_ISLNK(mode)
    return Entry(name, mode, size or 0, mtime or 0,
                 stat.S_ISDIR(mode) if is_dir is None else is_dir, link)


class NoTree(OSError):
    """The account has no shell to change a whole folder with."""


def symbolic(value, mask, exact=False):
    """What "chmod" does to a tree, as three symbolic modes: what is added to
    files and folders, what is taken from files, and what from folders.

    Execute is added as "X": to folders, and to files that someone can run
    already. It is taken from folders only with "exact", so that they stay open
    otherwise. Special bits are never spread over a tree.
    """
    added, files, folders = [], [], []
    for who, shift in (('u', 6), ('g', 3), ('o', 0)):
        add = remove = no_run = ''
        for letter, bit in (('r', 4), ('w', 2), ('x', 1)):
            if not mask & bit << shift:
                continue
            if value & bit << shift:
                add += 'X' if letter == 'x' else letter
            elif letter == 'x':
                no_run = 'x'
            else:
                remove += letter
        if add:
            added.append(who + '+' + add)
        if remove or no_run:
            files.append(who + '-' + remove + no_run)
        closed = remove + (no_run if exact else '')
        if closed:
            folders.append(who + '-' + closed)
    return ','.join(added), ','.join(files), ','.join(folders)


class _Enough(Exception):
    pass


class Remote:
    """A channel to the server: "with Remote(link) as remote:"."""

    writing = False  # into a file itself: progress() does not cancel then

    def __init__(self, connection, cancel=None):
        from ssh_sidebar_lib import link
        if not link.alive(connection):
            raise Gone('the connection of the terminal ended')
        self.link, self.cancel = connection, cancel
        self.method = 'shell' if connection.get('method') == 'shell' else 'sftp'
        if self.method == 'sftp':
            try:
                self.client = sftp.Client(link.sftp_command(connection), cancel)
                return
            except sftp.Unavailable as ex:
                _refused_or_gone(link, connection, ex)
                connection['method'] = self.method = 'shell'
                log.write('files_fallback')
        self.client = shellfs.Client(connection, cancel)

    def __enter__(self):
        return self

    def __exit__(self, *_error):
        self.client.close()

    def home(self):
        return self.client.realpath('.')

    def list(self, path):
        """The entries of a folder, folders first. Names that a folder cannot
        hold are left out, and so are repeated ones."""
        found = {}
        for item in self.client.listdir(path):
            name, attributes = item[:2]
            if not names.listable(name) or name in found:
                continue
            entry = _entry(name, attributes)
            if self.method == 'sftp' and entry.is_link:
                try:  # does it lead to a folder?
                    target = self.client.stat(names.join(path, name))
                    entry = entry._replace(is_dir=sftp.is_dir(target[0]))
                except sftp.Error as ex:
                    if ex.code not in (sftp.NO_SUCH_FILE, sftp.DENIED,
                                       sftp.FAILURE):
                        raise
            elif self.method == 'shell':
                entry = entry._replace(is_dir=item[2])
            found[name] = entry
        return sorted(found.values(),
                      key=lambda e: (not e.is_dir, e.name.casefold(), e.name))

    def stat(self, path, follow=True):
        """The Entry of the path, or None if there is nothing there."""
        try:
            attributes = self.client.stat(path, follow)
        except sftp.Error as ex:
            if ex.code == sftp.NO_SUCH_FILE:
                return None
            raise
        except shellfs.Missing:
            return None
        return _entry(posixpath.basename(path), attributes)

    def mkdir(self, path):
        self.client.mkdir(names.check_path(path))

    def rename(self, old, new):
        """Never replaces what exists."""
        names.check_path(old)
        names.check_path(new)
        if self.stat(new, follow=False) is not None:
            raise FileExistsError(names.shown(new))
        self.client.rename(old, new)

    def chmod(self, path, mode):
        found = self.stat(names.check_path(path), follow=False)
        if found is not None and found.is_link:  # it would change the target
            raise OSError('a link has no permissions of its own')
        self.client.chmod(path, mode & 0o7777)

    def chmod_tree(self, path, value, mask, exact=False):
        """The bits of "mask", as in "value", to a folder and all inside."""
        found = self.stat(names.check_path(path), follow=False)
        if found is None or found.is_link or not found.is_dir:
            raise OSError('not a folder')
        commands = self._trusted(path, True)
        if not commands:
            raise NoTree('no shell for a whole folder')
        commands.chmod_tree(path, *symbolic(value, mask, exact))

    def ownership(self, path):
        """(user, group, can names be used) of the path."""
        entry = self.stat(path, follow=False)
        commands = self._trusted(path, bool(
            entry and entry.is_dir and not entry.is_link))
        found = commands and commands.ownership(path)
        if found:
            return (*found, True)
        ids = [] if self.method == 'shell' \
            else self.client.owner(path, follow=False)
        user, group = map(str, ids) if ids else ('', '')
        return user, group, bool(commands)

    def chown(self, path, user, group, recursive=False, check=None):
        """Change owner and group ('' keeps it), never through a link.

        Returns the links that could not be changed themselves.
        """
        names.check_path(path)
        if not all(names.account(n) for n in (user, group) if n) \
                or not (user or group):
            raise ValueError('unsafe name')
        found = self.stat(path, follow=False)
        commands = self._trusted(path, bool(
            found and found.is_dir and not found.is_link))
        lacking = None
        if commands:
            try:
                commands.chown(path, user + (':' + group if group else ''),
                               recursive)
                return []
            except shellfs.Lacking as ex:
                if self.method == 'shell':
                    raise
                lacking = ex
        if not all(names.number(n) for n in (user, group) if n):
            raise lacking or ValueError('only numbers without a shell')
        skipped = []
        self._chown_sftp(path, (user, group), recursive, check, skipped, 0)
        return skipped

    def _chown_sftp(self, path, wanted, recursive, check, skipped, depth):
        if check:
            check()
        found = self.stat(path, follow=False)
        if found is None:
            raise OSError('no such file')
        # SETSTAT follows links; only the extension of OpenSSH does not
        if found.is_link and sftp.LSETSTAT not in self.client.extensions:
            skipped.append(posixpath.basename(path))
            return
        if recursive and found.is_dir and not found.is_link:
            if depth > MAX_DEPTH:
                raise OSError('folders are too deep')
            inside = self.client.listdir(path)
            again = self.stat(path, follow=False)
            if again is None or again.is_link or not again.is_dir:
                raise OSError('the folder was replaced while it was changed')
            for name, _attributes in inside:
                if names.listable(name):  # never "..", whatever it says
                    self._chown_sftp(names.join(path, name), wanted,
                                     recursive, check, skipped, depth + 1)
        ids = self.client.owner(path, follow=False)
        if len(ids) != 2 and not all(wanted):
            raise OSError('the server does not say who owns the file')
        self.client.chown(path, tuple(
            int(new or ids[index]) for index, new in enumerate(wanted)),
            follow=False)

    def readlink(self, path):
        return self.client.readlink(path)

    def _commands(self):
        """A shellfs.Client, or None if the account runs no commands."""
        if self.method == 'shell':
            return self.client
        if self.link.get('noshell'):
            return None
        client = shellfs.Client(self.link, self.cancel)
        try:
            client._run('true\n')
        except shellfs.NoShell:
            self.link['noshell'] = True
            return None
        return client

    def _trusted(self, path, is_dir):
        """A shellfs.Client if its commands act on the very "path" SFTP shows.

        A server may give SFTP a root of its own: there "rm -r" or "chown -R"
        would reach another folder. A marker made over SFTP tells.
        """
        commands = self._commands()
        if not commands or self.method == 'shell':
            return commands
        parent = posixpath.dirname(path)
        for folder in (path, parent) if is_dir else (parent,):
            seen = self._marked(commands, folder)
            if seen is not None:
                return commands if seen else None
        return None

    def _marked(self, commands, folder, tools=()):
        """Does the shell see what is made in "folder" over SFTP? None if the
        folder takes no new file."""
        marker = names.join(folder, '.ssh-sidebar-' + secrets.token_hex(12))
        try:
            self.client.write(marker, lambda count: b'', 0o600, True)
        except sftp.Error:
            return None
        try:
            commands._run((shellfs.need(*tools) if tools else '')
                          + '[ -f %s ] || exit 2\n' % shellfs.q(marker))
            return True
        except shellfs.Error:
            return False
        finally:
            self._clean(lambda client: client.remove(marker))

    def _writer(self, path):
        """commands to save "path" with, if they reach that very file.

        Where no marker can be made beside it, its size, time, permissions and
        contents have to be the same on both sides.
        """
        commands = self._commands()
        if not commands or self.method == 'shell':
            return commands
        # Else the file is written over SFTP
        tools = ('cat', 'rm')
        seen = self._marked(commands, posixpath.dirname(path), tools)
        if seen is None:
            try:
                commands._run(shellfs.need(*tools))
                there = commands.stat(path)
                seen = there == self.client.stat(path) \
                    and commands.digest(path, there[1]) \
                    == self._read_digest(path, there[1])
            except (sftp.Error, shellfs.Error):
                seen = False
        return commands if seen else None

    def remove(self, path, depth=0):
        """A file, link or folder with what it holds. Links are not followed."""
        names.check_path(path)
        found = self.stat(path, follow=False)
        if found is None:
            return
        if found.is_link or not found.is_dir:
            self.client.remove(path)
            return
        # rm does not follow a link put in place of a folder meanwhile
        commands = None if depth else self._trusted(path, True)
        if commands:
            try:
                commands.remove_tree(path)
                return
            except shellfs.Lacking:
                if self.method == 'shell':
                    raise
        if depth > MAX_DEPTH:
            raise OSError('folders are too deep')
        inside = self.client.listdir(path)
        again = self.stat(path, follow=False)
        if again is None or again.is_link or not again.is_dir:
            raise OSError('the folder was replaced while it was deleted')
        for name, _attributes in inside:
            if names.listable(name):  # never "..", whatever it says
                self.remove(names.join(path, name), depth + 1)
        self.client.rmdir(path)

    def digest(self, path, length):
        """SHA-256 of the first "length" bytes of the file, in hexadecimal."""
        commands = self._trusted(path, False)
        found = commands and commands.digest(path, length)
        return found or self._read_digest(path, length)

    def _read_digest(self, path, length):
        total, left = hashlib.sha256(), [length]

        def write(data):
            part = data[:left[0]]
            total.update(part)
            left[0] -= len(part)
            if not left[0]:
                raise _Enough()

        # Stopping in the middle leaves answers on the way: a channel of its own
        with Remote(self.link, self.cancel) as reader:
            try:
                reader.read(path, write)
            except _Enough:
                pass
        return total.hexdigest()

    def target(self, path):
        """The file a save to "path" writes: where it leads, if a link."""
        found = self.stat(path, follow=False)
        if found is None or not found.is_link:
            return path
        return (self.client.resolve(path) if self.method == 'shell'
                else self.client.realpath(path))

    def replace(self, path, read, progress=None, mode=None, uncopied=False):
        """New contents for the file a path leads to, keeping its permissions
        and owner; "mode" is for one that is not there any more.

        A file is only written into with a copy of it kept; where none can be,
        shellfs.NoBackup is raised, unless "uncopied" allows it.
        """
        names.check_path(path)

        def advance(count):
            try:
                progress(count)
            except pipes.Cancelled:
                if not self.writing:
                    raise

        def counted(count):
            part = read(count)
            if progress and part:
                advance(len(part))
            return part

        found = self.stat(path, follow=False)
        if found is None:
            self.write(path, counted, mode or 0o600, new=True)
            if mode and self.method == 'sftp':  # the umask took its part
                self.client.chmod(path, mode & 0o777)
            return
        if found.is_link:
            path = (self.client.resolve(path) if self.method == 'shell'
                    else self.client.realpath(path))
            found = self.stat(path)
        folder = posixpath.dirname(path)
        name = '.ssh-sidebar-' + secrets.token_hex(6)
        temporary = names.join(folder, name)
        commands = self._writer(path)
        if commands:
            # The file is written into, not replaced: ACLs, attributes,
            # security context, hard links and owner stay as they are
            self._install(commands, path, folder, name, counted, found,
                          uncopied)
            return
        data = bytearray()
        while True:  # it may be needed twice
            part = read(sftp.CHUNK)
            if not part:
                break
            data += part

        def reader():
            position = [0]

            def again(count):
                part = bytes(data[position[0]:position[0] + count])
                position[0] += len(part)
                if progress and part:
                    advance(len(part))
                return part

            return again

        # Renaming would part a hard link from its other names
        if self.client.links(path) > 1 \
                or not self._replace_by_rename(temporary, path, found,
                                               reader()):
            self._in_place(temporary + '~', path, reader(), uncopied,
                           found.size)

    @contextlib.contextmanager
    def _steady(self):
        """Cancelling has no effect inside: a file being written into would
        stay cut short. Before it starts, it still does."""
        if self.cancel is not None and self.cancel.is_set():
            raise pipes.Cancelled()
        channel = getattr(self.client, 'pipes', self.client)
        cancel, channel.cancel, self.writing = channel.cancel, None, True
        try:
            yield
        finally:
            channel.cancel, self.writing = cancel, False

    def _clean(self, step):
        """step(client) removes a leftover, over another channel if this one
        was cancelled or broke."""
        if self.cancel is None or not self.cancel.is_set():
            try:
                step(self.client)
                return
            except (sftp.Error, shellfs.Error):
                return  # the server answered: there is nothing to do
            except OSError:
                pass
        try:
            with Remote(self.link) as other:
                step(other.client)
        except OSError:
            pass

    def _install(self, commands, path, folder, name, read, found, uncopied):
        scratch = commands.scratch(folder)
        if scratch is None:  # nowhere to keep a copy
            if not uncopied:
                raise shellfs.NoBackup(True)
            try:
                with self._steady():
                    self.client.write(path, read, 0o600, False)
            except OSError as ex:
                raise shellfs.Incomplete() from ex
            return
        temporary = names.join(scratch, name)
        steady = shellfs.Client(self.link)  # cancelling does not reach it
        try:
            self.client.write(temporary, read, 0o600, True)
            if self.cancel is not None and self.cancel.is_set():
                raise pipes.Cancelled()
            steady.install(temporary, path, stat.S_IMODE(found.mode))
        finally:
            for clean, what in ((steady.remove, temporary),
                                (steady.rmdir, scratch)):
                if what == folder:
                    continue
                try:  # a folder that holds a copy stays
                    clean(what)
                except OSError:
                    pass

    def _in_place(self, backup, path, read, uncopied, size):
        """Write into the file over SFTP, with a copy beside it."""
        if size > MAX_COPY:
            raise shellfs.NoBackup()
        old = io.BytesIO()

        def keep(data):
            old.write(data)
            if old.tell() > min(size + GROWTH, MAX_COPY):  # or never ends
                raise shellfs.NoBackup()

        try:
            self.client.read(path, keep)
            old.seek(0)
            self.client.write(backup, old.read, 0o600, True)
        except BaseException as ex:  # the file itself was not touched
            self._discard(backup)
            if not isinstance(ex, sftp.Error):  # also the NoBackup of keep()
                raise
            denied = ex.code == sftp.DENIED
            if not (denied and uncopied):
                raise shellfs.NoBackup(denied) from ex
            backup = ''
        try:
            with self._steady():
                self.client.write(path, read, 0o600, False)
        except pipes.Cancelled:  # before anything was written
            self._discard(backup)
            raise
        except sftp.Error as ex:
            if ex.code != sftp.DENIED:  # else it could not even be opened
                raise shellfs.Incomplete(names.shown(backup)) from ex
            self._discard(backup)
            raise
        except OSError as ex:
            raise shellfs.Incomplete(names.shown(backup)) from ex
        self._discard(backup)

    def _discard(self, path):
        if path:
            self._clean(lambda client: client.remove(path))

    def _replace_by_rename(self, temporary, path, found, read):
        done = False
        try:
            try:
                self.client.write(temporary, read, 0o600, True)
            except sftp.Error as ex:
                if ex.code == sftp.DENIED:  # a folder that takes no new file
                    return False
                raise
            owner = self.client.owner(path)
            if owner and self.client.owner(temporary) != owner:
                try:
                    self.client.chown(temporary, owner)
                except sftp.Error:
                    return False
            self.client.chmod(temporary, stat.S_IMODE(found.mode))
            done = self.client.replace(temporary, path)
            return done
        finally:
            if not done:
                self._discard(temporary)

    def read(self, path, write):
        self.client.read(path, write)

    def write(self, path, read, mode=0o644, new=True, offset=0):
        self.client.write(names.check_path(path), read, mode & 0o777, new,
                          offset)
