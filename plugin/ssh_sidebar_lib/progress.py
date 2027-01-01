"""Speed and time left of a transfer (no Gtk here).

The time left is what the remaining bytes need at the recent speed, plus what
each remaining file costs apart from its bytes (opening, asking, closing):
many small files are slow even on a fast line.
"""

import math
import time

WINDOW = 8.0  # seconds: older measures fade with this
WARM_UP = 3.0  # nothing is guessed before this
STALL = 5.0  # without anything happening, there is no speed


class Meter:
    def __init__(self, clock=time.monotonic):
        self.clock = clock
        self.started = self.last = clock()
        self.bytes = self.files = 0
        self.fresh = False  # a file started and no byte of it arrived yet
        # Decaying sums: bytes moved in that time, files and their overhead
        self.moved = self.paced = self.moving = 0.0  # paced: in "moving"
        self.opened = self.overhead = 0.0

    def sample(self, count, files):
        """count: bytes moved now (not those already there); files: started."""
        now = self.clock()
        if count == self.bytes and files == self.files:
            return
        spent, self.last = now - self.last, now
        keep = math.exp(-spent / WINDOW)
        self.moved *= keep
        self.paced *= keep
        self.moving *= keep
        self.opened *= keep
        self.overhead *= keep
        if files != self.files or self.fresh:
            self.overhead += spent
            self.opened += files - self.files
        else:
            self.moving += spent
            self.paced += count - self.bytes
        self.moved += count - self.bytes
        if files != self.files:
            self.fresh = True
        if count != self.bytes:
            self.fresh = False
        self.bytes, self.files = count, files

    def speed(self):
        """Bytes a second, or None while it is not known."""
        now = self.clock()
        spent = self.moving + self.overhead
        if now - self.started < 1 or now - self.last > STALL \
                or not self.moved or not spent:
            return None
        return self.moved / spent

    def remaining(self, bytes_left, files_left):
        """Seconds to go, or None: not enough data or totals not known."""
        if bytes_left is None or files_left is None or self.speed() is None \
                or self.clock() - self.started < WARM_UP:
            return None
        each = self.overhead / self.opened if self.opened else 0.0
        if not self.paced:  # the speed already holds the overhead
            return max(max(0, bytes_left) / self.speed(),
                       max(0, files_left) * each)
        # With the overhead apart, the speed of the bytes alone
        return max(0, bytes_left) / (self.paced / self.moving) \
            + max(0, files_left) * each


def duration(seconds):
    """"8 s", "3:05", "1:02:09"."""
    seconds = int(seconds + 0.999)
    if seconds < 60:
        return '%d s' % seconds
    minutes, seconds = divmod(seconds, 60)
    if minutes < 60:
        return '%d:%02d' % (minutes, seconds)
    return '%d:%02d:%02d' % (*divmod(minutes, 60), seconds)
