"""Talk to a child process without ever blocking (no Gtk here).

Every wait can be cancelled and gives up after a while without any byte, so a
server that stops answering never holds the panel.
"""

import os
import selectors
import subprocess
import time

IDLE = 60  # seconds without a byte in either direction


class Cancelled(Exception):
    pass


def cancelled(error):
    """By name: what a window kept from before a reload of the plugin raises
    its own class."""
    return type(error).__name__ == Cancelled.__name__


class Timeout(OSError):
    pass


class Pipes:
    def __init__(self, argv, cancel=None, idle=IDLE):
        self.cancel, self.idle = cancel, idle
        self.process = subprocess.Popen(
            argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.PIPE, bufsize=0, close_fds=True)
        self.received = bytearray()
        self.errors = bytearray()  # the start of stderr
        self.selector = selectors.DefaultSelector()
        for stream in (self.process.stdout, self.process.stderr):
            os.set_blocking(stream.fileno(), False)
            self.selector.register(stream, selectors.EVENT_READ)
        os.set_blocking(self.process.stdin.fileno(), False)
        self.eof = False

    def _step(self, sending):
        """Wait for one event. Returns the bytes of "sending" written."""
        stdin = self.process.stdin
        if sending:
            self.selector.register(stdin, selectors.EVENT_WRITE)
        try:
            deadline = time.monotonic() + self.idle
            while True:
                if self.cancel is not None and self.cancel.is_set():
                    raise Cancelled()
                events = self.selector.select(0.1)
                if events:
                    break
                if time.monotonic() > deadline:
                    raise Timeout('the server does not answer')
        finally:
            if sending:
                self.selector.unregister(stdin)
        written = 0
        for key, _mask in events:
            if key.fileobj is stdin:
                written = os.write(stdin.fileno(), sending[:65536])
                continue
            data = os.read(key.fileobj.fileno(), 65536)
            if key.fileobj is self.process.stdout:
                if data:
                    self.received += data
                else:
                    self.eof = True
                    self.selector.unregister(key.fileobj)
            elif data:
                if len(self.errors) < 4096:
                    self.errors += data
            else:
                self.selector.unregister(key.fileobj)
        return written

    def send(self, data):
        view = memoryview(data)
        while view:
            view = view[self._step(view):]

    def fill(self):
        """Wait for more output; EOFError when there is none."""
        size = len(self.received)
        while len(self.received) == size:
            if self.eof:
                raise EOFError()
            self._step(None)

    def take(self, count):
        """Exactly count bytes of the output."""
        while len(self.received) < count:
            self.fill()
        data = bytes(self.received[:count])
        del self.received[:count]
        return data

    def close_input(self):
        if not self.process.stdin.closed:
            self.process.stdin.close()

    def finish(self):
        """The exit status, once all was read (what is left is dropped)."""
        self.close_input()
        while self.selector.get_map():
            self._step(None)
            self.received.clear()
        try:
            return self.process.wait(self.idle)
        except subprocess.TimeoutExpired:
            raise Timeout('the server does not answer') from None

    def close(self):
        if self.process.poll() is None:
            self.process.kill()
        self.process.wait()
        self.selector.close()
        for stream in (self.process.stdin, self.process.stdout,
                       self.process.stderr):
            stream.close()
