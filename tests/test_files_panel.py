"""The "Files" tab, on the files of an unprivileged sshd."""

import importlib.util
import os
import shutil
import tarfile
import tempfile
import threading
import time
import unittest
from unittest import mock

import helpers
import sshd
from ssh_sidebar_lib import busy, fileops, link, pipes, private, remote, shellfs

if helpers.has_display():
    from gi.repository import Gio, GLib, Gtk
    from ssh_sidebar_lib.ui import (editor, files_dialogs, files_edit,
                                    files_jobs, files_panel)


def put(path, data=b'x'):
    with open(path, 'wb') as handle:
        handle.write(data)


def get(path):
    with open(path, 'rb') as handle:
        return handle.read()


class Terminal:
    def __init__(self, links):
        self._ssh_links = links
        self.uri = None
        self.vte = mock.Mock()
        self.vte.get_current_directory_uri.side_effect = lambda: self.uri


def wait(done, seconds=15):
    end = time.monotonic() + seconds
    while not done():
        if time.monotonic() > end:
            raise AssertionError('timed out')
        helpers.pump(10)


@helpers.needs_display
class Dialogs(helpers.GtkTestCase):
    def test_the_answer_that_changes_nothing_is_the_default(self):
        seen = []

        def run(dialog):
            seen.append(dialog.get_widget_for_response(
                Gtk.ResponseType.CANCEL).has_default())
            return Gtk.ResponseType.CANCEL

        self.patch(Gtk.MessageDialog, 'run', run)
        window = self.window()
        self.assertEqual(files_dialogs.ask(window, 't', 'd', (('go', 1),)),
                         Gtk.ResponseType.CANCEL)
        self.assertEqual(len(seen), 1)

    def test_permissions_boxes_and_number_agree(self):
        dialog = files_dialogs.Permissions(self.window(), 'a', 0o644)
        self.addCleanup(dialog.dialog.destroy)
        dialog.checks[0o100].set_active(True)
        self.assertEqual(dialog.entry.get_text(), '744')
        dialog.entry.set_text('4600')
        self.assertFalse(dialog.checks[0o040].get_active())
        self.assertEqual(dialog.read(), 0o4600)
        for text in ('', '8', '99999', 'abc'):
            dialog.entry.set_text(text)
            self.assertIsNone(dialog.read(), text)

    def test_names_are_shown_without_hiding_anything(self):
        text = files_dialogs.listing(['a‮b'] + ['x'] * 20)
        self.assertTrue(text.startswith('a\\u202eb\n'))
        self.assertTrue(text.endswith('(+11)'))

    def test_only_files_of_this_computer_are_dropped(self):
        self.assertEqual(files_panel.local_paths([
            'file:///tmp/a%20b', 'file://elsewhere/etc/x',
            'http://example.com/', 'junk']), ['/tmp/a b'])


@helpers.needs_display
@unittest.skipUnless(sshd.AVAILABLE, 'needs sshd and sftp-server')
class Panel(helpers.GtkTestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = sshd.Server()
        cls.sockets = tempfile.mkdtemp(prefix='s-', dir='/tmp')
        cls.link = {'control': os.path.join(cls.sockets, 'c'),
                    'token': 'ab' * 8, 'follow': True}
        cls.server.master(cls.link['control'])

    @classmethod
    def tearDownClass(cls):
        cls.server.close()
        shutil.rmtree(cls.sockets)

    def setUp(self):
        super().setUp()
        runtime = os.path.join(self.folder, 'run')
        os.mkdir(runtime, 0o700)
        patcher = mock.patch.dict(os.environ, XDG_RUNTIME_DIR=runtime)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.there = tempfile.mkdtemp(dir=self.server.home)
        os.mkdir(os.path.join(self.there, 'sub'))
        put(os.path.join(self.there, 'sub', 'inner'))
        put(os.path.join(self.there, 'note.txt'), b'old\n')
        put(os.path.join(self.there, '.hidden'))
        self.here = os.path.join(self.folder, 'here')
        os.mkdir(self.here)

        self.errors = self.patch(files_panel, 'show_error')
        self.ask = self.patch(files_dialogs, 'ask')
        self.diff = self.patch(editor, 'show_diff')
        self.prompt = self.patch(files_dialogs, 'prompt')
        self.editor = self.patch(files_edit, 'open_editor')
        self.edit_errors = self.patch(files_edit, 'show_error')

        self.terminal = Terminal([dict(self.link, folder=self.there)])
        window = self.window()
        self.panel = files_panel.FilesPanel(window)
        self.panel._current_terminal = lambda: (self.panel.pinned
                                                or self.terminal)
        window.add(self.panel)
        window.show_all()
        self.addCleanup(GLib.source_remove, self.panel.timer)
        self.panel.look()
        wait(lambda: self.panel.folder == self.there)

    def shown(self):
        return [row[files_panel.SHOWN] for row in self.panel.store]

    def select(self, *names):
        self.panel.selection.unselect_all()
        for row in self.panel.store:
            if row[files_panel.SHOWN] in names:
                self.panel.selection.select_iter(row.iter)
        self.assertEqual(len(self.panel.selected()), len(names))

    def idle(self):
        wait(lambda: not self.panel.jobs.busy())
        helpers.pump(50)

    def there_path(self, *parts):
        return os.path.join(self.there, *parts)

    def test_folders_come_first_and_hidden_files_on_request(self):
        self.assertEqual(self.shown(), ['sub', 'note.txt'])
        self.panel.hidden_button.set_active(True)
        self.assertIn('.hidden', self.shown())

    def test_a_folder_expands_in_place_and_opens(self):
        row = self.panel.store.get_path(self.panel.store.get_iter_first())
        self.panel.tree.expand_row(row, False)
        top = self.panel.store.get_iter(row)
        wait(lambda: self.panel.store[self.panel.store.iter_children(top)]
             [files_panel.SHOWN] == 'inner')
        self.panel.tree.row_activated(row, self.panel.tree.get_column(0))
        wait(lambda: self.panel.folder == self.there_path('sub'))
        self.panel.up()
        wait(lambda: self.panel.folder == self.there)
        self.panel.path.set_text('sub')
        self.panel.path.activate()
        wait(lambda: self.panel.folder == self.there_path('sub'))

    def test_a_folder_that_cannot_be_listed_says_so(self):
        self.panel.path.set_text('missing')
        self.panel.path.activate()
        wait(lambda: self.panel.notice.get_visible())
        self.assertIn('missing', self.panel.notice.get_text())
        self.errors.assert_not_called()  # said in the panel, not in a dialog
        self.assertEqual(self.panel.folder, self.there)

    def test_follow_keeps_the_terminal_and_its_folder(self):
        self.panel.follow_button.set_active(True)
        self.assertIs(self.panel.pinned, self.terminal)
        self.assertTrue(self.panel.note.get_visible())  # reported nothing yet
        self.terminal.uri = 'file://%s.ssh_sidebar%s' % (
            self.link['token'], self.there_path('sub'))
        self.panel.look()
        wait(lambda: self.panel.folder == self.there_path('sub'))
        self.assertFalse(self.panel.note.get_visible())
        self.terminal.uri = 'file:///tmp'  # the local shell
        self.panel.look()
        helpers.pump(50)
        self.assertEqual(self.panel.folder, self.there_path('sub'))

    def test_without_a_connection_or_turned_off_it_says_why(self):
        for links, message in (([], 'files_connect'),
                               ([{'off': True}], 'files_off'),
                               ([{'control': self.sockets + '/none'}],
                                'files_connect')):
            self.terminal._ssh_links = links
            self.panel.look()
            self.assertEqual(self.panel.message.get_name(), message)
            self.assertIsNone(self.panel.link)

    def test_download_asks_before_replacing(self):
        put(os.path.join(self.here, 'note.txt'), b'mine')
        self.panel._choose = lambda *_a, **_k: [self.here]
        self.select('note.txt', 'sub')
        self.ask.return_value = Gtk.ResponseType.CANCEL
        self.panel.download()
        self.idle()
        self.assertEqual(os.listdir(self.here), ['note.txt'])
        self.ask.return_value = files_panel.REPLACE
        self.panel.download()
        self.idle()
        self.assertEqual(get(os.path.join(self.here, 'note.txt')), b'old\n')
        self.assertTrue(os.path.exists(os.path.join(self.here, 'sub/inner')))

    def test_a_tar_gz_takes_what_is_selected_in_several_folders(self):
        output = os.path.join(self.here, 'o.tar.gz')
        self.panel._choose = lambda *_a, **_k: [output]
        chosen = [(self.there_path(*parts), None) for parts in
                  (('note.txt',), ('sub', 'inner'))]
        self.panel.selected = lambda: chosen
        self.panel.download_targz()
        self.idle()
        with tarfile.open(output) as archive:
            self.assertCountEqual(archive.getnames(),
                                  ['note.txt', 'sub/inner'])

    def test_errors_are_said_after_the_sidebar_was_rebuilt(self):
        release = threading.Event()
        self.addCleanup(release.set)

        def work(_channel, job):
            release.wait(10)
            job.skip('link', 'x')

        def fails(_channel):
            release.wait(10)
            raise OSError('lost here')

        self.panel._queue('t', 'download', self.panel.link, work)
        self.panel._now('delete', self.panel.link, fails)
        pages = self.panel.pages
        self.panel.remove(pages)  # as destroying the sidebar does
        release.set()
        wait(lambda: not self.panel.jobs.busy())
        self.assertEqual(self.errors.call_count, 2)
        self.panel.add(pages)

    def test_what_another_load_of_the_plugin_cancels_is_not_an_error(self):
        spec = importlib.util.spec_from_file_location('before', pipes.__file__)
        before = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(before)
        self.assertIsNot(before.Cancelled, pipes.Cancelled)

        def work(_channel):
            raise before.Cancelled()

        self.panel._now('delete', self.panel.link, work)
        self.idle()
        self.errors.assert_not_called()

    def test_one_folder_is_listed_at_a_time(self):
        release, running = threading.Event(), []
        self.addCleanup(release.set)
        listing = remote.Remote.list

        def slow(channel, path):
            running.append(path)
            release.wait(10)
            return listing(channel, path)

        with mock.patch.object(remote.Remote, 'list', slow):
            self.panel.load(self.there)
            wait(lambda: running)
            first = self.panel.listing
            self.panel.load(self.there_path('sub'))
            self.panel.load(self.there_path('sub'))
            self.assertTrue(first.is_set())
            helpers.pump(200)
            self.assertEqual(len(running), 1)
            release.set()
            wait(lambda: self.panel.folder == self.there_path('sub'))
        self.assertEqual(len(running), 2)
        self.errors.assert_not_called()

    def test_dropped_files_are_confirmed_before_the_upload(self):
        put(os.path.join(self.here, 'up'), b'up')
        paths = [os.path.join(self.here, 'up')]
        self.ask.return_value = Gtk.ResponseType.CANCEL
        self.panel.dropped_files(paths, self.there, self.panel.link)
        self.idle()
        self.assertFalse(os.path.exists(self.there_path('up')))
        detail = self.ask.call_args[0][2]
        self.assertIn(paths[0], detail)
        self.assertIn(self.there, detail)
        self.ask.return_value = 1
        self.panel.dropped_files(paths, self.there, self.panel.link)
        self.idle()
        self.assertEqual(get(self.there_path('up')), b'up')

    def test_an_external_save_through_a_link_asks_if_it_moved(self):
        os.rename(self.there_path('note.txt'), self.there_path('real'))
        os.symlink('real', self.there_path('note.txt'))
        put(self.there_path('other'), b'old\n')
        self.panel.edits.edit(self.panel.link, self.there_path('note.txt'),
                              self.fail)
        wait(lambda: self.editor.called)
        local = self.editor.call_args[0][0]
        os.remove(self.there_path('note.txt'))
        os.symlink('other', self.there_path('note.txt'))
        self.ask.return_value = Gtk.ResponseType.CANCEL
        self.save(local, b'mine\n')
        self.assertIn(self.there_path('other'), self.ask.call_args[0][2])
        self.assertEqual(get(self.there_path('other')), b'old\n')
        self.ask.return_value = files_edit.SEND
        self.save(local, b'mine again\n')
        self.assertEqual(get(self.there_path('other')), b'mine again\n')
        self.assertEqual(get(self.there_path('real')), b'old\n')

    def test_download_as_tar_gz(self):
        output = os.path.join(self.here, 'o.tar.gz')
        self.panel._choose = lambda *_a, **_k: [output]
        self.select('sub')
        self.panel.download_targz()
        self.idle()
        self.assertTrue(get(output).startswith(b'\x1f\x8b'))

    def test_upload_goes_into_the_selected_folder(self):
        put(os.path.join(self.here, 'up'), b'up')
        self.panel._choose = lambda *_a, **_k: [os.path.join(self.here, 'up')]
        self.select('sub')
        self.panel.upload_files()
        self.idle()
        self.assertEqual(get(self.there_path('sub', 'up')), b'up')
        self.errors.assert_not_called()

    def test_new_folder_rename_move_permissions_and_delete(self):
        self.prompt.return_value = 'made'
        self.panel.new_folder()
        wait(lambda: 'made' in self.shown())
        self.prompt.return_value = '../escape'
        self.panel.new_folder()
        self.assertEqual(self.errors.call_count, 1)
        self.select('note.txt')
        self.prompt.return_value = 'renamed'
        self.panel.rename()
        wait(lambda: 'renamed' in self.shown())
        self.select('renamed')
        self.prompt.return_value = 'made'
        self.panel.move_to()
        self.idle()
        self.assertEqual(os.listdir(self.there_path('made')), ['renamed'])
        wait(lambda: 'renamed' not in self.shown())
        self.select('made')
        with mock.patch.object(files_dialogs, 'Permissions') as window:
            window.return_value.run.return_value = 0o700, 0o7777, False, False
            self.panel.permissions()
            self.idle()
        self.assertEqual(os.stat(self.there_path('made')).st_mode & 0o7777,
                         0o700)
        wait(lambda: 'made' in self.shown())
        self.select('made')
        self.ask.return_value = Gtk.ResponseType.CANCEL
        self.panel.delete()
        self.idle()
        self.assertTrue(os.path.exists(self.there_path('made')))
        self.ask.return_value = files_panel.REPLACE
        self.panel.delete()
        self.idle()
        self.assertFalse(os.path.exists(self.there_path('made')))

    def test_one_mode_for_files_and_folders_is_warned_about(self):
        with mock.patch.object(files_dialogs, 'Permissions') as window:
            window.return_value.run.return_value = None
            self.select('note.txt', 'sub')
            self.panel.permissions()
            self.idle()
            self.assertIn('same permissions', window.call_args[0][3])
            self.select('note.txt')
            self.panel.permissions()
            self.idle()
            self.assertEqual(window.call_args[0][3], '')

    def test_permissions_that_differ_change_only_what_was_set(self):
        put(self.there_path('a'), b'')
        put(self.there_path('b'), b'')
        os.chmod(self.there_path('a'), 0o640)
        os.chmod(self.there_path('b'), 0o604)
        self.panel.reload()
        wait(lambda: 'b' in self.shown())
        self.select('a', 'b')
        seen = []

        def run(dialog):
            seen.append((dialog.checks[0o040].get_inconsistent(),
                         dialog.entry.get_text()))
            dialog.checks[0o100].set_active(True)
            value, mask = dialog.mode, 0o7777 & ~dialog.mixed
            dialog.dialog.destroy()
            return value, mask, False, False

        with mock.patch.object(files_dialogs.Permissions, 'run', run):
            self.panel.permissions()
            self.idle()
        self.assertEqual(seen, [(True, '')])
        modes = [os.stat(self.there_path(n)).st_mode & 0o777 for n in 'ab']
        self.assertEqual(modes, [0o740, 0o704])

    def test_a_folder_that_fails_leaves_the_path_of_the_one_shown(self):
        self.panel.path.set_text('missing')
        self.panel.path.activate()
        wait(lambda: self.panel.notice.get_visible())
        self.assertEqual(self.panel.path.get_text(), self.there)
        self.assertIn('missing', self.panel.notice.get_text())

    def test_a_connection_that_ended_is_named_and_can_be_made_again(self):
        control = self.sockets + '/none'
        ended = dict(self.link, control=control, name='web1', session='id-1')
        ended.pop('seen', None)
        self.terminal._ssh_links = [ended]
        self.panel.look()  # never shown: nothing ended
        self.assertEqual(self.panel.message.get_name(), 'files_connect')
        ended['seen'] = True
        session = self.session(id='id-1', name='web1')
        connect = self.patch(files_panel.connect, 'connect')
        self.patch(files_panel.store, 'find', return_value=session)
        self.panel.look()
        self.assertIn('web1 ended', self.panel.message.get_text())
        self.assertTrue(self.panel.reconnect_button.get_visible())
        self.panel.reconnect_button.clicked()
        connect.assert_called_once_with(self.panel.window, session, 'here',
                                        terminal=self.terminal)
        with mock.patch.object(busy, 'command_line',
                               return_value=['ssh', 'typed.example.com']):
            self.panel.look()
        self.assertEqual(self.panel.message.get_name(), 'files_connect')
        self.assertFalse(self.panel.reconnect_button.get_visible())

    def test_the_pin_goes_with_its_connection_and_focus_is_followed(self):
        other = Terminal([dict(self.link, folder=self.there)])
        focus = [self.terminal]
        self.panel._current_terminal = lambda: self.panel.pinned or focus[0]
        pinned = self.terminal._ssh_links[-1]
        for elsewhere in (other, self.terminal):
            with self.subTest(focused=elsewhere is other):
                self.terminal._ssh_links = [pinned]
                focus[0] = self.terminal
                self.panel.look()
                self.panel.follow_button.set_active(True)
                self.assertIs(self.panel.pinned, self.terminal)
                focus[0] = elsewhere
                self.terminal._ssh_links = [dict(
                    pinned, control=self.sockets + '/none', name='web1',
                    seen=True)]
                self.panel.look()
                self.assertIsNone(self.panel.pinned)
                self.assertFalse(self.panel.follow_button.get_active())
                if elsewhere is other:
                    self.assertIs(self.panel.terminal, other)
                    self.assertEqual(
                        self.panel.pages.get_visible_child_name(), 'browser')
                else:
                    self.assertEqual(self.panel.message.get_name(),
                                     'files_ended')
                    focus[0] = other
                    self.panel.look()
                    self.assertIs(self.panel.terminal, other)

    def test_a_pinned_panel_says_so(self):
        self.assertFalse(self.panel.pin.get_visible())
        self.panel.follow_button.set_active(True)
        self.assertTrue(self.panel.pin.get_visible())
        self.assertIn('Pinned to', self.panel.pin.get_text())
        self.assertNotIn('following', self.panel.pin.get_text())
        self.terminal.uri = 'file://%s.ssh_sidebar%s' % (
            self.link['token'], self.there)
        self.panel.look()
        self.assertIn('following cd', self.panel.pin.get_text())
        self.panel.follow_button.set_active(False)
        self.assertFalse(self.panel.pin.get_visible())

    def test_a_tar_gz_made_by_the_server_is_said_to_be(self):
        target = os.path.join(self.here, 'sub.tar.gz')
        self.patch(self.panel, '_choose', return_value=[target])
        self.select('sub')
        self.panel.download_targz()
        self.idle()
        self.assertIn('server made', self.panel.notice.get_text())
        # Without tar there it is made here, and there is nothing to warn of
        start = shellfs.start
        self.patch(shellfs, 'start', lambda found, script, cancel: start(
            found, script.replace('command -v tar', 'command -v no-such-tar'),
            cancel))
        os.unlink(target)
        self.panel.download_targz()
        self.idle()
        self.assertNotIn('server made', self.panel.notice.get_text())
        self.assertIn(target, self.panel.notice.get_text())
        with tarfile.open(target) as archive:
            self.assertEqual(archive.extractfile('sub/inner').read(), b'x')

    def test_a_cancelled_delete_says_the_server_may_go_on(self):
        def cancelled(channel, job):
            raise pipes.Cancelled()

        self.panel._queue('Deleting', 'delete', self.panel.link, cancelled)
        self.idle()
        self.assertIn('still be removing', self.panel.notice.get_text())
        # Over SFTP alone nothing goes on after the cancel
        self.panel._queue('Deleting', 'delete',
                          dict(self.panel.link, noshell=True), cancelled)
        self.idle()
        self.assertEqual(self.panel.notice.get_text(), '')

    def test_a_reload_keeps_the_selection_and_the_open_folders(self):
        first = self.panel.store.get_path(self.panel.store.get_iter_first())
        self.panel.tree.expand_row(first, False)
        self.select('note.txt')
        put(self.there_path('new'))
        self.panel.reload()
        wait(lambda: 'new' in self.shown())
        self.assertEqual([p for p, _e in self.panel.selected()],
                         [self.there_path('note.txt')])
        self.assertTrue(self.panel.tree.row_expanded(first))

    def test_dragged_rows_are_moved_after_asking(self):
        self.ask.return_value = files_panel.REPLACE
        self.panel.dropped([self.there_path('note.txt')],
                           self.there_path('sub'), self.panel.link)
        self.idle()
        self.assertTrue(os.path.exists(self.there_path('sub', 'note.txt')))

    def test_every_menu_entry_has_an_icon_and_action(self):
        for names in ((), ('sub',), ('note.txt',), ('sub', 'note.txt')):
            self.select(*names)
            menu = self.panel.menu()
            self.assertTrue(menu.get_children())
            menu.destroy()

    def edit(self):
        self.select('note.txt')
        self.panel.edit(*self.panel.selected()[0], how='external')
        wait(lambda: self.editor.called)
        local = self.editor.call_args[0][0]
        self.assertEqual(get(local), b'old\n')
        self.assertEqual(os.stat(local).st_mode & 0o777, 0o600)
        self.assertTrue(local.startswith(
            os.path.join(tempfile.gettempdir(), files_edit.PREFIX)))
        self.assertEqual(os.stat(os.path.dirname(local)).st_mode & 0o777,
                         0o700)
        return local

    def save(self, local, data):
        """As an editor does: write beside the file and rename over it."""
        put(local + '.new', data)
        os.replace(local + '.new', local)
        self.panel.edits.check()  # sees it
        self.panel.edits.check()  # it rested: takes it
        wait(lambda: not self.panel.edits.asking)
        self.idle()

    def test_each_save_goes_to_the_server(self):
        local = self.edit()
        for data in (b'new\n', b'newer\n'):
            self.save(local, data)
            self.assertEqual(get(self.there_path('note.txt')), data)
        self.ask.assert_not_called()
        self.assertIn('note.txt', self.panel.notice.get_text())
        self.assertFalse(self.panel.edits.unsent())
        self.panel.edits.close()
        self.assertFalse(os.path.exists(os.path.dirname(local)))

    def test_the_same_name_in_two_places_never_mixes(self):
        other = sshd.Server()
        self.addCleanup(other.close)
        control = os.path.join(self.folder, 'run', 'o')
        other.master(control)
        second = dict(self.link, control=control, address='u@192.0.2.2')
        first = dict(self.link, address='u@192.0.2.1')
        paths = []
        for folder in ('a', 'b'):
            os.mkdir(self.there_path(folder))
            paths.append(self.there_path(folder, 'x.csv'))
            put(paths[-1], folder.encode())
        used = []
        replace = remote.Remote.replace

        def record(channel, path, *args):
            used.append((channel.link['control'], path))
            return replace(channel, path, *args)

        self.patch(remote.Remote, 'replace', record)
        edits = self.panel.edits
        wanted = [(first, paths[0]), (first, paths[1]), (second, paths[0])]
        for connection, path in wanted:
            edits.edit(connection, path, self.fail)
        wait(lambda: len(edits.files) == 3)
        copies = [f['local'] for f in edits.files]
        self.assertEqual(len(set(copies)), 3)
        copy = {(f['link']['address'], f['path']): f['local']
                for f in edits.files}  # in the order they arrived
        for found in edits.files:
            server, folder = found['link']['address'], found['path']
            self.assertTrue(found['local'].endswith(
                server + os.path.dirname(folder) + '/x.csv'), found['local'])
            parent = os.path.dirname(found['local'])
            while parent != self.folder:
                self.assertEqual(os.stat(parent).st_mode & 0o777, 0o700)
                parent = os.path.dirname(parent)
        # Asked again for one, its own copy is opened
        edits.edit(first, paths[1], self.fail)
        mine = copy[first['address'], paths[1]]
        self.assertEqual(self.editor.call_args[0][0], mine)
        self.save(copy[second['address'], paths[0]], b'second server')
        self.assertEqual(used, [(control, paths[0])])
        self.save(mine, b'folder b')
        self.assertEqual(used[-1], (self.link['control'], paths[1]))
        self.assertEqual(get(paths[1]), b'folder b')
        edits.close()
        self.assertFalse(any(os.path.exists(f) for f in copies))

    def test_a_new_connection_to_the_server_opens_the_same_copy(self):
        first = dict(self.link, identity='one')
        path = self.there_path('note.txt')
        self.panel.edits.edit(first, path, self.fail)
        wait(lambda: self.editor.called)
        again = dict(first, token='cd' * 8)
        self.editor.reset_mock()
        self.panel.edits.edit(again, path, self.fail)
        helpers.pump(100)
        self.assertEqual(len(self.panel.edits.files), 1)
        self.assertIs(self.panel.edits.files[0]['link'], again)
        self.editor.assert_called_once()

    def test_a_save_without_a_copy_is_asked_for(self):
        local = self.edit()
        with mock.patch.object(shellfs.Client, 'scratch', return_value=None):
            self.ask.return_value = Gtk.ResponseType.CANCEL
            self.save(local, b'new\n')
            self.assertEqual(get(self.there_path('note.txt')), b'old\n')
            self.assertTrue(self.panel.edits.unsent())
            self.ask.return_value = 1
            self.save(local, b'newer\n')
        self.assertEqual(get(self.there_path('note.txt')), b'newer\n')
        self.edit_errors.assert_not_called()

    def test_folders_of_a_copy_stay_inside_it(self):
        top = os.path.join(self.folder, 'top')
        os.mkdir(top)
        path = '/../a\x01b/' + 'n' * 300 + '/d' * 30 + '/f'
        made = files_edit.copy_folder(top, '../..', path)
        self.assertTrue(os.path.realpath(made).startswith(top + os.sep))
        parts = os.path.relpath(made, top).split(os.sep)
        self.assertLessEqual(len(parts), files_edit.PARTS + 1)
        self.assertTrue(all(len(p.encode()) <= 64 and p not in ('.', '..')
                            for p in parts), parts)

    def test_a_failed_upload_is_tried_again_with_the_same_text(self):
        local = self.edit()
        with mock.patch.object(remote.Remote, 'replace',
                               side_effect=OSError('disk full')):
            self.save(local, b'same\n')
        self.assertEqual(get(self.there_path('note.txt')), b'old\n')
        self.save(local, b'same\n')
        self.assertEqual(get(self.there_path('note.txt')), b'same\n')

    def test_a_file_grown_too_large_is_said_not_to_be_sent(self):
        local = self.edit()
        self.patch(files_edit, 'MAX_SIZE', 8)
        put(local, b'x' * 9)
        self.panel.edits.check()
        self.panel.edits.check()
        self.assertIn('Not sent', self.edit_errors.call_args[0][2])
        self.assertEqual(get(self.there_path('note.txt')), b'old\n')

    def test_a_recursive_change_of_owner_sends_what_was_changed(self):
        self.select('sub')
        self.ask.return_value = files_panel.REPLACE
        user = str(os.getuid())
        with mock.patch.object(files_dialogs, 'Owner') as form, \
                mock.patch.object(fileops, 'chown') as chown:
            def typed():
                found = form.call_args[0]
                return found[2], str(os.getgid() + 0) + '9', True

            form.return_value.run.side_effect = typed
            self.panel.owner()
            self.idle()
        self.assertEqual(chown.call_args[0][2], '', user)

    def test_a_file_that_is_not_there_returns_with_its_mode(self):
        os.chmod(self.there_path('note.txt'), 0o750)
        local = self.edit()
        os.unlink(self.there_path('note.txt'))
        self.diff.return_value = 1
        self.save(local, b'back\n')
        self.assertEqual(os.stat(self.there_path('note.txt')).st_mode & 0o777,
                         0o750)

    def test_the_server_version_can_be_fetched_beside_the_copy(self):
        local = self.edit()
        put(self.there_path('note.txt'), b'theirs\n')
        self.diff.return_value = files_edit.FETCH
        self.editor.reset_mock()
        self.save(local, b'mine\n')
        self.assertIn('-theirs', self.diff.call_args[0][3])
        other = self.editor.call_args[0][0]
        self.assertEqual(os.path.basename(other), 'server-note.txt')
        self.assertEqual(get(other), b'theirs\n')
        self.assertEqual(get(local), b'mine\n')
        self.assertEqual(get(self.there_path('note.txt')), b'theirs\n')

    def test_a_file_being_written_is_not_sent(self):
        local = self.edit()
        put(local, b'ha')
        self.panel.edits.check()
        put(local, b'half done\n')
        self.panel.edits.check()
        self.assertFalse(self.panel.edits.asking)
        self.assertEqual(get(self.there_path('note.txt')), b'old\n')

    def test_a_change_on_the_server_is_not_replaced_unasked(self):
        local = self.edit()
        put(self.there_path('note.txt'), b'theirs\n')
        self.diff.return_value = Gtk.ResponseType.CANCEL
        self.save(local, b'mine\n')
        self.assertTrue(self.diff.called)
        self.assertEqual(get(self.there_path('note.txt')), b'theirs\n')
        self.assertTrue(self.panel.edits.unsent())
        self.diff.return_value = files_edit.SEND
        self.save(local, b'mine again\n')
        self.assertEqual(get(self.there_path('note.txt')), b'mine again\n')

    def test_a_failed_send_keeps_the_copy(self):
        local = self.edit()
        with mock.patch.object(remote.Remote, 'replace',
                               side_effect=OSError('disk full')):
            self.save(local, b'kept\n')
        self.assertIn(local, str(self.edit_errors.call_args))
        self.panel.edits.close()
        self.assertEqual(get(local), b'kept\n')

    def test_the_command_of_the_editor_takes_no_shell(self):
        self.assertEqual(files_edit.editor_command('code -w %f', '/a b'),
                         ['code', '-w', '/a b'])
        self.assertEqual(files_edit.editor_command('"my ed" --x', "/'$(x)"),
                         ['my ed', '--x', "/'$(x)"])
        name = '/a;$(x)'
        self.assertEqual(
            files_edit.editor_command('sh -c \'vim "$1"\' _ %f', name),
            ['sh', '-c', 'vim "$1"', '_', name])
        self.assertEqual(files_edit.editor_command('ed --file=%f', name),
                         ['ed', '--file=' + name])
        for command in ('sh -c "vim %f"', 'sh -c %f', '%f', 'ed x%f',
                        'ed --a=b,%f'):
            with self.assertRaises(files_edit.Refused, msg=command):
                files_edit.editor_command(command, name)
            self.assertIn('%f', files_edit.problem_of(command), command)

    def test_binary_files_are_not_opened(self):
        put(self.there_path('note.txt'), b'\0\1')
        self.select('note.txt')
        self.panel.edit(*self.panel.selected()[0], how='external')
        self.idle()
        self.editor.assert_not_called()
        self.assertTrue(self.errors.called)

    def test_the_server_is_named_and_repeated_before_deleting(self):
        self.terminal._ssh_links = [dict(
            self.link, folder=self.there, name='web', address='u@192.0.2.1')]
        self.panel.look()
        self.assertEqual(self.panel.server.get_text(), 'web\nu@192.0.2.1')
        wait(lambda: self.panel.folder == self.there)
        self.select('note.txt')
        self.ask.return_value = Gtk.ResponseType.CANCEL
        self.panel.delete()
        self.assertIn('web (u@192.0.2.1)', self.ask.call_args[0][2])

    def test_only_the_ssh_in_the_foreground_is_shown(self):
        other = dict(self.link, control=self.link['control'] + '-old')
        terminal = Terminal([self.link, other])
        with mock.patch.object(busy, 'command_line') as running:
            running.return_value = [
                'ssh', '-o', 'ControlPath=' + self.link['control'], 'h']
            self.assertIs(self.panel.link_of(terminal)[0], self.link)
            running.return_value = ['ssh', 'typed.example.com']
            self.assertEqual(self.panel.link_of(terminal),
                             (None, 'files_connect'))

    def test_a_quick_operation_does_not_freeze_the_window(self):
        release = threading.Event()
        self.addCleanup(release.set)
        mkdir = remote.Remote.mkdir

        def slow(channel, path):
            release.wait(10)
            mkdir(channel, path)

        self.prompt.return_value = 'made'
        with mock.patch.object(remote.Remote, 'mkdir', slow):
            self.panel.new_folder()
            self.assertTrue(self.panel.status.get_visible())
            self.assertFalse(os.path.exists(self.there_path('made')))
            release.set()
            self.idle()
        self.assertTrue(os.path.isdir(self.there_path('made')))

    def test_a_running_transfer_warns_and_keeps_the_window(self):
        release = threading.Event()
        self.addCleanup(release.set)
        self.panel.jobs.add('Copying', self.link,
                            lambda channel, job: release.wait(10),
                            lambda job, error: None)
        self.panel._show_progress()
        self.assertIn('Logging out', self.panel.status.get_tooltip_text())
        self.ask.return_value = Gtk.ResponseType.CANCEL
        self.assertTrue(files_jobs._closing(self.panel.window, None))
        self.ask.return_value = 1
        self.assertFalse(files_jobs._closing(self.panel.window, None))
        release.set()
        self.idle()
        self.ask.reset_mock()
        self.assertFalse(files_jobs._closing(self.panel.window, None))
        self.ask.assert_not_called()

    def test_a_cancelled_upload_says_what_stays(self):
        def cancelled(channel, job):
            raise pipes.Cancelled()

        self.panel._queue('Copying', 'upload', self.panel.link, cancelled)
        self.idle()
        self.assertIn('Resume', self.panel.notice.get_text())

    def test_an_interrupted_upload_is_offered_to_resume(self):
        put(os.path.join(self.here, 'note.txt'), b'old\nand more\n')
        self.ask.return_value = files_panel.RESUME
        self.panel.upload([os.path.join(self.here, 'note.txt')], self.there,
                          self.panel.link)
        self.idle()
        self.assertIn((files_panel.RESUME,), [
            (code,) for _label, code in self.ask.call_args[0][3]])
        self.assertEqual(get(self.there_path('note.txt')), b'old\nand more\n')

    def test_follow_says_when_it_was_not_turned_on(self):
        self.terminal._ssh_links = [dict(self.link, folder=self.there,
                                         follow=False)]
        self.panel.look()
        wait(lambda: self.panel.folder == self.there)
        self.panel.follow_button.set_active(True)
        self.assertIn('Follow cd', self.panel.note.get_text())

    def test_entries_show_details_and_sort(self):
        put(self.there_path('aaa'), b'x' * 100)
        self.panel.reload()
        wait(lambda: 'aaa' in self.shown())
        self.assertIn('-rw', self.panel.store[1][files_panel.TIP])
        self.assertEqual(self.shown(), ['sub', 'aaa', 'note.txt'])
        put(self.there_path('note.txt'), b'x' * 1000)
        self.panel.reload()
        self.idle()
        self.panel.set_sort('size')
        wait(lambda: self.shown() == ['sub', 'note.txt', 'aaa'])

    def test_old_edit_copies_are_removed(self):
        old = os.path.join(tempfile.gettempdir(), files_edit.PREFIX + 'old')
        new = os.path.join(tempfile.gettempdir(), files_edit.PREFIX + 'new')
        for folder in (old, new):
            os.mkdir(folder, 0o700)
        os.utime(old, (0, 0))
        files_edit.clean_old()
        self.assertEqual((os.path.exists(old), os.path.exists(new)),
                         (False, True))

    def test_the_owner_is_changed_only_after_asking_with_the_server(self):
        self.terminal._ssh_links = [dict(
            self.link, folder=self.there, name='web', address='u@192.0.2.1')]
        self.panel.look()
        wait(lambda: self.panel.folder == self.there)
        self.select('note.txt')
        me = str(os.getgid())
        run = self.patch(files_dialogs.Owner, 'run',
                         return_value=('', me, False))
        chown = self.patch(remote.Remote, 'chown', return_value=[])
        self.ask.return_value = Gtk.ResponseType.CANCEL
        self.panel.owner()
        self.idle()
        self.assertIn('web (u@192.0.2.1)', self.ask.call_args[0][2])
        chown.assert_not_called()
        self.ask.return_value = files_panel.REPLACE
        self.panel.owner()
        wait(lambda: chown.called)
        self.idle()
        self.assertIn(me, chown.call_args[0])
        run.return_value = ('-R', '', False)
        self.panel.owner()
        self.idle()
        self.assertEqual(chown.call_count, 1)
        self.assertTrue(self.errors.called)
        chown.side_effect = OSError('Operation not permitted')
        run.return_value = ('0', '', False)
        self.panel.owner()
        wait(lambda: 'root' in str(self.errors.call_args))

    def test_the_owner_window_returns_what_was_typed(self):
        dialog = files_dialogs.Owner(self.panel.window, 't', 'me', 'us',
                                     True, False)
        dialog.entries[0].set_text(' 10 ')
        dialog.recursive.set_active(True)
        with mock.patch.object(dialog.dialog, 'run',
                               return_value=Gtk.ResponseType.OK):
            self.assertEqual(dialog.run(), ('10', 'us', True))

    def test_the_end_of_a_transfer_is_said_with_the_folder(self):
        self.patch(self.panel, '_choose', return_value=[self.here])
        self.select('note.txt')
        self.panel.download()
        self.idle()
        self.assertIn('1 file downloaded to ' + self.here,
                      self.panel.notice.get_text())
        self.assertTrue(self.panel.open_button.get_visible())
        with mock.patch.object(files_panel.Gio.AppInfo,
                               'launch_default_for_uri') as launch:
            self.panel.open_button.clicked()
        self.assertTrue(launch.call_args[0][0].endswith('/here'))
        self.panel.upload([os.path.join(self.here, 'note.txt')],
                          self.there_path('sub'), self.panel.link)
        self.idle()
        self.assertIn('1 file uploaded to', self.panel.notice.get_text())
        self.assertFalse(self.panel.open_button.get_visible())

    def test_an_upload_not_being_looked_at_is_notified(self):
        sent = self.patch(files_edit.notify, 'send')
        seen = self.patch(self.panel, '_seen', return_value=True)
        self.panel.edits.seen = self.panel._seen
        local = self.edit()
        self.save(local, b'one\n')
        sent.assert_not_called()
        seen.return_value = False
        self.save(local, b'two\n')
        self.assertIn('note.txt', sent.call_args[0][1])

    def test_loading_is_not_taken_for_an_empty_folder(self):
        os.mkdir(self.there_path('nothing'))
        self.panel.load(self.there_path('nothing'))
        self.assertTrue(self.panel.loading.get_visible())
        self.assertFalse(self.panel.empty.get_visible())
        wait(lambda: self.panel.folder == self.there_path('nothing'))
        self.assertFalse(self.panel.loading.get_visible())
        self.assertIn('Drag files here', self.panel.empty.get_text())
        put(self.there_path('nothing', '.only'), b'')
        self.panel.reload()
        wait(lambda: 'hidden' in self.panel.empty.get_text())
        self.panel.hidden_button.set_active(True)
        self.assertFalse(self.panel.empty.get_visible())

    def test_the_toolbar_knows_what_is_selected(self):
        self.panel.selection.unselect_all()
        self.assertFalse(self.panel.download_button.get_sensitive())
        self.assertIn(self.there, self.panel.upload_button.get_tooltip_text())
        self.select('sub')
        self.assertTrue(self.panel.download_button.get_sensitive())
        self.assertIn(self.there_path('sub'),
                      self.panel.upload_button.get_tooltip_text())

    def test_cancelling_with_a_queue_asks_which(self):
        jobs = self.panel.jobs
        cancel = self.patch(jobs, 'cancel')
        self.panel._cancel_pressed()
        cancel.assert_called_once()
        current = mock.Mock()
        jobs.current, jobs.waiting = ('t', current, {}), [1]
        self.addCleanup(setattr, jobs, 'current', None)
        self.addCleanup(jobs.waiting.clear)
        items = self.panel._cancel_menu().get_children()
        self.assertEqual(len(items), 2)
        items[0].activate()
        current.cancel.set.assert_called_once()
        self.assertEqual(jobs.waiting, [1])

    def test_the_header_has_the_color_of_the_session(self):
        markup = files_panel.header({'name': 'a<b', 'address': 'u@192.0.2.1',
                                     'color': '#e01b24'})
        self.assertIn('foreground="#e01b24"', markup)
        self.assertIn('a&lt;b</b>\nu@192.0.2.1', markup)
        self.assertNotIn('foreground', files_panel.header(
            {'address': 'h', 'color': 'rgb(1,2,3)"><'}))

    def test_edit_follows_the_preference_and_offers_the_other(self):
        self.select('note.txt')
        edit = self.patch(self.panel, 'edit')
        for choice, label, other in (
                ('internal', 'Edit in external editor', 'external'),
                ('external', 'Edit in internal editor', 'internal')):
            self.patch(files_panel.settings, 'load', return_value=dict(
                files_panel.settings.DEFAULTS, edit_with=choice))
            items = self.panel.menu().get_children()[:2]
            edit.reset_mock()
            items[0].activate()
            self.assertNotIn('how', edit.call_args[1])
            items[1].activate()
            self.assertEqual(edit.call_args[1]['how'], other)
            self.assertIn(label, helpers.texts(items[1]))

    def test_delete_is_said_as_such_and_marked(self):
        self.ask.return_value = Gtk.ResponseType.CANCEL
        self.select('note.txt')
        self.panel.delete()
        _window, title, _detail, buttons, destroys = self.ask.call_args[0]
        self.assertEqual(title, 'Delete 1 item on the server?')
        self.assertEqual(buttons[0][0], 'Delete')
        self.assertEqual(destroys, buttons[0][1])

    def test_resume_is_explained_when_offered(self):
        self.ask.return_value = Gtk.ResponseType.CANCEL
        self.panel._overwrite({'a': 1}, None, True)
        self.assertIn('Resume continues', self.ask.call_args[0][2])
        self.panel._overwrite({'a': 1}, None, False)
        self.assertNotIn('Resume', self.ask.call_args[0][2])

    def test_permissions_reach_inside_folders_without_following_links(self):
        os.makedirs(self.there_path('tree', 'inner'))
        put(self.there_path('tree', 'inner', 'data'), b'')
        put(self.there_path('tree', 'run'), b'')
        put(self.there_path('outside'), b'')
        os.symlink(self.there_path('outside'), self.there_path('tree', 'link'))
        for name, mode in (('tree/inner', 0o775), ('tree/inner/data', 0o666),
                           ('tree/run', 0o755), ('outside', 0o666),
                           ('tree', 0o775)):
            os.chmod(self.there_path(name), mode)
        self.panel.reload()
        wait(lambda: 'tree' in self.shown())
        self.select('tree')
        self.ask.return_value = files_panel.REPLACE
        with mock.patch.object(files_dialogs, 'Permissions') as window:
            window.return_value.run.return_value = 0o750, 0o7777, True, False
            self.panel.permissions()
            self.idle()

        def mode(name):
            return os.stat(self.there_path(name)).st_mode & 0o7777

        self.assertEqual(
            [mode(n) for n in ('tree', 'tree/inner', 'tree/inner/data',
                               'tree/run', 'outside')],
            [0o751, 0o751, 0o640, 0o750, 0o666])  # folders stay open

    def test_symbolic_modes_and_what_folders_lose(self):
        self.assertEqual(remote.symbolic(0o4640, 0o7777), (
            'u+rw,g+r', 'u-x,g-wx,o-rwx', 'g-w,o-rw'))
        self.assertEqual(remote.symbolic(0o4640, 0o7777, exact=True)[2],
                         'u-x,g-wx,o-rwx')
        self.assertEqual(remote.symbolic(0o755, 0o005), ('o+rX', '', ''))

    def tree(self):
        os.makedirs(self.there_path('tree', 'a', 'b'))
        put(self.there_path('tree', 'a', 'b', 'data'), b'')
        put(self.there_path('outside'), b'')
        os.symlink(self.there_path('outside'), self.there_path('tree', 'link'))
        os.chmod(self.there_path('outside'), 0o666)
        names = ('tree', 'tree/a', 'tree/a/b', 'tree/a/b/data')
        for name in reversed(names):
            os.chmod(self.there_path(name),
                     0o664 if name.endswith('data') else 0o775)

        def restore():  # so that it can be removed
            for name in names:
                if os.path.exists(self.there_path(name)):
                    os.chmod(self.there_path(name), 0o700)

        self.addCleanup(restore)

        def modes():
            found = []
            for name in names:  # opening each to look inside the next
                mode = os.stat(self.there_path(name)).st_mode & 0o7777
                found.append(mode)
                os.chmod(self.there_path(name), 0o700)
            return found

        return modes

    def recursive(self, mode, exact):
        self.panel.reload()
        wait(lambda: 'tree' in self.shown())
        self.select('tree')
        self.ask.return_value = files_panel.REPLACE
        with mock.patch.object(files_dialogs, 'Permissions') as window:
            window.return_value.run.return_value = mode, 0o7777, True, exact
            self.panel.permissions()
            self.idle()
        self.errors.assert_not_called()
        return self.ask.call_args[0][2]

    def test_folders_exactly_get_the_chosen_bits(self):
        modes = self.tree()
        said = self.recursive(0o700, True)
        self.assertIn('inaccessible', said)
        self.assertEqual(modes(), [0o700, 0o700, 0o700, 0o600])
        self.assertEqual(os.stat(self.there_path('outside')).st_mode & 0o777,
                         0o666)

    def test_without_it_folders_stay_open(self):
        modes = self.tree()
        self.assertNotIn('inaccessible', self.recursive(0o700, False))
        self.assertEqual(modes(), [0o711, 0o711, 0o711, 0o600])

    def test_the_owner_can_lose_execute_without_a_half_changed_tree(self):
        for commands in (False, True):
            with self.subTest(commands=commands):
                modes = self.tree()
                if commands:  # the account that only has commands
                    shellfs.Client(self.link, threading.Event()).chmod_tree(
                        self.there_path('tree'),
                        *remote.symbolic(0o600, 0o7777, True))
                else:
                    self.recursive(0o600, True)
                self.assertEqual(modes(), [0o600, 0o600, 0o600, 0o600])
                shutil.rmtree(self.there_path('tree'))
                os.unlink(self.there_path('outside'))

    def test_a_folder_that_cannot_be_read_is_taken_last(self):
        modes = self.tree()
        self.recursive(0o300, True)
        self.assertEqual(modes(), [0o300, 0o300, 0o300, 0o200])

    def test_the_option_for_folders_shows_with_the_recursive_one(self):
        dialog = files_dialogs.Permissions(self.panel.window, 't', 0o755,
                                           folders=True)
        self.assertFalse(dialog.exact.get_visible())
        dialog.recursive.set_active(True)
        self.assertTrue(dialog.exact.get_visible())
        self.assertFalse(dialog.exact.get_active())
        dialog.exact.set_active(True)
        dialog.recursive.set_active(False)
        with mock.patch.object(dialog.dialog, 'run',
                               return_value=Gtk.ResponseType.OK):
            self.assertEqual(dialog.run()[2:], (False, False))

    def test_old_news_go_with_the_connection_but_not_unseen_failures(self):
        links = self.terminal._ssh_links
        self.panel._edit_sent('/etc/motd')
        self.assertTrue(self.panel.notice.get_visible())
        self.terminal._ssh_links = []
        self.panel.look()  # ended
        self.assertFalse(self.panel.notice.get_visible())
        # What a transfer left halfway stays, and says of which server
        self.terminal._ssh_links = links
        self.panel.look()
        self.panel._interrupted('upload', dict(self.link, name='web',
                                               address='u@192.0.2.1'))
        self.panel.notice_seen = True
        self.terminal._ssh_links = []
        self.panel.look()
        self.assertIn('Resume', self.panel.notice.get_text())
        self.assertIn('u@192.0.2.1', self.panel.notice.get_text())
        # Seen, it goes with another connection; unseen, it stays
        self.terminal._ssh_links = [dict(links[0])]
        for seen in (False, True):
            self.panel.notice_seen = seen
            self.panel.link = None
            self.panel.look()
            self.assertEqual(self.panel.notice.get_visible(), not seen)

    def test_destroying_the_panel_stops_its_timer(self):
        self.panel.destroy()
        self.assertFalse(self.panel.tick())
        self.panel.timer = GLib.timeout_add(100000, lambda: False)


if __name__ == '__main__':
    unittest.main()
