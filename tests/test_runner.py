import unittest

import helpers
import run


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


if __name__ == '__main__':
    unittest.main()
