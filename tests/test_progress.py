"""Speed and time left of a transfer, with a clock of the test."""

import threading
import types
import unittest

import helpers
from ssh_sidebar_lib import progress


class Clock:
    now = 100.0

    def __call__(self):
        return self.now


class Meter(helpers.TestCase):
    def setUp(self):
        super().setUp()
        self.clock = Clock()
        self.meter = progress.Meter(self.clock)

    def move(self, seconds, rate, start=0, files=1):
        for second in range(1, seconds + 1):
            self.clock.now += 1
            self.meter.sample(start + rate * second, files)
        return start + rate * seconds

    def test_speed_and_time_left(self):
        self.meter.sample(0, 1)
        self.move(10, 1000)
        self.assertAlmostEqual(self.meter.speed(), 1000, delta=1)
        self.assertAlmostEqual(self.meter.remaining(5000, 0), 5, delta=0.1)

    def test_nothing_is_guessed_without_data(self):
        self.assertIsNone(self.meter.speed())
        self.meter.sample(0, 1)
        self.move(2, 1000)
        self.assertIsNone(self.meter.remaining(5000, 0), 'too soon')
        self.move(5, 1000, 2000)
        self.assertIsNone(self.meter.remaining(None, None), 'total unknown')
        self.clock.now += progress.STALL + 1
        self.assertIsNone(self.meter.speed(), 'nothing moves')
        self.assertIsNone(self.meter.remaining(5000, 0))

    def test_one_fast_moment_does_not_take_over(self):
        self.meter.sample(0, 1)
        total = self.move(20, 1000)
        self.clock.now += 0.01
        self.meter.sample(total + 1000, 1)  # 100 times faster
        self.assertLess(self.meter.speed(), 1500)

    def test_small_files_cost_more_than_their_bytes(self):
        for number in range(1, 11):  # a second each to open, 10 bytes
            self.meter.sample(10 * (number - 1), number)
            self.clock.now += 1
            self.meter.sample(10 * number, number)
        self.assertAlmostEqual(self.meter.remaining(1000, 100), 100,
                               delta=15)

    def test_durations(self):
        self.assertEqual([progress.duration(s) for s in (8, 185, 3729)],
                         ['8 s', '3:05', '1:02:09'])


@helpers.needs_display
class Texts(helpers.TestCase):
    def test_what_was_there_counts_as_done_but_not_as_speed(self):
        from ssh_sidebar_lib.ui import files_panel
        clock = Clock()
        job = types.SimpleNamespace(
            bytes=0, had=6000, files=1, total_bytes=10000, total_files=1,
            meter=progress.Meter(clock), cancel=threading.Event())
        job.meter.sample(0, 1)
        for job.bytes in range(100, 600, 100):
            clock.now += 1
            job.meter.sample(job.bytes, 1)
        fraction, bar, detail = files_panel.progress_texts(job, 2)
        self.assertAlmostEqual(fraction, 0.65)
        self.assertTrue(bar.startswith('65%'), bar)
        self.assertIn('/s', detail)
        self.assertIn('35 s left', detail)  # 3500 bytes at 100 a second
        self.assertIn('+2 waiting', detail)
        job.total_bytes = job.total_files = None
        fraction, _bar, detail = files_panel.progress_texts(job, 0)
        self.assertIsNone(fraction)
        self.assertNotIn('left', detail)


if __name__ == '__main__':
    unittest.main()
