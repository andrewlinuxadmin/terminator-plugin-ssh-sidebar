import contextlib
import io
import json
import os
import sys
import tempfile
import textwrap
import time
import unittest
from unittest import mock

import helpers
import run
import with_terminator


class Headless(helpers.TestCase):
    def command(self, x11, *installed):
        return run.headless_command(
            x11, lambda name: name if name in installed else None)

    def test_wayland_by_default(self):
        command = self.command(False, 'dbus-run-session', 'mutter',
                               'xvfb-run', 'Xvfb')
        self.assertIn('--no-x11', command)

    def test_x11_prefers_xvfb_and_falls_back_to_xwayland(self):
        with_xvfb = self.command(True, 'dbus-run-session', 'mutter',
                                 'xvfb-run', 'Xvfb')
        self.assertIn('xvfb-run', with_xvfb)
        without = self.command(True, 'dbus-run-session', 'mutter')
        self.assertIn('mutter', without)
        self.assertNotIn('--no-x11', without)

    def test_xorg_machine_without_mutter(self):
        self.assertIn('xvfb-run', self.command(
            False, 'dbus-run-session', 'xvfb-run', 'Xvfb'))

    def test_nothing_to_run_inside(self):
        self.assertIsNone(self.command(False, 'mutter'))
        self.assertIsNone(self.command(False, 'dbus-run-session'))


class Session(helpers.TestCase):
    def test_detected_from_the_environment(self):
        for expected, environment in (
                ('wayland', {'WAYLAND_DISPLAY': 'wayland-0', 'DISPLAY': ':0'}),
                ('wayland', {'XDG_SESSION_TYPE': 'wayland', 'DISPLAY': ':0'}),
                ('x11', {'XDG_SESSION_TYPE': 'x11', 'DISPLAY': ':0'}),
                ('x11', {'XDG_SESSION_TYPE': 'tty', 'DISPLAY': ':0'}),
                ('wayland', {}),
                ('x11', {run.SESSION: 'x11', 'XDG_SESSION_TYPE': 'wayland'})):
            with self.subTest(environment=environment):
                self.assertEqual(run.session_type(environment), expected)


class Jobs(helpers.TestCase):
    def test_every_test_runs_once_and_large_modules_are_cut(self):
        found = ['test_big.A.test_%02d' % i for i in range(run.CHUNK * 2 + 1)]
        found += ['test_small.B.test_a', run.SLOW + '.C.test_x',
                  run.SLOW + '.C.test_y']
        jobs = run.jobs(found)
        self.assertEqual(sorted(n for job in jobs for n in job), sorted(found))
        self.assertTrue(all(len(job) <= run.CHUNK for job in jobs))
        # Each scenario alone, and first
        self.assertEqual(jobs[:2], [[run.SLOW + '.C.test_x'],
                                    [run.SLOW + '.C.test_y']])
        for job in jobs:  # one module per process
            self.assertEqual(len({n.split('.')[0] for n in job}), 1)


def alive(pid):
    try:
        with open('/proc/%d/stat' % pid) as handle:
            return handle.read().rsplit(')', 1)[1].split()[0] != 'Z'
    except OSError:
        return False


class LeftBehind(helpers.TestCase):
    def test_what_a_killed_test_started_is_stopped(self):
        # A test that dies as the time limit kills it, with a program of its
        # own still running and holding the output
        with tempfile.TemporaryDirectory() as folder:
            note = os.path.join(folder, 'pid')
            with open(os.path.join(folder, 'test_dies.py'), 'w') as handle:
                handle.write(textwrap.dedent("""
                    import os, subprocess, unittest


                    class Dies(unittest.TestCase):
                        def test_dies(self):
                            left = subprocess.Popen(['sleep', '30'])
                            with open(%r, 'w') as handle:
                                handle.write(str(left.pid))
                            os._exit(1)
                """) % note)
            started = time.monotonic()
            with mock.patch.dict(os.environ, PYTHONPATH=os.pathsep.join(
                    [folder, *sys.path])):
                code = run.run(['test_dies.Dies.test_dies'], None)[1]
            self.assertEqual(code, 1)
            self.assertLess(time.monotonic() - started, 20)
            with open(note) as handle:
                left = int(handle.read())
        end = time.monotonic() + 5
        while alive(left) and time.monotonic() < end:
            time.sleep(0.02)
        self.assertFalse(alive(left))
        self.assertEqual(run.RUNNING, set())


class NewestRelease(helpers.TestCase):
    def setUp(self):
        super().setUp()
        patcher = mock.patch.object(with_terminator, 'download',
                                    return_value=b'{"tag_name": "v2.1.6"}')
        self.download = patcher.start()
        self.addCleanup(patcher.stop)

    def latest(self):
        return with_terminator.tag_of('latest', self.folder)

    def remember(self, tag, age):
        with open(os.path.join(self.folder, with_terminator.ANSWER),
                  'w') as handle:
            json.dump({'tag': tag, 'time': time.time() - age}, handle)

    def downloaded(self, tag, complete=True):
        os.mkdir(os.path.join(self.folder, tag))
        if complete:
            open(os.path.join(self.folder, tag, 'terminator'), 'w').close()

    def test_github_is_asked_once(self):
        self.assertEqual([self.latest(), self.latest()], ['v2.1.6'] * 2)
        self.download.assert_called_once()

    def test_a_given_version_asks_nothing(self):
        self.assertEqual(with_terminator.tag_of('2.1.4', self.folder),
                         'v2.1.4')
        self.download.assert_not_called()

    def test_an_old_or_damaged_answer_is_asked_again(self):
        for age in (with_terminator.FRESH + 1, -3600):  # or the clock changed
            self.remember('v2.1.5', age)
            self.assertEqual(self.latest(), 'v2.1.6')
        for text in ('', '[]', '{"tag": 5, "time": 0}', '{"tag": "../x"}'):
            with open(os.path.join(self.folder, with_terminator.ANSWER),
                      'w') as handle:
                handle.write(text)
            self.assertEqual(self.latest(), 'v2.1.6')
        self.assertEqual(self.download.call_count, 6)

    def test_terminator_latest_always_asks_and_keeps_the_answer(self):
        self.remember('v2.1.5', 0)
        with contextlib.redirect_stdout(io.StringIO()) as out:
            with_terminator.main(['--terminator-latest',
                                  '--cache', self.folder])
        self.assertEqual(out.getvalue(), '2.1.6\n')
        self.assertEqual(self.latest(), 'v2.1.6')
        self.download.assert_called_once()

    def test_what_serves_when_github_refuses(self):
        self.download.side_effect = OSError('rate limit')
        with contextlib.redirect_stderr(io.StringIO()):
            with self.assertRaises(OSError):  # nothing known
                self.latest()
            self.downloaded('v2.1.5')
            self.downloaded('v2.1.10')
            self.downloaded('v2.1.11', complete=False)
            self.downloaded('other')
            self.assertEqual(self.latest(), 'v2.1.10')
            self.remember('v2.1.9', with_terminator.FRESH * 9)
            self.assertEqual(self.latest(), 'v2.1.9')


class Network(helpers.TestCase):
    def test_a_forgotten_download_is_noticed(self):
        with self.assertRaises(OSError):
            with_terminator.download(with_terminator.LATEST)
        self.assertIn('api.github.com', helpers.CALLBACK_ERRORS.pop())


if __name__ == '__main__':
    unittest.main()
