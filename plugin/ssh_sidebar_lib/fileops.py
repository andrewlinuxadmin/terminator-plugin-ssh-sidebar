"""Downloads, uploads and changes of many files (no Gtk here).

Downloads are written through folder descriptors, never following a link on this
computer, under a temporary name that replaces the target only when complete:
whatever names the server sends, nothing lands outside the chosen folder.
Inside a tree, links and special files are left out, in both directions, and an
upload never writes through a link on the server.
"""

import errno
import gzip
import hashlib
import os
import posixpath
import secrets
import shutil
import stat
import tarfile
import tempfile

from ssh_sidebar_lib import names, pipes, sftp, shellfs
from ssh_sidebar_lib.i18n import tr

MAX_DEPTH = 64
MAX_FILES = 200000
# How much a file may grow while it is copied before the server is not believed
GROWTH = 64 * 1024 * 1024
MAX_ARCHIVE = 32 * 1024 ** 3  # of a tar.gz the server makes


SMALL = 10 * 1024 * 1024  # uploads up to this replace a file as a save does


class NoSpace(OSError):
    def __init__(self, needed, free):
        super().__init__('no space left for the download')
        self.needed, self.free = needed, free


class Job:
    started = True  # False for one cancelled before its turn
    """The progress of one operation, shared with who watches it."""

    def __init__(self, cancel=None, progress=None):
        self.cancel, self.progress = cancel, progress
        self.bytes = self.files = 0  # moved now
        self.had = 0  # bytes that were already there
        self.total_bytes = self.total_files = None  # None: not known
        self.folders = 0  # also bounded by MAX_FILES, with the files
        self.skipped = []  # (reason, shown name)
        self.differs = []  # (local, remote): not resumed, ask to replace
        self.server_made = False  # a tar.gz the server made

    def check(self):
        if self.cancel is not None and self.cancel.is_set():
            raise pipes.Cancelled()

    def add(self, count):
        self.check()
        self.bytes += count
        if self.progress:
            self.progress(self)

    def file(self, name):
        self.check()
        self.files += 1
        self.name = name
        if self.files + self.folders > MAX_FILES:
            raise OSError('too many files')
        if self.progress:
            self.progress(self)

    def folder(self):
        """A server can make up folders without end, and no file."""
        self.check()
        self.folders += 1
        if self.files + self.folders > MAX_FILES:
            raise OSError('too many files')

    def skip(self, reason, name):
        self.skipped.append((reason, names.shown(name)))


def _unreadable(ex):
    """Is it about this one file only, so that the others may go on?"""
    if isinstance(ex, sftp.Error):
        return ex.code in (sftp.DENIED, sftp.NO_SUCH_FILE)
    if isinstance(ex, shellfs.Error) and not isinstance(ex, shellfs.Lacking):
        return 'denied' in str(ex).lower()
    return False


def _temporary(name):
    suffix = '.part-' + secrets.token_hex(4)
    raw = os.fsencode(name)[:names.MAX_BYTES - len(suffix) - 1]
    return '.' + os.fsdecode(raw) + suffix


def _is_local(folder_fd, name):
    try:
        return os.stat(name, dir_fd=folder_fd, follow_symlinks=False)
    except FileNotFoundError:
        return None


def local_conflicts(folder, wanted):
    """Which of these names are taken in the local folder."""
    return [n for n in wanted
            if names.safe(n) and os.path.lexists(os.path.join(folder, n))]


# Totals ----------------------------------------------------------------------

class _Totals:
    def __init__(self, job):
        self.job, self.bytes, self.files = job, 0, 0
        self.folders = 0

    def count(self, size):
        self.job.check()
        self.bytes += size
        self.files += 1
        if self.files + self.folders > MAX_FILES:
            raise OSError('too many files')

    def folder(self):
        self.folders += 1
        if self.files + self.folders > MAX_FILES:
            raise OSError('too many files')

    def done(self):
        self.job.total_bytes, self.job.total_files = self.bytes, self.files


def _scan_remote(remote, path, entry, totals, depth=0):
    if stat.S_ISREG(entry.mode):
        totals.count(entry.size)
        return
    if not stat.S_ISDIR(entry.mode) or depth > MAX_DEPTH:
        return
    totals.job.check()
    totals.folder()
    try:
        found = remote.list(path)
    except OSError as ex:
        if not _unreadable(ex):
            raise
        return
    for child in found:
        if not child.is_link and names.safe(child.name):
            _scan_remote(remote, names.join(path, child.name), child, totals,
                         depth + 1)


def _scan_local(path, totals, depth=0):
    info = os.stat(path) if depth == 0 else os.lstat(path)
    if stat.S_ISREG(info.st_mode):
        totals.count(info.st_size)
    elif stat.S_ISDIR(info.st_mode) and depth <= MAX_DEPTH:
        with os.scandir(path) as found:
            children = [child.path for child in found]
        for child in children:
            _scan_local(child, totals, depth + 1)


# Downloads -------------------------------------------------------------------

def _publish(folder_fd, temporary, name, replace):
    if replace:  # a link there is replaced itself, not followed
        os.replace(temporary, name, src_dir_fd=folder_fd,
                   dst_dir_fd=folder_fd)
        return
    try:  # fails if something appeared meanwhile
        os.link(temporary, name, src_dir_fd=folder_fd, dst_dir_fd=folder_fd,
                follow_symlinks=False)
    except OSError as ex:
        if ex.errno == errno.EEXIST:
            raise
        if _is_local(folder_fd, name):  # a file system without hard links
            raise FileExistsError(name) from None
        os.replace(temporary, name, src_dir_fd=folder_fd,
                   dst_dir_fd=folder_fd)
        return
    os.unlink(temporary, dir_fd=folder_fd)


def _get_file(remote, path, entry, folder_fd, name, replace, job):
    job.file(names.shown(name))
    limit = max(entry.size * 2, entry.size + GROWTH)
    temporary = _temporary(name)
    # Never executable, and no more open than on the server
    descriptor = os.open(
        temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
        (entry.mode & 0o666) or 0o600, dir_fd=folder_fd)
    try:
        with os.fdopen(descriptor, 'wb') as handle:
            received = [0]

            def write(data):
                received[0] += len(data)
                if received[0] > limit:
                    raise OSError('the server sends more than the file holds')
                handle.write(data)
                job.add(len(data))

            remote.read(path, write)
        if received[0] < entry.size:  # it shrank, or part of it was lost
            now = remote.stat(path)
            if now is None or now.size != received[0]:
                raise OSError(tr('files_truncated', name=names.shown(name)))
        _publish(folder_fd, temporary, name, replace)
    except BaseException as ex:
        try:
            os.unlink(temporary, dir_fd=folder_fd)
        except OSError:
            pass
        if not _unreadable(ex):
            raise
        job.skip('unreadable', name)


def _get_folder(remote, path, entry, folder_fd, name, job, depth):
    if depth > MAX_DEPTH:
        raise OSError('folders are too deep')
    job.folder()
    try:
        os.mkdir(name, (entry.mode & 0o777) | 0o700, dir_fd=folder_fd)
    except FileExistsError:
        pass
    try:  # a link on this computer is not a folder to write into
        inside = os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW,
                         dir_fd=folder_fd)
    except OSError:
        job.skip('exists', name)
        return
    try:
        job.check()
        try:
            children = remote.list(path)
        except OSError as ex:
            if not _unreadable(ex):
                raise
            job.skip('unreadable', name)
            return
        for child in children:
            if child.is_link:
                job.skip('link', child.name)
            elif not names.safe(child.name):
                job.skip('name', child.name)
            elif child.is_dir:
                _get_folder(remote, names.join(path, child.name), child,
                            inside, child.name, job, depth + 1)
            elif not stat.S_ISREG(child.mode):
                job.skip('special', child.name)
            else:
                found = _is_local(inside, child.name)
                if found and stat.S_ISDIR(found.st_mode):
                    job.skip('exists', child.name)
                else:
                    _get_file(remote, names.join(path, child.name), child,
                              inside, child.name, True, job)
    finally:
        os.close(inside)


def download(remote, paths, folder, job, replace=()):
    """Copy files and folders of the server into "folder".

    replace: the names there that may be overwritten (folders are merged).
    """
    folder_fd = os.open(folder, os.O_RDONLY | os.O_DIRECTORY)
    try:
        wanted, totals = [], _Totals(job)
        for path in paths:
            name = posixpath.basename(path.rstrip('/'))
            if not names.safe(name):
                job.skip('name', name)
                continue
            entry = remote.stat(path)  # a link chosen by the user is followed
            found = _is_local(folder_fd, name)
            if entry is None:
                job.skip('missing', name)
            elif found and (name not in replace or stat.S_ISDIR(entry.mode)
                            != stat.S_ISDIR(found.st_mode)):
                job.skip('exists', name)
            elif not (stat.S_ISDIR(entry.mode) or stat.S_ISREG(entry.mode)):
                job.skip('special', name)
            else:
                wanted.append((path, name, entry))
                _scan_remote(remote, path, entry, totals)
        totals.done()
        free = shutil.disk_usage(folder).free
        if totals.bytes > free:
            raise NoSpace(totals.bytes, free)
        for path, name, entry in wanted:
            if stat.S_ISDIR(entry.mode):
                _get_folder(remote, path, entry, folder_fd, name, job, 0)
            else:
                _get_file(remote, path, entry, folder_fd, name,
                          name in replace, job)
    finally:
        os.close(folder_fd)


# Uploads ---------------------------------------------------------------------

def _open_regular(path, follow):
    """A regular file to read; None for anything else (a pipe would hang)."""
    flags = os.O_RDONLY | os.O_NONBLOCK | (0 if follow else os.O_NOFOLLOW)
    try:
        descriptor = os.open(path, flags)
    except OSError as ex:
        if ex.errno == errno.ELOOP:
            return None
        raise
    if not stat.S_ISREG(os.fstat(descriptor).st_mode):
        os.close(descriptor)
        return None
    return os.fdopen(descriptor, 'rb')


def _same_start(remote, handle, target, length):
    """Are the "length" bytes on the server the start of the local file?"""
    if not length:
        return True
    total, left = hashlib.sha256(), length
    while left:
        data = handle.read(min(left, 65536))
        if not data:
            return False
        total.update(data)
        left -= len(data)
    return total.hexdigest() == remote.digest(target, length)


def _send(remote, handle, local, target, old, job, resume):
    """Send the open file to target; old: the Entry there now, or None."""
    info = os.fstat(handle.fileno())
    offset = 0
    if old is not None and resume:
        if old.size > info.st_size \
                or not _same_start(remote, handle, target, old.size):
            job.differs.append((local, target))
            return
        offset = old.size
        job.had += offset
        if offset == info.st_size:
            return
    handle.seek(offset)
    if old is not None and not resume and info.st_size <= SMALL:
        # As a save does: never left cut short, and the file stays what it was
        remote.replace(target, handle.read, job.add)
        return

    def read(count):
        data = handle.read(count)
        job.add(len(data))
        return data

    # A cancelled or lost upload stays there, to be resumed
    remote.write(target, read, info.st_mode & 0o777, new=old is None,
                 offset=offset)


def _link_there(remote, target, name, job):
    """A link on the server is never written through: say where it points."""
    try:
        points = remote.readlink(target)
    except OSError:
        points = '?'
    job.skip('linktarget', '%s → %s' % (name, points))


def _put(remote, local, target, job, replace, resume, depth):
    name = os.path.basename(local)
    info = os.stat(local) if depth == 0 else os.lstat(local)
    old = remote.stat(target, follow=False)
    if stat.S_ISDIR(info.st_mode):
        if depth > MAX_DEPTH:
            raise OSError('folders are too deep')
        if old is not None and old.is_link:
            _link_there(remote, target, name, job)
            return
        if old is None:
            remote.mkdir(target)
        elif not old.is_dir:
            job.skip('exists', name)
            return
        with os.scandir(local) as found:
            children = sorted(found, key=lambda e: e.name)
        for child in children:
            _put(remote, child.path, names.join(target, child.name), job,
                 replace, resume, depth + 1)
        return
    if not stat.S_ISREG(info.st_mode):
        job.skip('link' if stat.S_ISLNK(info.st_mode) else 'special', name)
        return
    if old is not None and old.is_link:
        _link_there(remote, target, name, job)
        return
    if old is not None and old.is_dir:
        job.skip('exists', name)
        return
    handle = _open_regular(local, follow=depth == 0)
    if handle is None:
        job.skip('special', name)
        return
    with handle:
        job.file(names.shown(name))
        _send(remote, handle, local, target, old, job, resume)


def remote_conflicts(remote, wanted, folder):
    """{name: Entry} of the names that are taken in the remote folder."""
    found = {n: remote.stat(names.join(folder, n), follow=False)
             for n in wanted if names.listable(n)}
    return {name: entry for name, entry in found.items() if entry is not None}


def upload(remote, sources, folder, job, replace=(), resume=False):
    """Copy local files and folders into the remote "folder".

    replace: the names there that may be overwritten (folders are merged).
    resume: of a file that is there, send only what is missing, if what is
    there is the start of the local one; else note it in job.differs.
    """
    wanted, totals = [], _Totals(job)
    for source in sources:
        source = os.path.abspath(source)
        name = os.path.basename(source)
        if not names.listable(name) or not os.path.exists(source):
            job.skip('name', name)
            continue
        target = names.join(folder, name)
        if name not in replace \
                and remote.stat(target, follow=False) is not None:
            job.skip('exists', name)
            continue
        wanted.append((source, target))
        _scan_local(source, totals)
    totals.done()
    for source, target in wanted:
        _put(remote, source, target, job, replace, resume, 0)


def upload_again(remote, pairs, job):
    """Replace the files that could not be resumed: (local, remote) pairs."""
    totals = _Totals(job)
    for local, _target in pairs:
        _scan_local(local, totals)
    totals.done()
    for local, target in pairs:
        _put(remote, local, target, job, (), False, 0)


def delete(remote, paths, job):
    job.total_files = len(paths)
    for path in paths:
        job.file(names.shown(posixpath.basename(path)))
        remote.remove(path)


def chown(remote, paths, user, group, recursive, job):
    job.total_files = len(paths)
    for path in paths:
        job.file(names.shown(posixpath.basename(path)))
        for name in remote.chown(path, user, group, recursive, job.check):
            job.skip('link', name)


def move(remote, paths, folder, job):
    job.total_files = len(paths)
    for path in paths:
        name = posixpath.basename(path)
        target = names.join(folder, name)
        if target == path:
            continue
        if (folder + '/').startswith(path + '/'):  # into itself
            job.skip('itself', name)
            continue
        job.file(names.shown(name))
        try:
            remote.rename(path, target)
        except (FileExistsError, shellfs.Exists):
            job.skip('exists', name)


# tar.gz ----------------------------------------------------------------------

def targz(remote, folder, wanted, output, job):
    """Write the local file "output" with these entries of the remote folder.

    The server compresses if the account can run tar; else the files are read
    one by one and compressed here.
    """
    wanted = [n for n in wanted
              if all(map(names.listable, n.split('/')))]  # never ".."
    temporary = os.path.join(os.path.dirname(os.path.abspath(output)),
                             _temporary(os.path.basename(output)))
    # It may hold private files of the server
    descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with os.fdopen(descriptor, 'w+b') as handle:
            try:
                _server_targz(remote, folder, wanted, handle, temporary, job)
            except shellfs.NoShell:
                handle.seek(0)
                handle.truncate()
                _local_targz(remote, folder, wanted, handle, job)
        os.replace(temporary, output)
    except BaseException:
        try:
            os.unlink(temporary)
        except OSError:
            pass
        raise


def _whole(path, job):
    """Is the gzip stream complete?"""
    try:
        with gzip.open(path) as stream:
            while stream.read(1 << 20):
                job.check()
    except (OSError, EOFError):
        return False
    return True


def _server_targz(remote, folder, wanted, handle, temporary, job):
    # Where the shell may see another folder than SFTP, it is read over SFTP
    if remote.method == 'sftp' and not remote._trusted(folder, True):
        raise shellfs.NoShell('the shell may not see this folder')
    script = ('command -v tar >/dev/null && command -v gzip >/dev/null '
              '|| exit 127\nexec tar -czf - -C %s -- %s\n') % (
        shellfs.q(folder), ' '.join(shellfs.q(n) for n in wanted))
    # The server decides how much it sends
    limit = min(MAX_ARCHIVE, shutil.disk_usage(os.path.dirname(temporary)).free)
    received = 0
    child = shellfs.start(remote.link, script, job.cancel)
    try:
        child.close_input()
        while True:
            data = bytes(child.received)
            child.received.clear()
            if data:
                received += len(data)
                if received > limit:
                    raise shellfs.Error(tr('files_targz_large'))
                handle.write(data)
                job.add(len(data))
            if child.eof:
                break
            try:
                child.fill()
            except EOFError:
                pass
        status = child.finish()
        errors = bytes(child.errors).decode('utf-8', 'replace').strip()
    finally:
        child.close()
    # Nothing came: a tar or gzip that cannot do it, so compress here
    if status == 127 or status and not received:
        raise shellfs.NoShell('no usable tar on the server')
    handle.flush()
    # 1: a file changed while it was read; 2: one could not be read
    if status > 2 or 'not recoverable' in errors or not _whole(temporary, job):
        raise shellfs.Error(errors.splitlines()[-1][:200] if errors
                            else 'error %d' % status, status)
    if status:
        job.skip('changed' if status == 1 else 'unreadable',
                 posixpath.basename(folder) or '/')
    job.server_made = True


class _Stream:
    """Gives tarfile exactly "size" bytes of a remote file, as they arrive."""

    def __init__(self, remote, path, size, job):
        # The clients push data and tarfile pulls it: kept in memory, or in a
        # private temporary file if large
        self.spool = tempfile.SpooledTemporaryFile(8 * 1024 * 1024)
        got = [0]

        def write(data):
            got[0] += len(data)
            if got[0] > max(size * 2, size + GROWTH):
                raise OSError('the server sends more than the file holds')
            self.spool.write(data)
            job.add(len(data))

        try:
            remote.read(path, write)
        except BaseException:
            self.spool.close()
            raise
        self.spool.seek(0)

    def read(self, count):
        data = self.spool.read(count)
        return data + b'\0' * (count - len(data))  # a file that shrank


def _add(remote, archive, path, name, entry, job, depth):
    info = tarfile.TarInfo(name)
    info.mtime = entry.mtime
    info.mode = entry.mode & 0o777
    if entry.is_link:  # a link could make extraction write elsewhere
        job.skip('link', name)
    elif entry.is_dir:
        if depth > MAX_DEPTH:
            raise OSError('folders are too deep')
        job.folder()
        info.type = tarfile.DIRTYPE
        archive.addfile(info)
        try:
            children = remote.list(path)
        except OSError as ex:
            if not _unreadable(ex):
                raise
            job.skip('unreadable', name)
            return
        for child in children:
            _add(remote, archive, names.join(path, child.name),
                 name + '/' + child.name, child, job, depth + 1)
    elif not stat.S_ISREG(entry.mode):
        job.skip('special', name)
    else:
        job.file(names.shown(name))
        try:
            stream = _Stream(remote, path, entry.size, job)
        except OSError as ex:
            if not _unreadable(ex):
                raise
            job.skip('unreadable', name)
            return
        info.size = entry.size
        with stream.spool:
            archive.addfile(info, stream)


def _local_targz(remote, folder, wanted, handle, job):
    found, totals = [], _Totals(job)
    for name in wanted:
        path = folder
        for part in name.split('/'):
            path = names.join(path, part)
        entry = remote.stat(path, follow=False)
        if entry is None:
            job.skip('missing', name)
            continue
        found.append((path, name, entry._replace(name=name)))
        _scan_remote(remote, path, entry, totals)
    totals.done()
    with gzip.GzipFile(fileobj=handle, mode='wb') as compressed, \
            tarfile.open(fileobj=compressed, mode='w|') as archive:
        for path, name, entry in found:
            _add(remote, archive, path, name, entry, job, 0)
