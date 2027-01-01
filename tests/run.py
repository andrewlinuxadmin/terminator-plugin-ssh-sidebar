#!/usr/bin/env python3
"""Run the tests in parallel processes.

    tests/run.py                  unit tests
    tests/run.py --integration    also start real Terminators
    tests/run.py --integration --headless   no windows
    tests/run.py --integration --x11        as under X.org
    tests/run.py --list                     number the tests
    tests/run.py --test 41                  only that test

The session is detected: under X.org the tests run on X11, under Wayland on
Wayland. --x11 forces X11 in a Wayland session.

Each test module runs in processes of its own, a large one in several, and so
does each integration scenario, which is where most of the time goes. One
process per core runs at a time. The result of every test is printed as soon as
it finishes; the details of the failures follow their module. A test keeps its
number (#) until tests are added or removed.
"""

import argparse
import concurrent.futures
import faulthandler
import os
import re
import shutil
import signal
import subprocess
import sys
import threading
import time
import traceback
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
SLOW = 'test_integration'  # split into one process per test
CHUNK = 12  # the other modules: at most these tests in a process
SESSION = 'SSH_SIDEBAR_TEST_SESSION'
MARK = '@@result '  # how a process tells the parent about one test
HUNG = 60  # seconds: a test waiting for a window nobody answers
COLORS = {'ok': '32', 'FAIL': '31', 'ERROR': '31', 'skip': '33'}


def names(suite):
    for item in suite:
        if isinstance(item, unittest.TestSuite):
            yield from names(item)
        else:
            yield item.id()


def numbered():
    """Every test, in the order that gives each its number (from 1)."""
    found = sorted(names(unittest.defaultTestLoader.discover(HERE)))
    broken = [n for n in found if n.startswith('unittest.loader.')]
    if broken:
        sys.exit('could not import: ' + ', '.join(broken))
    return found


def jobs(found):
    """What each process runs: lists of test names, the slow ones first.

    A large module is cut into several processes, or it alone would take as
    long as everything else.
    """
    modules = {}
    for name in found:
        modules.setdefault(name.split('.')[0], []).append(name)
    slow = [[name] for name in modules.pop(SLOW, [])]
    parts = []
    for module in sorted(modules, key=lambda m: -len(modules[m])):
        tests = modules[module]
        parts += [tests[i:i + CHUNK] for i in range(0, len(tests), CHUNK)]
    return slow + parts


def cores():
    """The processors this process may use."""
    try:
        return len(os.sched_getaffinity(0))
    except AttributeError:
        return os.cpu_count() or 1


def title(job):
    """How a job is called in the report of its failure."""
    return job[0] if len(job) == 1 else '%s and %d more' % (job[0],
                                                           len(job) - 1)


class Reporter(unittest.TextTestResult):
    """Tells the parent process how each test ended, as soon as it does."""

    channel = None
    status = None

    def startTest(self, test):
        self.status, self.started = 'ok', time.monotonic()
        # Show where it is stuck, instead of only being killed later
        faulthandler.dump_traceback_later(HUNG, exit=True,
                                          file=self.channel)
        super().startTest(test)

    def stopTest(self, test):
        super().stopTest(test)
        faulthandler.cancel_dump_traceback_later()
        self.tell(self.status, test, time.monotonic() - self.started)
        self.status = None

    def tell(self, status, test, seconds=0.0):
        # Not test.id(): a test may have an attribute of that name
        name = (unittest.TestCase.id(test)
                if isinstance(test, unittest.TestCase) else test.id())
        self.channel.write('\n%s%s %.1f %s\n' % (MARK, status, seconds,
                                                 name))
        self.channel.flush()

    def mark(self, status, test):
        if self.status is None:  # setUpClass and the like: no start or stop
            self.tell(status, test)
        elif self.status in ('ok', 'skip'):
            self.status = status

    def addError(self, test, err):
        super().addError(test, err)
        self.mark('ERROR', test)

    def addFailure(self, test, err):
        super().addFailure(test, err)
        self.mark('FAIL', test)

    def addSkip(self, test, reason):
        super().addSkip(test, reason)
        self.mark('skip', test)

    def addUnexpectedSuccess(self, test):
        super().addUnexpectedSuccess(test)
        self.mark('FAIL', test)

    def addSubTest(self, test, subtest, err):
        super().addSubTest(test, subtest, err)
        if err:
            self.mark('FAIL', test)


def child(job):
    """Run the tests of one job in this process."""
    del sys.argv[1:]  # Gtk reads it
    # A copy of stdout: tests replace sys.stdout
    Reporter.channel = os.fdopen(os.dup(1), 'w')
    suite = unittest.defaultTestLoader.loadTestsFromNames(job)
    runner = unittest.TextTestRunner(resultclass=Reporter, warnings='default')
    with Reporter.channel:
        return 0 if runner.run(suite).wasSuccessful() else 1


class Progress:
    """Prints the results of all processes, one test per line."""

    def __init__(self, total, numbers):
        self.total, self.done, self.numbers = total, 0, numbers
        self.lock = threading.Lock()

    def show(self, line):
        status, seconds, name = line.split(' ', 2)
        with self.lock:
            self.done += 1
            label = '%-5s' % status
            if sys.stdout.isatty() and not os.environ.get('NO_COLOR'):
                label = '\033[%sm%s\033[0m' % (COLORS.get(status, '0'), label)
            took = ' (%ss)' % seconds if float(seconds) >= 1 else ''
            width = len(str(self.total))
            number = self.numbers.get(name)  # none for a setUpClass error
            print('[%*d/%d] %-*s %s %s%s' % (
                width, self.done, self.total, width + 1,
                '#%d' % number if number else '', label, name, took),
                flush=True)


RUNNING = set()  # the process group of each job that is going on


def end_group(group):
    """Kill what a job started and did not stop: an sshd, ssh, Terminator."""
    try:
        os.killpg(group, signal.SIGKILL)
    except (ProcessLookupError, PermissionError):
        pass  # all of it ended already


def stop_all():
    for group in list(RUNNING):
        end_group(group)


def watch(process):
    # A test that is killed cleans nothing up, and what it leaves behind
    # may hold the output open
    process.wait()
    end_group(process.pid)
    RUNNING.discard(process.pid)


def run(job, progress):
    process = subprocess.Popen(
        [sys.executable, '-B', os.path.abspath(__file__), '--child', *job],
        cwd=HERE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        text=True, errors='replace', start_new_session=True)
    RUNNING.add(process.pid)
    watcher = threading.Thread(target=watch, args=(process,))
    watcher.start()
    timer = threading.Timer(300, end_group, (process.pid,))
    timer.start()
    rest = []
    for line in process.stdout:
        before, mark, result = line.rstrip('\n').partition(MARK)
        if mark:
            progress.show(result)
        if before:
            rest.append(before + '\n')
    code = process.wait()
    watcher.join()
    timer.cancel()
    output = ''.join(rest)
    if code < 0:
        output += '\nkilled by signal %d (timed out?)' % -code
    ran = re.search(r'^Ran (\d+) tests?', output, re.M)
    skipped = re.search(r'skipped=(\d+)', output)
    return (job, code, int(ran.group(1)) if ran else 0,
            int(skipped.group(1)) if skipped else 0, output)


def session_type(environment=None):
    """'x11' or 'wayland', by what the tests were started from."""
    environment = os.environ if environment is None else environment
    chosen = environment.get(SESSION)  # with_terminator.py hides the display
    if chosen in ('x11', 'wayland'):
        return chosen
    declared = environment.get('XDG_SESSION_TYPE')
    if environment.get('WAYLAND_DISPLAY') or declared == 'wayland':
        return 'wayland'  # even with DISPLAY, which is then Xwayland
    if environment.get('DISPLAY') or declared == 'x11':
        return 'x11'
    return 'wayland'  # no graphical session: the usual headless one


def headless_command(x11, which=shutil.which):
    """The compositor or X server that the tests run inside, or None."""
    if not which('dbus-run-session'):
        return None
    xvfb = which('xvfb-run') and which('Xvfb')
    if x11 and xvfb or not which('mutter') and xvfb:
        return ['dbus-run-session', '--', 'xvfb-run', '-a', '-s',
                '-screen 0 1600x900x24']
    if not which('mutter'):
        return None
    # Mutter starts Xwayland for X11 programs unless told not to
    return ['dbus-run-session', '--', 'mutter', '--headless', '--wayland',
            *([] if x11 else ['--no-x11']),
            '--virtual-monitor', '1600x900', '--']


def headless(args):
    command = headless_command(args.x11)
    if not command:
        sys.exit('--headless needs dbus-run-session and mutter or xvfb-run')
    print('%s session detected: testing on %s' % (
        'X.org' if os.environ[SESSION] == 'x11' else 'Wayland',
        'X11' if args.x11 or 'xvfb-run' in command else 'Wayland'),
        flush=True)
    # Never fall back to the screen of the user
    for name in ('DISPLAY', 'WAYLAND_DISPLAY'):
        os.environ.pop(name, None)
    if 'xvfb-run' in command:  # X.org only: no Wayland in there
        os.environ['GDK_BACKEND'] = 'x11'
    again = [sys.executable, os.path.abspath(__file__), '-j', str(args.jobs)]
    again += ['--x11'] if 'xvfb-run' in command or args.x11 else []
    again += [] if args.test is None else ['--test', str(args.test)]
    os.execvp(command[0], command + again)


def require_x11():
    """Stop if there is no X server: the interface tests would be skipped."""
    check = ('import gi; gi.require_version("Gdk", "3.0"); '
             'from gi.repository import Gdk; d = Gdk.Display.get_default(); '
             'print(type(d).__name__, d.get_name() if d else "")')
    found = subprocess.run([sys.executable, '-c', check],
                           capture_output=True, text=True).stdout.split()
    if not found or not found[0].startswith('X11'):
        sys.exit('--x11: no X display available')
    print('X11 display %s' % found[1], flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    parser.add_argument('--integration', action='store_true')
    parser.add_argument('--headless', action='store_true',
                        help='run without windows on the screen, inside '
                             'mutter or Xvfb')
    parser.add_argument('--x11', action='store_true',
                        help='force X11 in a Wayland session (automatic under '
                             'X.org)')
    parser.add_argument('-j', '--jobs', type=int,
                        default=cores(),
                        help='processes at a time (default: one per core)')
    parser.add_argument('-t', '--test', type=int, metavar='NUMBER',
                        help='run only the test with this number')
    parser.add_argument('-l', '--list', action='store_true',
                        help='print the tests and their numbers')
    parser.add_argument('--child', nargs='+', help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.jobs < 1:
        parser.error('--jobs must be at least 1')
    if args.child:
        try:
            return child(args.child)
        except BaseException:  # the tests replace sys.excepthook
            traceback.print_exc()
            return 1
    if args.integration:
        os.environ['SSH_SIDEBAR_INTEGRATION'] = '1'
    found = numbered()
    if args.list:
        for number, name in enumerate(found, 1):
            print('#%-4d %s' % (number, name))
        return 0
    if args.test is not None:
        if not 1 <= args.test <= len(found):
            sys.exit('there is no test %d: they go from 1 to %d' % (
                args.test, len(found)))
        if found[args.test - 1].startswith(SLOW + '.'):  # asked for by number
            os.environ['SSH_SIDEBAR_INTEGRATION'] = '1'
    session = session_type()
    os.environ[SESSION] = session  # --headless removes the display
    if session == 'x11':
        args.x11 = True
    if args.x11:
        os.environ['GDK_BACKEND'] = 'x11'
    if args.headless:
        headless(args)  # does not return
    if args.x11:
        require_x11()

    started = time.monotonic()
    total = skipped = 0
    failed = []
    numbers = {name: number for number, name in enumerate(found, 1)}
    if args.test is None:
        chosen, expected = jobs(found), len(found)
    else:
        chosen, expected = [[found[args.test - 1]]], 1
    progress = Progress(expected, numbers)
    # The jobs have sessions of their own: a signal to this process, Ctrl+C
    # included, does not reach them
    for number in (signal.SIGTERM, signal.SIGHUP):
        signal.signal(number, lambda number, frame: sys.exit(128 + number))
    with concurrent.futures.ThreadPoolExecutor(args.jobs) as pool:
        try:
            running = [pool.submit(run, job, progress) for job in chosen]
            for finished in concurrent.futures.as_completed(running):
                job, code, ran, skip, output = finished.result()
                total += ran
                skipped += skip
                if code or not ran:
                    failed.append(title(job))
                    with progress.lock:
                        print('=' * 70, '\nFAILED:', title(job),
                              '\n' + output[-4000:], flush=True)
        except BaseException:
            pool.shutdown(wait=False, cancel_futures=True)
            stop_all()
            raise
    print('Ran %d tests in %.1fs with %d processes; skipped=%d' % (
        total, time.monotonic() - started, args.jobs, skipped))
    print('FAILED: ' + ', '.join(failed) if failed else 'OK')
    return 1 if failed else 0


if __name__ == '__main__':
    sys.exit(main())
