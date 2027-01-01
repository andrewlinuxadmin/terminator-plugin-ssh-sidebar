"""The SFTP client, against OpenSSH's server by a pipe and a hostile one."""

import os
import sys
import threading
import unittest
from unittest import mock

import helpers
import sshd
from ssh_sidebar_lib import names, pipes, remote, sftp, shellfs

HOSTILE = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                       'hostile_sftp.py')


def source(data):
    position = [0]

    def read(count):
        chunk = data[position[0]:position[0] + count]
        position[0] += len(chunk)
        return chunk
    return read


@unittest.skipUnless(sshd.SFTP_SERVER, 'needs sftp-server')
class Protocol(helpers.TestCase):
    def setUp(self):
        super().setUp()
        self.client = sftp.Client([sshd.SFTP_SERVER, '-d', self.folder])
        self.addCleanup(self.client.close)

    def path(self, name):
        return os.path.join(self.folder, name)

    def read(self, name):
        data = bytearray()
        self.client.read(self.path(name), data.extend)
        return bytes(data)

    def test_writes_and_reads_large_and_empty_files(self):
        for size in (0, 1, sftp.CHUNK, 3 * sftp.CHUNK * sftp.WINDOW + 7):
            data = os.urandom(size)
            self.client.write(self.path('f%d' % size), source(data), 0o640,
                              True)
            self.assertEqual(self.read('f%d' % size), data)
            self.assertEqual(self.client.stat(self.path('f%d' % size))[1],
                             size)

    def test_difficult_names(self):
        wanted = ['a b', 'q\'u"o', '-rf', 'é%;#?$(x)`y`', 'nl\nx',
                  os.fsdecode(b'not\xffutf8')]
        for name in wanted:
            self.client.write(self.path(name), source(b'x'), 0o600, True)
        found = [n for n, _a in self.client.listdir(self.folder)
                 if n not in ('.', '..')]
        self.assertCountEqual(found, wanted)
        self.assertCountEqual(os.listdir(self.folder), wanted)

    def test_a_new_file_never_replaces_one(self):
        with open(self.path('a'), 'w') as handle:
            handle.write('keep')
        with self.assertRaises(sftp.Error):
            self.client.write(self.path('a'), source(b'new'), 0o600, True)
        with open(self.path('b'), 'w') as handle:
            handle.write('also')
        with self.assertRaises(sftp.Error):
            self.client.rename(self.path('b'), self.path('a'))
        self.assertEqual(self.read('a'), b'keep')

    def test_overwriting_keeps_the_permissions(self):
        with open(self.path('a'), 'w') as handle:
            handle.write('longer text')
        os.chmod(self.path('a'), 0o750)
        self.client.write(self.path('a'), source(b'new'), 0o600, False)
        self.assertEqual(self.read('a'), b'new')
        self.assertEqual(os.stat(self.path('a')).st_mode & 0o777, 0o750)

    def test_folders_and_links(self):
        self.client.mkdir(self.path('d'))
        os.symlink('d', self.path('l'))
        self.assertTrue(sftp.is_dir(self.client.stat(self.path('l'))[0]))
        self.assertFalse(
            sftp.is_dir(self.client.stat(self.path('l'), False)[0]))
        self.client.rmdir(self.path('d'))
        self.client.remove(self.path('l'))
        self.assertEqual(os.listdir(self.folder), [])
        with self.assertRaises(sftp.Error) as raised:
            self.client.stat(self.path('d'))
        self.assertEqual(raised.exception.code, sftp.NO_SUCH_FILE)


class Hostile(helpers.TestCase):
    def client(self, how, cancel=None):
        client = sftp.Client([sys.executable, HOSTILE, how], cancel)
        self.addCleanup(client.close)
        return client

    def test_long_listing_lines_are_not_kept(self):
        found = self.client('long_lines')._listing('/x')
        self.assertEqual(len(found), 8)
        self.assertFalse(any(line for _name, line, _attributes in found))

    def test_a_file_that_never_ends_is_not_copied_into_memory(self):
        channel = remote.Remote.__new__(remote.Remote)
        channel.client, channel.cancel = self.client('forever'), None
        channel.method, channel.link = 'sftp', {}
        with mock.patch.object(remote, 'GROWTH', 100000), \
                self.assertRaises(shellfs.NoBackup):
            channel._in_place('/x~', '/x', source(b'new'), False, 10)

    def test_a_huge_packet_is_refused_before_it_is_read(self):
        with self.assertRaises(sftp.Error):
            self.client('huge')

    def test_invalid_answers_are_refused(self):
        for how in ('short', 'wrong_id'):
            with self.subTest(how), self.assertRaises(sftp.Error):
                self.client(how).realpath('.')

    def test_an_endless_listing_stops(self):
        with self.assertRaises(sftp.Error):
            self.client('endless').listdir('/')

    def test_more_data_than_asked_is_refused(self):
        with self.assertRaises(sftp.Error):
            self.client('too_much').read('/x', lambda data: None)

    def test_a_silent_server_can_be_cancelled(self):
        cancel = threading.Event()
        client = self.client('silent', cancel)
        threading.Timer(0.2, cancel.set).start()
        with self.assertRaises(pipes.Cancelled):
            client.realpath('.')

    def test_a_silent_server_times_out(self):
        client = self.client('silent')
        client.pipes.idle = 0.3
        with self.assertRaises(pipes.Timeout):
            client.realpath('.')

    def test_names_a_folder_cannot_hold_are_left_out(self):
        channel = remote.Remote.__new__(remote.Remote)
        channel.client, channel.method = self.client('names'), 'sftp'
        found = [e.name for e in channel.list('/srv')]
        self.assertCountEqual(
            found, ['ok', '\x1b[2J', '.hidden', os.fsdecode(b'\xff')])


class Names(helpers.TestCase):
    def test_only_harmless_names_are_created_here(self):
        for name in ('a b', '-x', '.bashrc', 'é', 'a\\b'):
            self.assertTrue(names.safe(name), name)
        for name in ('', '.', '..', 'a/b', '/a', 'a\0', 'a\nb', 'a\x1b',
                     'a\x7f', 'a\x9b', 'x' * 256):
            self.assertFalse(names.safe(name), repr(name))

    def test_nothing_invisible_is_shown(self):
        shown = names.shown('a\x1b\n‮txt.exe​\udcff é')
        self.assertEqual(shown, 'a\\x1b\\x0a\\u202etxt.exe\\u200b\\xff é')
        shown.encode()  # Gtk refuses surrogates

    def test_the_root_and_relative_paths_are_never_changed(self):
        for path in ('/', '//', '', 'a', '/a/..', '/a/./b', '/a\0'):
            with self.subTest(path), self.assertRaises(ValueError):
                names.check_path(path)
        self.assertEqual(names.check_path('/a/b'), '/a/b')


if __name__ == '__main__':
    unittest.main()
