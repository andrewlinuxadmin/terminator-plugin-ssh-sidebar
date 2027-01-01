"""Sessions file checks and the update windows."""

import os
import unittest
from unittest import mock

import helpers
from helpers import GtkTestCase, pump, walk
from ssh_sidebar_lib import settings, store

if helpers.has_display():
    from gi.repository import Gtk

    from ssh_sidebar_lib.ui import sidebar
    from ssh_sidebar_lib import install, update
    from ssh_sidebar_lib.ui import update_ui, watcher


@helpers.needs_display
class WatcherTest(GtkTestCase):
    def setUp(self):
        super().setUp()
        self.file = os.path.join(self.folder, 's.json')
        self.changed = mock.Mock()
        self.watch = watcher.FileWatcher(self.file, self.changed)
        self.addCleanup(self.watch.stop)

    def test_calls_only_when_the_file_changes(self):
        self.watch.check()
        self.changed.assert_not_called()
        for expected, action in (
                (1, lambda: store.save(self.file, [])),
                (2, lambda: store.save(self.file, [self.session()])),
                (3, lambda: os.unlink(self.file))):
            action()
            self.watch.check()
            self.watch.check()
            self.assertEqual(self.changed.call_count, expected)

    def test_timer_runs_at_the_interval(self):
        self.watch.set_interval(1)
        store.save(self.file, [])
        pump(2200)
        self.changed.assert_called_once_with()

    def test_zero_turns_it_off(self):
        self.watch.set_interval(1)
        self.watch.set_interval(0)
        store.save(self.file, [])
        pump(1500)
        self.changed.assert_not_called()


@helpers.needs_display
class PluginSettingsTest(GtkTestCase):
    def setUp(self):
        super().setUp()
        self.patch(sidebar, 'get_config_dir', return_value=self.folder)
        self.patch(sidebar, '_watcher', new=None)
        self.patch(sidebar, '_update_checked', new=False)
        self.addCleanup(sidebar._stop_watching)
        self.timer = self.patch(sidebar.GLib, 'timeout_add_seconds',
                                return_value=None)

    def test_the_interval_follows_the_setting(self):
        sidebar._watch_sessions()
        self.assertEqual(sidebar._watcher.interval, 5)
        sidebar._save_setting('refresh_interval', 0)
        self.assertEqual(sidebar._watcher.interval, 0)

    def test_invalid_intervals_use_the_default(self):
        for value in (-1, 10 ** 9, True, '3'):
            settings.save(self.folder, refresh_interval=value)
            self.assertEqual(
                settings.load(self.folder)['refresh_interval'], 5)

    def test_updates_are_checked_once(self):
        sidebar._check_updates_once()
        sidebar._check_updates_once()
        self.timer.assert_called_once()

    def test_updates_can_be_turned_off(self):
        settings.save(self.folder, check_updates=False)
        sidebar._check_updates_once()
        self.timer.assert_not_called()


@helpers.needs_display
class UpdateWindowsTest(GtkTestCase):
    def setUp(self):
        super().setUp()
        self.shown = []
        real = update_ui._show

        def show(*args, **kwargs):
            dialog = real(*args, **kwargs)
            self.shown.append(dialog)
            self.addCleanup(dialog.destroy)
            return dialog

        self.patch(update_ui, '_show', new=show)
        self.install = self.patch(install, 'install')
        self.reload = mock.Mock()

    def title(self):
        return self.shown[-1].get_property('text')

    def report(self, tag=None, error=None, manual=False):
        update_ui.report(None, tag, error, manual, self.reload)

    def answer(self, response):
        self.shown[-1].response(response)
        pump(300)

    def test_automatic_check_is_quiet_without_news(self):
        self.report('v0.1')
        self.report(None)
        self.report(error=OSError('offline'))
        self.assertEqual(self.shown, [])

    def test_manual_check_always_answers(self):
        self.report(None, manual=True)
        self.assertEqual(self.title(), 'No new version')
        self.report(error=OSError('offline'), manual=True)
        self.assertEqual(self.title(), 'Could not check for updates')

    def test_accepting_installs_and_reloads(self):
        self.report('v9.0.0')
        links = [w for w in walk(self.shown[0])
                 if isinstance(w, Gtk.LinkButton)]
        self.assertEqual(links[0].get_uri(), update.release_url('v9.0.0'))
        self.answer(update_ui.UPDATE)
        self.install.assert_called_once_with('v9.0.0')
        self.reload.assert_called_once_with()
        self.assertEqual(self.title(), 'Updated to version 9.0.0')

    def test_declining_changes_nothing(self):
        self.report('v9.0.0')
        self.answer(Gtk.ResponseType.CLOSE)
        self.install.assert_not_called()
        self.reload.assert_not_called()

    def test_failed_installation_does_not_reload(self):
        self.install.side_effect = install.UpdateError('broken download')
        self.report('v9.0.0')
        self.answer(update_ui.UPDATE)
        self.reload.assert_not_called()
        self.assertEqual(self.title(), 'Could not update')

    def test_check_asks_in_the_background(self):
        with mock.patch.object(update, 'latest_tag', return_value=None):
            update_ui.check(None, manual=True).join(5)
        pump(200)
        self.assertEqual(self.title(), 'No new version')


if __name__ == '__main__':
    unittest.main()
