"""A fake SFTP server that misbehaves, run as "hostile_sftp.py HOW"."""

import struct
import sys


def read_packet():
    head = sys.stdin.buffer.read(4)
    if len(head) < 4:
        sys.exit(0)
    data = sys.stdin.buffer.read(struct.unpack('>I', head)[0])
    return data[0], data[1:]


def send(kind, payload):
    sys.stdout.buffer.write(
        struct.pack('>IB', len(payload) + 1, kind) + payload)
    sys.stdout.buffer.flush()


def string(value):
    return struct.pack('>I', len(value)) + value


def main(how):
    read_packet()
    if how == 'huge':  # announces 4 GiB
        sys.stdout.buffer.write(struct.pack('>IB', 0xffffffff, 2))
        sys.stdout.buffer.flush()
        sys.stdin.buffer.read()
        return
    send(2, struct.pack('>I', 3))
    listed = False
    while True:
        kind, body = read_packet()
        number = body[:4]
        if how == 'silent':
            sys.stdin.buffer.read()
            return
        if how == 'short':  # a string longer than its packet
            send(104, number + struct.pack('>II', 1, 100000) + b'x')
        elif how == 'wrong_id':
            send(101, struct.pack('>II', 12345, 0) + string(b'') * 2)
        elif kind in (3, 11):  # open, opendir
            send(102, number + string(b'h'))
        elif kind == 12:  # readdir
            if how == 'endless':
                name = b'x' * 60000
                send(104, number + struct.pack('>I', 16) + (
                    string(name) + string(b'') + struct.pack('>I', 0)) * 16)
            elif listed and how == 'long_lines':
                send(101, number + struct.pack('>I', 1) + string(b'') * 2)
            elif how == 'long_lines':
                listed = True
                send(104, number + struct.pack('>I', 8) + b''.join(
                    string(b'f%d' % n) + string(b'-' * 100000)
                    + struct.pack('>I', 0) for n in range(8)))
            elif listed:
                send(101, number + struct.pack('>I', 1) + string(b'') * 2)
            else:
                listed = True
                names = (b'.', b'..', b'../../escape', b'/etc/passwd',
                         b'a/b', b'nul\0', b'', b'ok', b'ok', b'\x1b[2J',
                         b'.hidden', b'\xff')
                send(104, number + struct.pack('>I', len(names)) + b''.join(
                    string(n) + string(b'drwx rm -rf /') + struct.pack(
                        '>II', 4, 0o100644) for n in names))
        elif kind == 5:  # read
            offset, length = struct.unpack('>QI', body[-12:])
            if how == 'too_much':
                send(103, number + string(b'y' * (length + 1)))
            else:  # never ends
                send(103, number + string(b'z' * length))
        else:
            send(101, number + struct.pack('>I', 0) + string(b'') * 2)


if __name__ == '__main__':
    main(sys.argv[1])
