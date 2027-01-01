"""A small SFTP version 3 client over "ssh -s sftp" (no Gtk here).

Names and attributes come in binary, so nothing depends on reading the text of
ls. Whatever the server sends is checked: packet sizes, counts and types.
"""

import stat
import struct

from ssh_sidebar_lib import pipes

INIT, VERSION, OPEN, CLOSE, READ, WRITE, LSTAT = 1, 2, 3, 4, 5, 6, 7
SETSTAT, OPENDIR, READDIR, REMOVE, MKDIR, RMDIR = 9, 11, 12, 13, 14, 15
REALPATH, STAT, RENAME, READLINK = 16, 17, 18, 19
EXTENDED = 200
POSIX_RENAME = b'posix-rename@openssh.com'  # a rename that replaces
LSETSTAT = b'lsetstat@openssh.com'
STATUS, HANDLE, DATA, NAME, ATTRS = 101, 102, 103, 104, 105

OK, EOF, NO_SUCH_FILE, DENIED, FAILURE = 0, 1, 2, 3, 4

F_READ, F_WRITE, F_CREAT, F_TRUNC, F_EXCL = 1, 2, 8, 0x10, 0x20

MAX_PACKET = 1024 * 1024  # OpenSSH sends 256 KiB at most
CHUNK = 32 * 1024  # what every server accepts
WINDOW = 32  # requests waiting for their answer
MAX_ENTRIES = 100000  # of one folder
MAX_NAMES = 16 * 1024 * 1024  # bytes of all their names


class Error(OSError):
    def __init__(self, message, code=FAILURE):
        super().__init__(message)
        self.code = code


class Unavailable(Error):
    """No channel for SFTP; "status" and "stderr" of ssh say why."""

    def __init__(self, status=None, stderr=''):
        super().__init__('no SFTP on this server')
        self.status, self.stderr = status, stderr


class Packet:
    """Reads the fields of an answer, refusing what does not fit."""

    def __init__(self, data):
        self.data, self.at = data, 0

    def bytes(self, count):
        if count > len(self.data) - self.at:
            raise Error('invalid answer of the server')
        self.at += count
        return self.data[self.at - count:self.at]

    def number(self):
        return struct.unpack('>I', self.bytes(4))[0]

    def long(self):
        return struct.unpack('>Q', self.bytes(8))[0]

    def string(self):
        return self.bytes(self.number())

    def attributes(self, owner=None):
        """(mode, size, modification time); None where not told.

        owner: a list that gets the user and group numbers.
        """
        flags = self.number()
        mode = size = mtime = None
        if flags & 1:
            size = self.long()
        if flags & 2:
            ids = self.number(), self.number()
            if owner is not None:
                owner.extend(ids)
        if flags & 4:
            mode = self.number()
        if flags & 8:
            self.number()
            mtime = self.number()
        if flags & 0x80000000:
            for _ in range(self.number()):
                self.string()
                self.string()
        return mode, size, mtime


def _string(value):
    return struct.pack('>I', len(value)) + value


def _path(path):
    return _string(path.encode('utf-8', 'surrogateescape'))


def _permissions(mode):
    return struct.pack('>II', 4, mode)


class Client:
    def __init__(self, argv, cancel=None):
        """OSError if there is no SFTP at the other end."""
        self.pipes = pipes.Pipes(argv, cancel)
        self.last = 0
        try:
            self._write(INIT, struct.pack('>I', 3))
            kind, packet = self._read()
            if kind != VERSION or packet.number() < 3:
                raise Error('no SFTP on this server')
            self.extensions = set()
            while packet.at < len(packet.data):
                self.extensions.add(packet.string())
                packet.string()
        except (EOFError, BrokenPipeError):
            raise self._unavailable() from None
        except Error:
            if self.pipes.eof:
                raise self._unavailable() from None
            self.close()
            raise
        except BaseException:
            self.close()
            raise

    def _unavailable(self):
        try:
            status = self.pipes.finish()  # reads what ssh says about it
        except OSError:
            status = None
        errors = bytes(self.pipes.errors).decode('utf-8', 'replace')
        self.close()
        return Unavailable(status, errors)

    def close(self):
        self.pipes.close()

    # Packets -----------------------------------------------------------------

    def _write(self, kind, payload):
        try:
            self.pipes.send(struct.pack('>IB', len(payload) + 1, kind)
                            + payload)
        except BrokenPipeError:
            raise Error('the connection was lost') from None

    def _read(self):
        length, = struct.unpack('>I', self.pipes.take(4))
        if not 1 <= length <= MAX_PACKET:
            raise Error('invalid answer of the server')
        data = self.pipes.take(length)
        return data[0], Packet(data[1:])

    def _send(self, kind, *fields):
        self.last = (self.last + 1) & 0xffffffff
        self._write(kind, struct.pack('>I', self.last) + b''.join(fields))
        return self.last

    def _receive(self):
        try:
            kind, packet = self._read()
        except EOFError:
            raise Error('the connection was lost') from None
        return packet.number(), kind, packet

    @staticmethod
    def _status(packet):
        code = packet.number()
        try:
            message = packet.string().decode('utf-8', 'replace')[:200]
        except Error:
            message = ''
        return code, message

    def _request(self, kind, *fields, expect=STATUS):
        number = self._send(kind, *fields)
        answered, kind, packet = self._receive()
        if answered != number:
            raise Error('invalid answer of the server')
        if kind == STATUS:
            code, message = self._status(packet)
            if expect == STATUS and code == OK:
                return None
            raise Error(message or 'error %d' % code, code)
        if kind != expect:
            raise Error('invalid answer of the server')
        return packet

    # Operations --------------------------------------------------------------

    def realpath(self, path):
        packet = self._request(REALPATH, _path(path), expect=NAME)
        if packet.number() != 1:
            raise Error('invalid answer of the server')
        return packet.string().decode('utf-8', 'surrogateescape')

    def stat(self, path, follow=True):
        """(mode, size, mtime) of the path."""
        return self._request(STAT if follow else LSTAT, _path(path),
                             expect=ATTRS).attributes()

    def owner(self, path, follow=True):
        """[user, group] numbers of the file, or []."""
        found = []
        self._request(STAT if follow else LSTAT, _path(path),
                      expect=ATTRS).attributes(found)
        return found

    def chown(self, path, owner, follow=True):
        """Without "follow", a link is changed itself where the server can do
        that; elsewhere the caller must not give one."""
        change = struct.pack('>III', 2, *owner)
        if not follow and LSETSTAT in self.extensions:
            self._request(EXTENDED, _string(LSETSTAT), _path(path), change)
        else:
            self._request(SETSTAT, _path(path), change)

    def readlink(self, path):
        packet = self._request(READLINK, _path(path), expect=NAME)
        if packet.number() != 1:
            raise Error('invalid answer of the server')
        return packet.string().decode('utf-8', 'surrogateescape')

    def replace(self, old, new):
        """Rename over "new"; False if the server cannot."""
        if POSIX_RENAME not in self.extensions:
            return False
        self._request(EXTENDED, _string(POSIX_RENAME), _path(old), _path(new))
        return True

    def _handle(self, kind, *fields):
        handle = self._request(kind, *fields, expect=HANDLE).string()
        if len(handle) > 256:
            raise Error('invalid answer of the server')
        return _string(handle)

    def listdir(self, path):
        """[(name, (mode, size, mtime))], as the server tells them."""
        return [(name, attributes)
                for name, _line, attributes in self._listing(path)]


    def links(self, path):
        """How many names the file has, or 1 if the server does not say: only
        the "ls -l" line of a listing may tell."""
        folder, _slash, wanted = path.rpartition('/')
        for name, line, _attributes in self._listing(folder or '/', wanted):
            if name == wanted:
                fields = line.split()
                if len(fields) > 1 and fields[1].isdigit():
                    return int(fields[1])
        return 1

    def _listing(self, path, wanted=None):
        """[(name, "ls -l" line, attributes)] of a folder. Only the line of
        "wanted" is kept: a server may make them of any length."""
        handle = self._handle(OPENDIR, _path(path))
        found, size = [], 0
        while True:
            try:
                packet = self._request(READDIR, handle, expect=NAME)
            except Error as ex:
                if ex.code != EOF:
                    raise
                break
            count = packet.number()
            if not count:
                break
            for _ in range(count):
                raw = packet.string()
                size += len(raw)
                name = raw.decode('utf-8', 'surrogateescape')
                line = packet.string()
                found.append((name, line if name == wanted else b'',
                              packet.attributes()))
                if len(found) > MAX_ENTRIES or size > MAX_NAMES:
                    raise Error('too many files in this folder')
        self._request(CLOSE, handle)
        return found

    def mkdir(self, path):
        self._request(MKDIR, _path(path), struct.pack('>I', 0))

    def rmdir(self, path):
        self._request(RMDIR, _path(path))

    def remove(self, path):
        self._request(REMOVE, _path(path))

    def rename(self, old, new):
        """Version 3 never replaces what exists."""
        self._request(RENAME, _path(old), _path(new))

    def chmod(self, path, mode):
        self._request(SETSTAT, _path(path), _permissions(mode))

    def read(self, path, write):
        """Give write() the contents of the file, in order."""
        handle = self._handle(OPEN, _path(path), struct.pack('>II', F_READ, 0))
        waiting = {}  # request number -> (offset, length)
        arrived = {}  # offset -> data
        next_offset = done = 0
        end = None

        def ask(offset, length):
            waiting[self._send(READ, handle, struct.pack(
                '>QI', offset, length))] = (offset, length)

        while True:
            while end is None and len(waiting) + len(arrived) < WINDOW:
                ask(next_offset, CHUNK)
                next_offset += CHUNK
            if not waiting:
                break
            number, kind, packet = self._receive()
            if number not in waiting:
                raise Error('invalid answer of the server')
            offset, length = waiting.pop(number)
            if kind == DATA:
                data = packet.string()
                if not data or len(data) > length:
                    raise Error('invalid answer of the server')
                arrived[offset] = data
                if len(data) < length:  # ask for the rest
                    ask(offset + len(data), length - len(data))
            elif kind == STATUS:
                code, message = self._status(packet)
                if code != EOF:
                    raise Error(message or 'error %d' % code, code)
                end = offset if end is None else min(end, offset)
            else:
                raise Error('invalid answer of the server')
            while done in arrived:
                data = arrived.pop(done)
                done += len(data)
                write(data)
        if end is None or done < end:
            raise Error('the file changed while it was read')
        self._request(CLOSE, handle)

    def write(self, path, read, mode, new, offset=0):
        """Write what read(count) returns until it is empty.

        new: the file must not exist, and gets "mode". Otherwise its contents are
        replaced and it keeps its permissions and owner. offset: keep that many
        bytes of the file and write from there.
        """
        flags = F_WRITE | F_CREAT | (F_EXCL if new else
                                     0 if offset else F_TRUNC)
        attributes = _permissions(mode) if new else struct.pack('>I', 0)
        handle = self._handle(OPEN, _path(path), struct.pack('>I', flags),
                              attributes)
        waiting = set()
        data = True
        while data or waiting:
            while data and len(waiting) < WINDOW:
                data = read(CHUNK)
                if data:
                    waiting.add(self._send(WRITE, handle, struct.pack(
                        '>Q', offset), _string(data)))
                    offset += len(data)
            if not waiting:
                continue
            number, kind, packet = self._receive()
            if number not in waiting or kind != STATUS:
                raise Error('invalid answer of the server')
            waiting.discard(number)
            code, message = self._status(packet)
            if code != OK:
                raise Error(message or 'error %d' % code, code)
        self._request(CLOSE, handle)


def is_dir(mode):
    return mode is not None and stat.S_ISDIR(mode)
