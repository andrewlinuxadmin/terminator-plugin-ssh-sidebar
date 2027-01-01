"""The internal editor of files of the server."""

import os
import shutil
import tempfile
import threading
import time
import unittest
from unittest import mock

import helpers
import sshd
from ssh_sidebar_lib import pipes, recovery, search, shellfs, textfile

if helpers.has_display():
    from gi.repository import Gdk, Gtk
    from terminatorlib.terminator import Terminator
    from ssh_sidebar_lib.ui import (editor, editor_view, files_dialogs,
                                    files_jobs)
    SHOW_DIFF = editor.show_diff  # the tests of a window replace it


def put(path, data):
    with open(path, 'wb') as handle:
        handle.write(data)


def get(path):
    with open(path, 'rb') as handle:
        return handle.read()


def wait(done, seconds=15):
    end = time.monotonic() + seconds
    while not done():
        if time.monotonic() > end:
            raise AssertionError('timed out')
        helpers.pump(10)


class Text(helpers.TestCase):
    def test_a_file_goes_back_as_it_was_found(self):
        for data in (b'a\nb\n', b'a\r\nb\r\n', b'a\r\nb\nc', b'\xef\xbb\xbfa\n',
                     'é\n'.encode('utf-16'), b'caf\xe9\n', b'', b'no end'):
            text, form = textfile.decode(data)
            self.assertEqual(textfile.encode(text, form), data, data)
        self.assertEqual(textfile.decode(b'a\r\n')[0], 'a\n')
        with self.assertRaises(textfile.Binary):
            textfile.decode(b'\0\1')

    def test_find_and_replace(self):
        text = 'port 22\nPort 2200\n'
        self.assertEqual(len(search.find(text, 'port')), 2)
        self.assertEqual(len(search.find(text, 'port', case=True)), 1)
        self.assertEqual(len(search.find(text, '22', word=True)), 1)
        found = search.find(text, r'(\w+) (\d+)', regex=True,
                            replacement=r'\2=\1')
        self.assertEqual([m[2] for m in found], ['22=port', '2200=Port'])
        for query, new in (('(', None), ('(a)?', r'\9')):
            with self.assertRaises(ValueError):
                search.find('a', query, regex=True, replacement=new)

    def test_a_catastrophic_expression_is_stopped(self):
        with self.assertRaises(search.TooSlow):
            search.find('a' * 40 + 'b', '(a+)+$', regex=True, timeout=0.5)

    def test_trimming_long_runs_of_spaces_is_quick(self):
        text = 'a' + ' ' * 200000 + 'b \r\n\t \n'
        start = time.monotonic()
        self.assertEqual(textfile.trim(text),
                         'a' + ' ' * 200000 + 'b\r\n\n')
        self.assertLess(time.monotonic() - start, 1)

    def test_lines(self):
        lines = ['  a', '', '  b']
        commented = textfile.toggle_comment(lines, '#')
        self.assertEqual(commented, ['  # a', '', '  # b'])
        self.assertEqual(textfile.toggle_comment(commented, '#'), lines)
        self.assertEqual(textfile.comment_mark('x.js'), '//')
        self.assertEqual(textfile.comment_mark('sshd_config'), '#')
        self.assertEqual(textfile.unindent(['\ta', '    b', 'c'], 4),
                         ['a', 'b', 'c'])
        self.assertEqual(textfile.trim('a \nb\t\n'), 'a\nb\n')

    def test_recovery_copies_are_private_and_go_away(self):
        with mock.patch.dict(os.environ, XDG_CACHE_HOME=self.folder):
            recovery.save('u@h', '/etc/x', 'secret')
            folder = os.path.join(self.folder, 'ssh-sidebar-recovery')
            name, = os.listdir(folder)
            self.assertEqual(os.stat(folder).st_mode & 0o777, 0o700)
            self.assertEqual(os.stat(os.path.join(folder, name)).st_mode
                             & 0o777, 0o600)
            self.assertEqual(recovery.load('u@h', '/etc/x'), ('secret', ''))
            self.assertIsNone(recovery.load('other', '/etc/x'))
            os.utime(os.path.join(folder, name), (0, 0))
            recovery.clean_old()
            self.assertEqual(os.listdir(folder), [])


@helpers.needs_display
@unittest.skipUnless(sshd.AVAILABLE, 'needs sshd and sftp-server')
class Window(helpers.GtkTestCase):
    source = True

    @classmethod
    def setUpClass(cls):
        cls.server = sshd.Server()
        cls.sockets = tempfile.mkdtemp(prefix='s-', dir='/tmp')
        cls.link = {'control': os.path.join(cls.sockets, 'c'), 'token': 'ab',
                    'name': 'web', 'address': 'u@192.0.2.1'}
        cls.server.master(cls.link['control'])

    @classmethod
    def tearDownClass(cls):
        cls.server.close()
        shutil.rmtree(cls.sockets)

    def setUp(self):
        super().setUp()
        patcher = mock.patch.dict(os.environ, XDG_CACHE_HOME=self.folder)
        patcher.start()
        self.addCleanup(patcher.stop)
        if not self.source:
            self.patch(editor_view, 'GtkSource', None)
            init = editor_view.View.__init__
            self.patch(editor_view.View, '__init__',
                       lambda view, text, name: init(view, text, name, False))
        self.patch(editor, 'get_config_dir', return_value=self.folder)
        self.errors = self.patch(editor, 'show_error')
        self.ask = self.patch(files_dialogs, 'ask')
        self.diff = self.patch(editor, 'show_diff')
        self.there = tempfile.mkdtemp(dir=self.server.home)
        self.path = os.path.join(self.there, 'app.conf')
        put(self.path, b'port 22\r\nname a\r\n')
        os.chmod(self.path, 0o640)
        self.main = self.window()
        self.editor = editor.Editor(self.main)
        self.addCleanup(self.editor._gone)

    def open(self, mode=0o100640):
        self.editor.open(self.link, self.path, mode, self.fail)
        wait(lambda: self.editor.tabs)
        return self.editor.tab()

    def idle(self, tab):
        wait(lambda: not tab.saving and not self.main._ssh_jobs.busy())
        helpers.pump(30)

    def found(self):
        wait(lambda: not self.editor.searching)
        helpers.pump(30)

    def kept(self, tab):
        """The text of the recovery copy of the tab, or None."""
        found = recovery.load(tab.key, tab.path, tab.copy)
        return found and found[0]

    def type(self, tab, text):
        tab.buffer.begin_user_action()
        tab.buffer.insert(tab.buffer.get_end_iter(), text)
        tab.buffer.end_user_action()

    def test_it_names_the_server_and_saves_as_the_file_was(self):
        tab = self.open()
        self.assertIn('u@192.0.2.1:' + self.path, self.editor.get_title())
        self.assertEqual(tab.view.text(), 'port 22\nname a\n')
        self.type(tab, 'x\n')
        self.assertTrue(self.editor.unsent())
        self.editor.save()
        self.idle(tab)
        self.assertEqual(get(self.path), b'port 22\r\nname a\r\nx\r\n')
        self.assertEqual(os.stat(self.path).st_mode & 0o777, 0o640)
        self.assertFalse(tab.modified())
        self.diff.assert_not_called()

    def test_a_change_on_the_server_is_shown_before_overwriting(self):
        tab = self.open()
        self.type(tab, 'mine\n')
        put(self.path, b'theirs\n')
        self.diff.return_value = Gtk.ResponseType.CANCEL
        self.editor.save()
        self.idle(tab)
        self.assertIn('-theirs', self.diff.call_args[0][3])
        self.assertEqual(get(self.path), b'theirs\n')
        self.assertTrue(tab.modified())
        self.diff.return_value = editor.RELOAD
        self.editor.save()
        self.idle(tab)
        self.assertEqual(tab.view.text(), 'theirs\n')
        self.editor.history('undo')
        self.assertIn('mine', tab.view.text())

    def test_the_conflict_says_what_overwriting_loses(self):
        tab = self.open()
        self.type(tab, 'mine\n')
        put(self.path, b'theirs\n')
        self.diff.return_value = Gtk.ResponseType.CANCEL
        self.editor.save()
        self.idle(tab)
        _window, _title, detail, text, _buttons, destroys = \
            self.diff.call_args[0]
        self.assertIn('is lost', detail)
        self.assertIn('--- On the server', text)
        self.assertIn('+++ Your text', text)
        self.assertEqual(destroys, editor.OVERWRITE)
        seen = []

        def run(dialog):
            button = dialog.get_widget_for_response(destroys)
            seen.append(button.get_style_context().has_class(
                'destructive-action'))
            return Gtk.ResponseType.CANCEL

        with mock.patch.object(Gtk.Dialog, 'run', run):
            SHOW_DIFF(self.editor, 't', 'd', 'x',
                      (('Overwrite', destroys),), destroys)
        self.assertEqual(seen, [True])

    def test_what_was_said_is_of_one_tab_and_goes_with_a_change(self):
        tab = self.open()
        self.type(tab, 'x\n')
        self.editor.save()
        self.idle(tab)
        self.assertEqual(self.editor.message.get_text(), 'Saved on the server')
        other = self.path + '2'
        put(other, b'y\n')
        self.editor.open(self.link, other, 0o100640, self.fail)
        wait(lambda: len(self.editor.tabs) == 2)
        helpers.pump(30)
        self.assertEqual(self.editor.message.get_text(), '')
        self.editor.book.set_current_page(0)
        helpers.pump(30)
        self.assertEqual(self.editor.message.get_text(), 'Saved on the server')
        self.type(tab, 'more')
        self.assertEqual(self.editor.message.get_text(), '')

    def test_a_read_only_file_says_so_and_cannot_be_replaced(self):
        self.open(0o100440)
        self.editor.show_find(True, replace=True)
        self.assertTrue(self.editor.readonly_bar.get_visible())
        self.assertEqual({w.get_sensitive()
                          for w in self.editor.replace_widgets}, {False})

    def test_the_session_is_named_and_colored(self):
        self.editor.open(dict(self.link, color='#e01b24'), self.path,
                         0o100640, self.fail)
        wait(lambda: self.editor.tabs)
        helpers.pump(30)
        self.assertEqual(self.editor.who.get_text(), '● web')

    def test_the_find_bar_closes_and_keys_go_back(self):
        tab = self.open()
        self.editor.show_find(True, replace=False)
        self.assertFalse(self.editor.replace_row.get_visible())
        self.editor.show_find(True, replace=True)
        self.assertTrue(self.editor.replace_row.get_visible())
        self.editor.close_find.clicked()
        self.assertFalse(self.editor.find_bar.get_visible())
        self.editor.show_find(True)
        self.type(tab, 'zz zz')
        self.editor.query.set_text('zz')
        self.editor.search()
        self.found()

        def selected():
            return [i.get_offset() for i in tab.buffer.get_selection_bounds()]

        def key(value, state=0):
            event = mock.Mock(keyval=value, state=state)
            return event

        self.editor._key(None, key(Gdk.KEY_F3))
        first = selected()
        self.editor._key(None, key(Gdk.KEY_F3))
        self.assertNotEqual(selected(), first)
        self.assertTrue(self.editor._query_key(
            None, key(Gdk.KEY_Return, Gdk.ModifierType.SHIFT_MASK)))
        self.assertEqual(selected(), first)

    def test_a_failed_save_keeps_the_text(self):
        tab = self.open()
        self.type(tab, 'kept\n')
        from ssh_sidebar_lib import remote
        with mock.patch.object(remote.Remote, 'replace',
                               side_effect=OSError('disk full')):
            self.editor.save()
            self.idle(tab)
        self.assertTrue(tab.modified())
        self.assertIn('disk full', str(self.errors.call_args))

    def test_unsaved_text_survives_a_crash(self):
        tab = self.open()
        self.type(tab, 'not yet\n')
        self.editor._keep()
        recovery.release(tab.copy)
        self.editor.tabs.clear()  # the process just dies
        self.editor.book.remove_page(0)
        self.diff.return_value = editor.RECOVER
        tab = self.open()
        self.assertIn('not yet', tab.view.text())
        self.assertTrue(tab.modified())
        self.ask.return_value = editor.DISCARD
        self.assertTrue(self.editor.close_tab(tab))
        self.assertIsNone(recovery.load('u@192.0.2.1', self.path))

    def test_closing_asks_about_unsaved_text(self):
        tab = self.open()
        self.type(tab, 'z')
        self.ask.return_value = Gtk.ResponseType.CANCEL
        self.assertFalse(self.editor.close_tab(tab))
        self.ask.return_value = editor.SAVE
        self.editor.close_tab(tab)
        wait(lambda: not self.editor.tabs)
        self.assertTrue(get(self.path).endswith(b'z'))

    def test_find_replace_and_line_operations(self):
        tab = self.open()
        self.editor.show_find(True)
        self.editor.query.set_text(r'(\w+) (\w+)')
        self.editor.flags['regex'].set_active(True)
        self.editor.search()
        self.found()
        self.assertEqual(self.editor.count.get_text(), '– of 2')
        self.editor.step(1)
        self.assertEqual(self.editor.count.get_text(), '1 of 2')
        self.editor.replacement.set_text(r'\2 \1')
        self.editor.replace()
        self.found()
        self.assertEqual(tab.view.text(), '22 port\nname a\n')
        self.editor.replace_all()
        self.found()
        self.assertEqual(tab.view.text(), 'port 22\na name\n')
        self.editor.query.set_text('(')
        self.editor.search()
        self.found()
        self.assertIn('Invalid', self.editor.count.get_text())
        tab.buffer.place_cursor(tab.buffer.get_start_iter())
        self.editor.comment()
        self.editor.move_lines(1)
        self.assertEqual(tab.view.text(), 'a name\n# port 22\n')
        self.editor.duplicate()
        self.editor.delete_lines()  # both are selected
        self.assertNotIn('port', tab.view.text())
        self.editor.history('undo')
        self.assertIn('port', tab.view.text())
        self.editor.history('redo')
        self.assertNotIn('port', tab.view.text())

    def test_encoding_line_ending_and_trim(self):
        tab = self.open()
        self.editor.option('edit_trim', True)
        self.type(tab, 'é  \n')
        self.editor.convert(newline='lf', encoding='latin-1')
        self.editor.save()
        self.idle(tab)
        self.assertEqual(get(self.path), b'port 22\nname a\n\xe9\n')

    def test_each_file_has_its_tab_and_is_saved_alone(self):
        other = os.path.join(self.there, 'other.conf')
        put(other, b'other\n')
        first = self.open()
        self.editor.open(self.link, other, 0o100644, self.fail)
        wait(lambda: len(self.editor.tabs) == 2)
        second = self.editor.tab()
        self.assertIsNot(second, first)
        self.assertIn(other, self.editor.get_title())
        self.editor.open(self.link, self.path, 0o100640, self.fail)
        self.assertIs(self.editor.tab(), first)
        self.assertEqual(len(self.editor.tabs), 2)
        self.type(first, '1\n')
        self.type(second, '2\n')
        self.editor.save()
        self.idle(first)
        self.assertTrue(get(self.path).endswith(b'1\r\n'))
        self.assertEqual(get(other), b'other\n')
        self.assertTrue(second.modified())
        self.assertTrue(self.editor.unsent())
        self.assertTrue(self.editor.close_tab(first))
        self.assertEqual(self.editor.tabs, [second])
        self.ask.return_value = editor.DISCARD
        self.assertTrue(self.editor.close_all())
        self.assertFalse(self.editor.get_visible())

    def same_name(self, folder, data):
        os.makedirs(os.path.join(self.there, folder))
        path = os.path.join(self.there, folder, 'nginx.conf')
        put(path, data)
        return path

    def add(self, connection, path):
        count = len(self.editor.tabs)
        self.editor.open(connection, path, 0o100644, self.fail)
        wait(lambda: len(self.editor.tabs) > count)
        return self.editor.tab()

    def test_the_same_name_in_two_folders_never_mixes(self):
        first = self.same_name('a/conf', b'a\n')
        second = self.same_name('b/conf', b'b\n')
        one, two = self.add(self.link, first), self.add(self.link, second)
        self.assertEqual([t.title.get_text() for t in (one, two)],
                         ['nginx.conf — a/conf', 'nginx.conf — b/conf'])
        self.type(one, '1\n')
        self.type(two, '2\n')
        self.editor._keep()
        self.assertIn('1', self.kept(one))
        self.assertIn('2', self.kept(two))
        self.editor.save(one)
        self.idle(one)
        self.editor.save(two)
        self.idle(two)
        self.assertEqual(get(first), b'a\n1\n')
        self.assertEqual(get(second), b'b\n2\n')
        self.editor.close_tab(two)
        self.assertEqual(one.title.get_text(), 'nginx.conf')

    def test_the_same_path_on_two_servers_has_two_tabs(self):
        # Same user and address, as behind two jump hosts
        here = dict(self.link, identity='one', name='web')
        there = dict(self.link, identity='two', name='web2')
        one, two = self.add(here, self.path), self.add(there, self.path)
        self.assertIsNot(one, two)
        self.assertIs(two.connection, there)
        self.assertEqual([t.title.get_text() for t in (one, two)],
                         ['app.conf — web', 'app.conf — web2'])
        self.type(one, 'only one\n')
        self.editor._keep()
        self.assertIsNone(self.kept(two))
        self.assertIn('only one', self.kept(one))
        # Connected again: the same tab, through the connection of now
        again = dict(here, token='cd')
        self.editor.open(again, self.path, 0o100640, self.fail)
        self.assertEqual(len(self.editor.tabs), 2)
        self.assertIs(one.connection, again)

    def test_a_copy_is_written_here_and_not_sent(self):
        tab = self.open()
        self.type(tab, 'z\n')
        target = os.path.join(self.folder, 'copy.conf')
        chooser = self.patch(Gtk, 'FileChooserNative').return_value
        chooser.run.return_value = Gtk.ResponseType.ACCEPT
        chooser.get_filename.return_value = target
        self.addCleanup(os.umask, os.umask(0o027))
        self.editor.save_copy()
        self.assertEqual(get(target), b'port 22\r\nname a\r\nz\r\n')
        self.assertEqual(os.stat(target).st_mode & 0o777, 0o640)  # the umask
        os.chmod(target, 0o604)
        self.editor.save_copy()
        self.assertEqual(os.stat(target).st_mode & 0o777, 0o604)  # its own
        self.assertEqual(get(self.path), b'port 22\r\nname a\r\n')
        self.assertTrue(tab.modified())
        os.unlink(target)
        chooser.run.return_value = Gtk.ResponseType.CANCEL
        self.editor.save_copy()
        self.assertFalse(os.path.exists(target))

    def test_reopening_with_another_encoding(self):
        put(self.path, b'price \x80\n')
        tab = self.open()
        self.assertEqual(tab.form.encoding, 'latin-1')
        self.editor.reopen('cp1252')
        self.assertEqual(tab.view.text(), 'price \u20ac\n')
        self.assertFalse(tab.modified())
        self.editor.reopen('utf-8')  # not readable as that: nothing changes
        self.assertEqual(tab.view.text(), 'price \u20ac\n')
        self.assertEqual(tab.form.encoding, 'cp1252')
        self.errors.assert_called_once()
        self.type(tab, 'x')
        self.ask.return_value = Gtk.ResponseType.CANCEL
        self.editor.reopen('latin-1')
        self.assertEqual(tab.form.encoding, 'cp1252')

    def test_the_cursor_returns_where_it_was(self):
        tab = self.open()
        tab.buffer.place_cursor(tab.buffer.get_iter_at_offset(11))
        self.assertTrue(self.editor.close_tab(tab))
        tab = self.open()
        self.assertEqual(tab.buffer.get_property('cursor-position'), 11)

    def test_the_window_button_only_hides_the_editor(self):
        self.addCleanup(setattr, self.main, '_ssh_editor', None)
        first = editor.of(self.main)
        self.addCleanup(first._gone)
        first.open(self.link, self.path, 0o100640, self.fail)
        wait(lambda: first.tabs)
        first.close()
        helpers.pump(100)
        self.assertFalse(first.get_visible())
        self.assertIs(editor.of(self.main), first)
        first.open(self.link, self.path, 0o100640, self.fail)
        wait(lambda: first.tabs and first.get_visible())
        self.assertIsNotNone(first.get_child())
        first._gone()
        second = editor.of(self.main)
        self.assertIsNot(second, first)
        second._gone()

    def test_a_save_passes_the_transfers_and_cancel_ends_what_waits(self):
        jobs = files_jobs.of(self.main)
        release = threading.Event()
        self.addCleanup(release.set)
        ended = []
        jobs.add('big', self.link, lambda channel, job: release.wait(10),
                 lambda job, error: None)
        jobs.add('next', self.link, self.fail,
                 lambda job, error: ended.append((job.started, type(error))))
        tab = self.open()
        self.type(tab, 'now\n')
        self.editor.save()
        wait(lambda: not tab.saving)
        self.assertTrue(get(self.path).endswith(b'now\r\n'))
        jobs.cancel()
        self.assertEqual(ended, [(False, pipes.Cancelled)])
        release.set()
        wait(lambda: not jobs.busy())

    def test_a_save_without_a_copy_is_asked_for(self):
        tab = self.open()
        self.type(tab, 'new\n')
        with mock.patch.object(shellfs.Client, 'scratch', return_value=None):
            self.ask.return_value = Gtk.ResponseType.CANCEL
            self.editor.save()
            self.idle(tab)
            self.assertNotIn(b'new', get(self.path))
            self.assertTrue(tab.modified())
            self.ask.return_value = 1
            self.editor.save()
            self.idle(tab)
        self.assertIn(b'new', get(self.path))
        self.assertFalse(tab.modified())
        self.errors.assert_not_called()

    def test_cancelling_transfers_leaves_a_save_alone(self):
        tab = self.open()
        self.type(tab, 'kept\n')
        jobs = files_jobs.of(self.main)
        self.editor.save()
        jobs.cancel()  # before it had time to be done
        self.idle(tab)
        self.assertTrue(get(self.path).endswith(b'kept\r\n'))
        self.errors.assert_not_called()

    def test_typing_during_a_save_keeps_a_copy_based_on_what_was_sent(self):
        tab = self.open()
        self.type(tab, 'sent\n')
        tab.keep()
        self.editor.save()
        self.type(tab, 'after\n')
        self.editor._keep()  # with the digest from before the save
        self.idle(tab)
        text, base = recovery.load(tab.key, tab.path, tab.copy)
        self.assertIn('after', text)
        self.assertEqual(base, tab.digest.hex())

    def test_two_windows_never_remove_each_others_copy(self):
        other = editor.Editor(self.window())
        self.addCleanup(other._gone)
        tab = self.open()
        other.open(self.link, self.path, 0o100640, self.fail)
        wait(lambda: other.tabs)
        second = other.tab()
        self.type(tab, 'first\n')
        self.type(second, 'second\n')
        self.editor._keep()
        other._keep()
        self.assertIn('first', self.kept(tab))
        self.assertIn('second', self.kept(second))
        self.editor.save()
        self.idle(tab)
        self.assertIsNone(self.kept(tab))
        self.assertIn('second', self.kept(second))

    def test_a_text_too_large_to_be_opened_again_is_not_sent(self):
        tab = self.open()
        self.type(tab, 'x' * 40)
        self.patch(editor, 'MAX_SIZE', 30)
        self.editor.save()
        helpers.pump(100)
        self.assertFalse(tab.saving)
        self.assertTrue(tab.modified())
        self.assertNotIn(b'xx', get(self.path))
        self.assertIn('too large', str(self.errors.call_args))

    def test_a_server_that_has_the_text_already_is_not_asked_about(self):
        tab = self.open()
        self.type(tab, 'same\n')
        put(self.path, b'port 22\r\nname a\r\nsame\r\n')
        self.editor.save()
        self.idle(tab)
        self.diff.assert_not_called()
        self.assertFalse(tab.modified())

    def test_saving_again_during_a_save_is_queued(self):
        tab = self.open()
        self.type(tab, 'one\n')
        self.editor.save()
        self.type(tab, 'two\n')
        self.editor.save()
        self.assertIn('again', self.editor.message.get_text())
        self.idle(tab)
        self.assertTrue(get(self.path).endswith(b'one\r\ntwo\r\n'))
        self.assertFalse(tab.modified())

    def test_an_expression_of_an_empty_place_replaces_all(self):
        tab = self.open()
        self.editor.show_find(True)
        self.editor.flags['regex'].set_active(True)
        self.editor.query.set_text('^(?=.)')
        self.editor.replacement.set_text('# ')
        self.editor.replace_all()
        wait(lambda: tab.view.text().startswith('#'))
        self.assertEqual(tab.view.text(), '# port 22\n# name a\n')

    def test_a_dead_connection_with_its_socket_is_replaced(self):
        here = dict(self.link, identity='one')
        control = os.path.join(self.sockets, 'dead')
        master = self.server.master(control)
        master.kill()  # the socket stays
        master.wait()
        self.assertTrue(os.path.exists(control))
        terminal = mock.Mock(_ssh_links=[here])
        self.patch(Terminator(), 'terminals', [terminal])
        found = []
        files_jobs.of(self.main).quick(
            dict(here, control=control), lambda channel: channel.link,
            lambda value, error: found.append(value or error))
        wait(lambda: found)
        self.assertEqual(found, [here])

    def test_a_text_gtk_would_cut_is_never_opened(self):
        data = 'before\0after\n'.encode('utf-16')
        put(self.path, data)
        failed = []
        self.editor.open(self.link, self.path, 0o100640, failed.append)
        wait(lambda: failed)
        self.assertEqual(self.editor.tabs, [])
        # Nor taken on reading it again or as another encoding
        put(self.path, b'a\0b\0')
        put(self.path, b'fine\n')
        tab = self.open()
        self.editor._load(tab, data)
        self.editor._load(tab, b'a\0\0\0', 'utf-16-le')
        self.assertEqual(tab.view.text(), 'fine\n')
        self.assertEqual(self.errors.call_count, 2)
        recovery.save('u@192.0.2.1', self.path, 'a\0b')
        self.diff.reset_mock()
        self.assertTrue(self.editor._offer_recovery(tab))
        self.diff.assert_not_called()

    def test_characters_that_disguise_the_text_are_said(self):
        put(self.path, 'x = 1 \u202e # no\n'.encode())
        tab = self.open()
        self.assertIn('U+202E', self.editor.position.get_text())
        self.type(tab, '\u200b')
        self.assertIn('U+200B', self.editor.position.get_text())

    def test_too_many_lines_are_refused(self):
        self.patch(textfile, 'MAX_LINES', 2)
        failed = []
        self.editor.open(self.link, self.path, 0o100640, failed.append)
        wait(lambda: failed)
        self.assertIn('too many lines', str(failed[0]))

    def test_a_link_is_named_and_never_followed_elsewhere_unasked(self):
        real = os.path.join(self.there, 'real')
        other = os.path.join(self.there, 'other')
        os.rename(self.path, real)
        os.symlink('real', self.path)
        put(other, get(real))
        tab = self.open()
        self.assertIn('→ ' + os.path.realpath(real),
                      self.editor.where.get_text())
        os.remove(self.path)
        os.symlink('other', self.path)
        self.type(tab, 'z\n')
        self.ask.return_value = Gtk.ResponseType.CANCEL
        self.editor.save()
        self.idle(tab)
        self.assertIn('other', self.ask.call_args[0][2])
        self.assertEqual(get(other), get(real))
        self.ask.return_value = editor.OVERWRITE
        self.editor.save()
        self.idle(tab)
        self.assertTrue(get(other).endswith(b'z\r\n'))
        self.assertFalse(get(real).endswith(b'z\r\n'))

    def test_an_unanswered_recovery_question_keeps_the_text(self):
        recovery.save('u@192.0.2.1', self.path, 'not lost\n')
        self.diff.return_value = Gtk.ResponseType.CANCEL
        self.editor.open(self.link, self.path, 0o100640, self.fail)
        wait(lambda: self.diff.called)
        self.assertEqual(self.editor.tabs, [])
        self.assertEqual(recovery.load('u@192.0.2.1', self.path)[0],
                         'not lost\n')

    def test_what_was_just_typed_survives_the_window(self):
        tab = self.open()
        self.type(tab, 'at once\n')
        helpers.pump(600)  # long before the next round of copies
        self.assertIn('at once', self.kept(tab))
        self.type(tab, 'and more\n')
        self.main.destroy()
        self.assertIn('and more', self.kept(tab))

    def test_the_close_shortcut_asks_about_unsent_text_too(self):
        window = self.window()
        closed = mock.Mock(return_value=False)
        window.on_delete_event = closed  # as Terminator's window has
        files_jobs.of(window)
        window._ssh_editor = self.editor
        self.addCleanup(setattr, window, '_ssh_editor', None)
        tab = self.open()
        self.type(tab, 'unsent\n')
        self.ask.return_value = Gtk.ResponseType.CANCEL
        self.assertTrue(window.on_delete_event(window, None))
        closed.assert_not_called()
        self.assertIn('unsent', self.kept(tab))
        self.ask.return_value = 1
        self.assertFalse(window.on_delete_event(window, None))
        closed.assert_called_once()

    def test_a_recovered_text_says_if_the_server_moved_on(self):
        recovery.save('u@192.0.2.1', self.path, 'mine\n', 'ab' * 32)
        self.diff.return_value = editor.RECOVER
        tab = self.open()
        self.assertIn('changed since', self.diff.call_args[0][2])
        self.diff.return_value = Gtk.ResponseType.CANCEL
        self.editor.save()
        self.idle(tab)
        self.assertIn('-port 22', self.diff.call_args[0][3])
        self.assertEqual(get(self.path), b'port 22\r\nname a\r\n')

    def test_keys_that_change_the_text_need_the_focus_there(self):
        tab = self.open()
        self.type(tab, 'typed')
        self.editor.show_find(True)
        event = Gdk.Event.new(Gdk.EventType.KEY_PRESS)
        event.key.keyval = Gdk.KEY_z
        event.key.state = Gdk.ModifierType.CONTROL_MASK
        self.editor.query.grab_focus()
        self.editor._key(self.editor, event.key)
        self.assertIn('typed', tab.view.text())
        tab.view.widget.grab_focus()
        self.editor._key(self.editor, event.key)
        self.assertNotIn('typed', tab.view.text())

    def test_long_lines_are_refused_on_reload_and_in_differences(self):
        tab = self.open()
        long = 'x' * (textfile.MAX_LINE + 1)
        put(self.path, long.encode())
        self.editor.reload()
        self.idle(tab)
        self.assertEqual(tab.view.text(), 'port 22\nname a\n')
        self.errors.assert_called_once()
        self.assertIn('Too large', editor.differences(long, 'a', 'x', 'y'))

    def test_a_deleted_file_comes_back_with_its_mode(self):
        tab = self.open()
        self.type(tab, 'again\n')
        os.unlink(self.path)
        self.diff.return_value = editor.OVERWRITE
        self.editor.save()
        self.idle(tab)
        self.assertEqual(os.stat(self.path).st_mode & 0o777, 0o640)

    def test_a_slow_expression_does_not_hold_the_window(self):
        tab = self.open()
        release = threading.Event()
        self.addCleanup(release.set)
        find = search.find

        def slow(*args, **kwargs):
            release.wait(10)
            return find(*args, **kwargs)

        self.editor.show_find(True)
        self.editor.flags['regex'].set_active(True)
        with mock.patch.object(search, 'find', side_effect=slow) as run:
            self.editor.query.set_text('p.rt')
            self.editor.step(1)
            self.assertTrue(self.editor.searching)
            release.set()
            self.found()
            # The count tells the match was selected: a compositor with no
            # input may then take the selection away
            self.assertEqual(self.editor.count.get_text(), '1 of 1')
            calls = run.call_count
            self.editor.step(1)  # the same matches serve
            self.assertEqual(run.call_count, calls)

    def test_replace_takes_the_match_selected_when_it_was_asked(self):
        tab = self.open()
        self.editor.show_find(True)
        self.editor.flags['regex'].set_active(True)
        self.editor.query.set_text('p.rt')
        self.editor.step(1)
        self.found()
        self.editor.replacement.set_text('door')
        start = tab.buffer.get_start_iter()
        tab.buffer.select_range(tab.buffer.get_iter_at_offset(4), start)
        self.editor.replace()
        tab.buffer.place_cursor(tab.buffer.get_end_iter())
        self.found()
        self.assertTrue(tab.view.text().startswith('door 22'))

    def test_a_lost_connection_is_taken_up_by_the_same_server_only(self):
        here = dict(self.link, identity='one')
        self.editor.open(here, self.path, 0o100640, self.fail)
        wait(lambda: self.editor.tabs)
        tab = self.editor.tab()
        dead = dict(here, control=here['control'] + '-gone')
        tab.connection = dead
        self.type(tab, 'later\n')
        terminal = mock.Mock(_ssh_links=[dict(self.link, identity='two')])
        self.patch(Terminator(), 'terminals', [terminal])
        self.editor.save()
        self.idle(tab)
        self.assertIn('Connect to the same session', str(self.errors.call_args))
        self.assertIs(tab.connection, dead)
        terminal._ssh_links.append(dict(here, token='cd'))
        self.editor.save()
        self.idle(tab)
        self.assertTrue(get(self.path).endswith(b'later\r\n'))

    def test_a_guessed_encoding_is_said(self):
        put(self.path, b'caf\xe9\n')
        self.open()
        self.assertIn('guessed', self.editor.position.get_text())
        self.editor.reopen('cp1252')
        self.assertNotIn('guessed', self.editor.position.get_text())

    def test_saving_a_copy_changes_neither_the_text_nor_a_failed_target(self):
        tab = self.open()
        self.editor.option('edit_trim', True)
        self.type(tab, 'z  \n')
        target = os.path.join(self.folder, 'copy')
        put(target, b'before')
        chooser = self.patch(Gtk, 'FileChooserNative').return_value
        chooser.run.return_value = Gtk.ResponseType.ACCEPT
        chooser.get_filename.return_value = target
        with mock.patch.object(os, 'replace', side_effect=OSError('full')):
            self.editor.save_copy()
        self.assertEqual(get(target), b'before')
        self.editor.save_copy()
        self.assertTrue(get(target).endswith(b'z\r\n'))
        self.assertTrue(tab.view.text().endswith('z  \n'))

    def test_many_replacements_are_one_change(self):
        tab = self.open()
        self.type(tab, 'a' * (editor.BULK * 2))
        self.editor.show_find(True)
        self.editor.query.set_text('a')
        self.editor.replacement.set_text('o')
        with mock.patch.object(self.editor, '_edit',
                               wraps=self.editor._edit) as edit:
            self.editor.replace_all()
        self.assertEqual(len(edit.call_args[0][1]), 1)
        self.assertNotIn('a', tab.view.text())
        self.editor.history('undo')
        self.assertIn('a' * 100, tab.view.text())

    def test_what_cannot_be_edited_is_refused_or_read_only(self):
        for data, message in ((b'\0', 'not a text'),
                              (b'x' * (textfile.MAX_LINE + 1), 'long')):
            put(self.path, data)
            failed = []
            self.editor.open(self.link, self.path, 0o100644, failed.append)
            wait(lambda: failed)
            self.assertIn(message, str(failed[0]))
        put(self.path, b'ok\n')
        tab = self.open(0o100444)
        self.assertFalse(tab.view.widget.get_editable())
        self.assertIn('Read-only', self.editor.position.get_text())

    def test_the_menu_zoom_and_go_to_line(self):
        self.open()
        self.editor.menu().destroy()
        self.editor.set_zoom(1)
        self.editor.set_zoom(0)
        with mock.patch.object(files_dialogs, 'prompt', return_value='2'):
            self.editor.go_to_line()
        self.assertIn('Line 2', self.editor.position.get_text())
        self.editor.show_all()
        helpers.pump(50)


@helpers.needs_display
@unittest.skipUnless(sshd.AVAILABLE, 'needs sshd and sftp-server')
class WithoutGtkSource(Window):
    source = False


if __name__ == '__main__':
    unittest.main()
