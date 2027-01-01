"""Transfers and changes of files, against an unprivileged sshd."""

import gzip
import io
import os
import shutil
import subprocess
import tarfile
import tempfile
import threading
import unittest
from unittest import mock

import helpers
import sshd
from ssh_sidebar_lib import command, fileops, link, names, pipes, remote
from ssh_sidebar_lib import sftp
from ssh_sidebar_lib import shellfs

NAMES = ['a b', 'q\'u"o', '-rf', 'é%;#?$(x)`y`', '*', "';touch PWNED;'"]


def put(path, data=b'x', mode=0o644):
    with open(path, 'wb') as handle:
        handle.write(data)
    os.chmod(path, mode)


def get(path):
    with open(path, 'rb') as handle:
        return handle.read()


class InPlace:
    """Writing into a file over SFTP, where no command can keep the copy."""

    def linked(self, name='f'):
        """A file with two names: it is written into, never replaced."""
        put(self.there_path(name), b'old' * 1000)
        os.link(self.there_path(name), self.there_path('other'))
        return self.there_path(name)

    def test_a_file_too_large_for_a_copy_is_not_written_into(self):
        path = self.linked()
        with mock.patch.object(remote, 'MAX_COPY', 100), \
                self.assertRaises(shellfs.NoBackup):
            self.channel().replace(path, io.BytesIO(b'new').read,
                                   uncopied=True)
        self.assertEqual(get(path), b'old' * 1000)

    def test_a_copy_that_fails_leaves_the_file_alone(self):
        path = self.linked()
        channel = self.channel()
        write = channel.client.write

        def full(target, read, *args):
            if not target.endswith('~'):
                return write(target, read, *args)
            write(target, io.BytesIO(b'part').read, *args)
            raise sftp.Error('disk full', sftp.FAILURE)

        with mock.patch.object(channel.client, 'write', full), \
                self.assertRaises(shellfs.NoBackup) as caught:
            channel.replace(path, io.BytesIO(b'new').read, uncopied=True)
        self.assertFalse(caught.exception.ask)
        self.assertEqual(get(path), b'old' * 1000)
        self.assertCountEqual(os.listdir(self.there), ['f', 'other'])

    def test_writing_without_a_copy_is_asked_for(self):
        path = self.there_path('f')
        put(path, b'old')
        os.chmod(self.there, 0o500)  # takes no new file
        self.addCleanup(os.chmod, self.there, 0o700)
        with self.assertRaises(shellfs.NoBackup) as caught:
            self.channel().replace(path, io.BytesIO(b'new').read)
        self.assertTrue(caught.exception.ask)
        self.assertEqual(get(path), b'old')
        self.channel().replace(path, io.BytesIO(b'new').read, uncopied=True)
        self.assertEqual(get(path), b'new')

    def test_cancelling_does_not_cut_a_file_being_written_into(self):
        path = self.linked()
        data = os.urandom(600000)
        cancel = threading.Event()
        channel = self.channel(cancel)
        job = fileops.Job(cancel)

        def progress(count):
            if channel.writing:
                cancel.set()
            job.add(count)

        channel.replace(path, io.BytesIO(data).read, progress)
        self.assertTrue(cancel.is_set())
        self.assertEqual(get(path), data)
        self.assertCountEqual(os.listdir(self.there), ['f', 'other'])


class Channels:
    """The same tests over SFTP and over commands."""

    mode = method = None

    @classmethod
    def setUpClass(cls):
        cls.server = sshd.Server(cls.mode)
        cls.sockets = tempfile.mkdtemp(prefix='s-', dir='/tmp')
        cls.link = {'control': os.path.join(cls.sockets, 'c'),
                    'token': 'ab' * 8}
        cls.server.master(cls.link['control'])

    @classmethod
    def tearDownClass(cls):
        cls.server.close()
        shutil.rmtree(cls.sockets)

    def setUp(self):
        super().setUp()
        self.there = tempfile.mkdtemp(dir=self.server.home)
        self.here = os.path.join(self.folder, 'here')
        os.mkdir(self.here)

    def there_path(self, *parts):
        return os.path.join(self.there, *parts)

    def here_path(self, *parts):
        return os.path.join(self.here, *parts)

    def channel(self, cancel=None):
        found = remote.Remote(self.link, cancel)
        self.addCleanup(found.client.close)
        return found

    def test_commands_and_files_start_in_the_test_home(self):
        channel = self.channel()
        self.assertEqual(channel.home(), os.path.realpath(self.server.home))
        out = shellfs.run(self.link, 'pwd\n')
        self.assertEqual(out.decode().strip(),
                         os.path.realpath(self.server.home))

    def upload_over(self, name, resume=True):
        job = fileops.Job()
        fileops.upload(self.channel(), [self.here_path(name)], self.there,
                       job, {name}, resume)
        return job

    def test_an_upload_resumes_where_it_stopped(self):
        data = os.urandom(300000)
        put(self.here_path('big'), data)
        put(self.there_path('big'), data[:100000])
        job = self.upload_over('big')
        self.assertEqual(get(self.there_path('big')), data)
        self.assertEqual((job.had, job.bytes), (100000, 200000))

    def test_a_different_start_is_not_resumed(self):
        put(self.here_path('a'), b'mine, longer')
        put(self.there_path('a'), b'theirs')
        job = self.upload_over('a')
        self.assertEqual(get(self.there_path('a')), b'theirs')
        self.assertEqual(job.differs, [(self.here_path('a'),
                                        self.there_path('a'))])
        fileops.upload_again(self.channel(), job.differs, fileops.Job())
        self.assertEqual(get(self.there_path('a')), b'mine, longer')

    def test_an_upload_never_writes_through_a_link(self):
        outside = tempfile.mkdtemp(dir=self.server.home)
        put(os.path.join(outside, 'victim'), b'keep')
        put(self.here_path('top'), b'new')
        os.symlink(os.path.join(outside, 'victim'), self.there_path('top'))
        os.mkdir(self.here_path('d'))
        put(self.here_path('d', 'x'), b'new')
        os.mkdir(self.there_path('d'))
        os.symlink(os.path.join(outside, 'victim'), self.there_path('d', 'x'))
        os.mkdir(self.here_path('e'))
        put(self.here_path('e', 'y'), b'new')
        os.symlink(outside, self.there_path('e'))
        job = fileops.Job()
        fileops.upload(self.channel(),
                       [self.here_path(n) for n in ('top', 'd', 'e')],
                       self.there, job, {'top', 'd', 'e'})
        self.assertEqual(get(os.path.join(outside, 'victim')), b'keep')
        self.assertEqual(os.listdir(outside), ['victim'])
        self.assertEqual([r for r, _n in job.skipped], ['linktarget'] * 3)
        self.assertIn('→ ' + outside, job.skipped[-1][1])

    def test_downloads_are_no_more_open_than_on_the_server(self):
        put(self.there_path('secret'), b's', 0o600)
        put(self.there_path('tool'), b't', 0o755)
        channel = self.channel()
        paths = [self.there_path(n) for n in ('secret', 'tool')]
        fileops.download(channel, paths, self.here, fileops.Job())
        self.assertEqual(
            [os.stat(self.here_path(n)).st_mode & 0o777
             for n in ('secret', 'tool')], [0o600, 0o644])
        output = self.here_path('out.tar.gz')
        fileops.targz(channel, self.there, ['secret'], output, fileops.Job())
        self.assertEqual(os.stat(output).st_mode & 0o777, 0o600)

    def test_a_short_download_is_not_taken_for_the_file(self):
        put(self.there_path('a'), b'0123456789')
        channel = self.channel()
        with mock.patch.object(channel, 'read',
                               lambda path, write: write(b'0123')):
            with self.assertRaisesRegex(OSError, 'complete'):
                fileops.download(channel, [self.there_path('a')], self.here,
                                 fileops.Job())
        self.assertEqual(os.listdir(self.here), [])

    def test_the_space_is_checked_before_downloading(self):
        put(self.there_path('a'), b'0123456789')
        with mock.patch.object(fileops.shutil, 'disk_usage') as usage:
            usage.return_value.free = 5
            with self.assertRaises(fileops.NoSpace):
                fileops.download(self.channel(), [self.there_path('a')],
                                 self.here, fileops.Job())
        self.assertEqual(os.listdir(self.here), [])

    @unittest.skipIf(os.getuid() == 0, 'root reads everything')
    def test_an_unreadable_file_does_not_lose_the_others(self):
        os.mkdir(self.there_path('d'))
        put(self.there_path('d', 'open'), b'o')
        put(self.there_path('d', 'shut'), b's', 0)
        job = fileops.Job()
        fileops.download(self.channel(), [self.there_path('d')], self.here,
                         job)
        self.assertEqual(os.listdir(self.here_path('d')), ['open'])
        self.assertEqual([r for r, _n in job.skipped], ['unreadable'])
        job = fileops.Job()
        output = self.here_path('out.tar.gz')
        fileops.targz(self.channel(), self.there, ['d'], output, job)
        with tarfile.open(output) as archive:
            self.assertIn('d/open', archive.getnames())
        self.assertEqual([r for r, _n in job.skipped], ['unreadable'])

    def test_a_move_onto_what_appeared_is_skipped(self):
        channel, job = self.channel(), fileops.Job()
        with mock.patch.object(channel, 'rename',
                               side_effect=shellfs.Exists('there')):
            fileops.move(channel, [self.there_path('a')],
                         self.there_path('d'), job)
        self.assertEqual(job.skipped, [('exists', 'a')])

    def test_the_permissions_of_a_link_are_not_changed(self):
        put(self.there_path('real'), b'r', 0o600)
        os.symlink('real', self.there_path('ln'))
        with self.assertRaises(OSError):
            self.channel().chmod(self.there_path('ln'), 0o777)
        self.assertEqual(os.stat(self.there_path('real')).st_mode & 0o777,
                         0o600)

    def test_the_owner_is_read_and_changed_never_through_a_link(self):
        os.mkdir(self.there_path('d'))
        put(self.there_path('d', '-rf'))
        os.symlink('/etc/passwd', self.there_path('d', 'ln'))
        channel = self.channel()
        user, group, named = channel.ownership(self.there_path('d'))
        self.assertTrue(user and group)
        self.assertEqual(named, self.mode != 'onlysftp')
        job = fileops.Job()
        # To oneself: allowed without root, and anything followed would fail
        fileops.chown(channel, [self.there_path('d')], str(os.getuid()),
                      str(os.getgid()), True, job)
        self.assertEqual(job.skipped, [])

    def test_only_accounts_are_accepted_as_owner(self):
        channel = self.channel()
        put(self.there_path('a'))
        for user, group in (('-R', ''), ('a:b', ''), ('', 'x y'),
                            ('$(id)', ''), ('', '')):
            with self.assertRaises(ValueError):
                channel.chown(self.there_path('a'), user, group)

    @unittest.skipIf(os.getuid() == 0, 'root may give files away')
    def test_a_refused_change_of_owner_is_an_error(self):
        put(self.there_path('a'))
        with self.assertRaises(OSError):
            self.channel().chown(self.there_path('a'), '0', '')

    def test_new_contents_keep_the_file_as_it_was(self):
        put(self.there_path('real'), b'old', 0o640)
        os.symlink('real', self.there_path('ln'))
        parts = [b'new', b'']
        self.channel().replace(self.there_path('ln'),
                               lambda count: parts.pop(0) if parts else b'')
        self.assertTrue(os.path.islink(self.there_path('ln')))
        self.assertEqual(get(self.there_path('real')), b'new')
        self.assertEqual(os.stat(self.there_path('real')).st_mode & 0o777,
                         0o640)
        self.assertCountEqual(os.listdir(self.there), ['real', 'ln'])

    def test_saving_keeps_what_else_the_file_is(self):
        target = self.there_path('conf')
        put(target, b'old', 0o640)
        os.link(target, self.there_path('hard'))
        commands = self.mode != 'onlysftp'
        try:
            os.setxattr(target, 'user.mark', b'kept')
        except OSError:
            commands = False  # no attributes on this file system
        parts = [b'new', b'']
        inode = os.stat(target).st_ino
        self.channel().replace(target,
                               lambda count: parts.pop(0) if parts else b'')
        self.assertEqual(get(self.there_path('hard')), b'new')
        self.assertEqual(os.stat(target).st_ino, inode)
        if commands:
            self.assertEqual(os.getxattr(target, 'user.mark'), b'kept')
        self.assertCountEqual(os.listdir(self.there), ['conf', 'hard'])
        channel = self.channel()._commands()
        if channel:  # a write that fails leaves the file as it was
            with self.assertRaisesRegex(OSError, 'as it was'):
                channel.install(self.there_path('gone'), target, 0o640)
            self.assertEqual(get(target), b'new')
            self.assertCountEqual(os.listdir(self.there), ['conf', 'hard'])

    def parts(self, data):
        rest = [data]

        def read(count):
            part, rest[0] = rest[0][:count], rest[0][count:]
            return part

        return read

    def test_a_writable_file_in_a_folder_that_takes_none_is_saved(self):
        os.mkdir(self.there_path('locked'))
        target = self.there_path('locked', 'conf')
        put(target, b'old', 0o644)
        os.chmod(self.there_path('locked'), 0o500)
        self.addCleanup(os.chmod, self.there_path('locked'), 0o700)
        # Without commands no copy can be kept there: only if allowed
        self.channel().replace(target, self.parts(b'new'),
                               uncopied=self.mode == 'onlysftp')
        self.assertEqual(get(target), b'new')
        self.assertEqual(os.listdir(self.there_path('locked')), ['conf'])

    def test_a_write_cut_short_says_where_the_old_contents_are(self):
        if self.mode != 'onlysftp':
            self.skipTest('with commands the old contents are put back')
        target = self.there_path('conf')
        put(target, b'old')
        os.link(target, self.there_path('hard'))  # written in place
        channel = self.channel()
        write = channel.client.write

        def cut(path, read, *args):
            if path == target:
                write(path, self.parts(b'ha'), *args)
                raise OSError('the connection was lost')
            return write(path, read, *args)

        with mock.patch.object(channel.client, 'write', cut):
            with self.assertRaisesRegex(shellfs.Incomplete, 'ssh-sidebar'):
                channel.replace(target, self.parts(b'newer'))
        backup, = [n for n in os.listdir(self.there) if n.endswith('~')]
        self.assertEqual(get(self.there_path(backup)), b'old')

    def test_uploading_over_a_file_keeps_what_it_is(self):
        put(self.there_path('a'), b'old', 0o640)
        os.link(self.there_path('a'), self.there_path('hard'))
        put(self.here_path('a'), b'new contents', 0o600)
        job = self.upload_over('a', resume=False)
        self.assertEqual(get(self.there_path('hard')), b'new contents')
        self.assertEqual(os.stat(self.there_path('a')).st_mode & 0o777, 0o640)
        self.assertEqual(job.bytes, len(b'new contents'))

    def test_the_tree_is_checked_again_before_a_change_of_owner(self):
        os.mkdir(self.there_path('dir'))
        channel = self.channel()
        if channel._commands():
            self.skipTest('chown -R -P does it there')
        listdir = channel.client.listdir

        def swapped(path):
            found = listdir(path)
            os.rmdir(self.there_path('dir'))
            os.symlink('/', self.there_path('dir'))
            return found

        with mock.patch.object(channel.client, 'listdir', swapped):
            with self.assertRaisesRegex(OSError, 'replaced'):
                channel.chown(self.there_path('dir'), str(os.getuid()), '',
                              recursive=True)

    def test_names_are_never_read_as_commands(self):
        channel = self.channel()
        self.assertEqual(channel.method, self.method)
        for name in NAMES + ['nl\nx']:
            put(self.here_path(name))
        job = fileops.Job()
        fileops.upload(channel, [self.here_path(n) for n in os.listdir(
            self.here)], self.there, job)
        self.assertCountEqual(os.listdir(self.there), NAMES + ['nl\nx'])
        self.assertCountEqual([e.name for e in channel.list(self.there)],
                              NAMES + ['nl\nx'])
        os.mkdir(self.here_path('back'))
        fileops.download(channel, [self.there_path(n) for n in os.listdir(
            self.there)], self.here_path('back'), job)
        self.assertCountEqual(os.listdir(self.here_path('back')), NAMES)
        self.assertEqual([reason for reason, _n in job.skipped], ['name'])
        channel.mkdir(self.there_path('to'))
        fileops.move(channel, [self.there_path(n) for n in NAMES],
                     self.there_path('to'), job)
        fileops.delete(channel, [self.there_path('to', n) for n in NAMES], job)
        self.assertEqual(os.listdir(self.there_path('to')), [])
        self.assertNotIn('PWNED', os.listdir(self.server.home))

    def test_trees_are_copied_without_links(self):
        os.makedirs(self.there_path('t', 'in'))
        data = os.urandom(3 * 1024 * 1024 + 5)
        put(self.there_path('t', 'in', 'big'), data, 0o755)
        os.symlink('/etc/hostname', self.there_path('t', 'link'))
        os.mkfifo(self.there_path('t', 'pipe'))
        job = fileops.Job()
        fileops.download(self.channel(), [self.there_path('t')], self.here, job)
        self.assertEqual(get(self.here_path('t', 'in', 'big')), data)
        self.assertEqual(os.listdir(self.here_path('t')), ['in'])
        self.assertCountEqual(
            job.skipped, [('link', 'link'), ('special', 'pipe')])
        self.assertFalse(os.stat(self.here_path('t', 'in', 'big')).st_mode
                         & 0o111, 'a download is never executable')

    def test_links_of_this_computer_are_not_followed(self):
        outside = os.path.join(self.folder, 'outside')
        os.mkdir(outside)
        put(os.path.join(outside, 'keep'), b'keep')
        os.makedirs(self.there_path('t', 'dir'))
        put(self.there_path('t', 'dir', 'keep'), b'new')
        put(self.there_path('t', 'file'), b'new')
        os.mkdir(self.here_path('t'))
        os.symlink(outside, self.here_path('t', 'dir'))
        os.symlink(os.path.join(outside, 'keep'), self.here_path('t', 'file'))
        job = fileops.Job()
        fileops.download(self.channel(), [self.there_path('t')], self.here,
                         job, replace={'t'})
        self.assertEqual(os.listdir(outside), ['keep'])
        self.assertEqual(get(os.path.join(outside, 'keep')), b'keep')
        self.assertEqual(get(self.here_path('t', 'file')), b'new')
        self.assertIn(('exists', 'dir'), job.skipped)

    def test_nothing_is_replaced_without_being_named(self):
        channel = self.channel()
        put(self.there_path('a'), b'there')
        put(self.here_path('a'), b'here')
        job = fileops.Job()
        fileops.upload(channel, [self.here_path('a')], self.there, job)
        fileops.download(channel, [self.there_path('a')], self.here, job)
        self.assertEqual(get(self.there_path('a')), b'there')
        self.assertEqual(get(self.here_path('a')), b'here')
        self.assertEqual(job.skipped, [('exists', 'a')] * 2)
        with self.assertRaises(FileExistsError):
            put(self.there_path('b'))
            channel.rename(self.there_path('b'), self.there_path('a'))
        fileops.upload(channel, [self.here_path('a')], self.there, job,
                       replace={'a'})
        self.assertEqual(get(self.there_path('a')), b'here')

    def test_deleting_does_not_follow_links(self):
        outside = tempfile.mkdtemp(dir=self.server.home)
        put(os.path.join(outside, 'keep'))
        os.mkdir(self.there_path('d'))
        os.symlink(outside, self.there_path('d', 'link'))
        os.symlink(outside, self.there_path('top'))
        channel = self.channel()
        entry = [e for e in channel.list(self.there) if e.name == 'top'][0]
        self.assertTrue(entry.is_link and entry.is_dir)
        fileops.delete(channel, [self.there_path('d'), self.there_path('top')],
                       fileops.Job())
        self.assertEqual(os.listdir(self.there), [])
        self.assertEqual(os.listdir(outside), ['keep'])

    def test_permissions_and_stat(self):
        put(self.there_path('a'))
        channel = self.channel()
        channel.chmod(self.there_path('a'), 0o4711)
        self.assertEqual(channel.stat(self.there_path('a')).mode & 0o7777,
                         0o4711)
        self.assertIsNone(channel.stat(self.there_path('none')))

    def test_tar_gz(self):
        os.makedirs(self.there_path('-d', 'in'))
        put(self.there_path('-d', 'in', 'a b'), b'data')
        output = self.here_path('out.tar.gz')
        fileops.targz(self.channel(), self.there, ['-d'], output,
                      fileops.Job())
        with tarfile.open(output) as archive:
            self.assertEqual(archive.extractfile('-d/in/a b').read(), b'data')
        self.assertEqual(os.listdir(self.here), ['out.tar.gz'])

    def test_a_cancelled_save_leaves_the_file_and_nothing_else(self):
        put(self.there_path('f'), b'old')
        cancel = threading.Event()
        job = fileops.Job(cancel)
        seen = [0]

        def progress(count):
            seen[0] += count
            if seen[0] > 100000:
                cancel.set()
            job.add(count)

        with self.assertRaises(pipes.Cancelled):
            self.channel(cancel).replace(
                self.there_path('f'), io.BytesIO(bytes(2000000)).read,
                progress)
        self.assertEqual(get(self.there_path('f')), b'old')
        self.assertEqual(os.listdir(self.there), ['f'])

    def test_a_tar_gz_too_large_or_cancelled_is_dropped(self):
        put(self.there_path('a'), os.urandom(100000))
        output = self.here_path('o.tgz')
        if self.mode != 'onlysftp':  # made by the server
            with mock.patch.object(fileops, 'MAX_ARCHIVE', 1000), \
                    self.assertRaisesRegex(OSError, 'more than'):
                fileops.targz(self.channel(), self.there, ['a'], output,
                              fileops.Job())
        cancel = threading.Event()
        cancel.set()
        put(self.here_path('z'), gzip.compress(b'x' * 100))
        with self.assertRaises(pipes.Cancelled):
            fileops._whole(self.here_path('z'), fileops.Job(cancel))
        self.assertEqual(os.listdir(self.here), ['z'])

    def test_a_tar_gz_is_only_made_there_of_the_folder_sftp_shows(self):
        put(self.there_path('a'), b'a')
        output = self.here_path('o.tgz')
        channel = self.channel()
        job = fileops.Job()
        with mock.patch.object(remote.Remote, '_trusted', return_value=None):
            fileops.targz(channel, self.there, ['a'], output, job)
        with tarfile.open(output) as archive:
            self.assertEqual(archive.getnames(), ['a'])
        self.assertEqual(job.server_made, channel.method == 'shell')

    def test_cancelling_leaves_no_partial_download(self):
        put(self.there_path('big'), bytes(4 * 1024 * 1024))
        put(self.here_path('up'), bytes(4 * 1024 * 1024))
        for transfer in ('download', 'upload', 'targz'):
            cancel = threading.Event()
            job = fileops.Job(cancel, lambda j: j.bytes and cancel.set())
            with self.subTest(transfer), self.assertRaises(pipes.Cancelled):
                channel = self.channel(cancel)
                if transfer == 'download':
                    fileops.download(channel, [self.there_path('big')],
                                     self.here, job)
                elif transfer == 'upload':
                    fileops.upload(channel, [self.here_path('up')],
                                   self.there, job)
                else:
                    fileops.targz(channel, self.there, ['big'],
                                  self.here_path('o.tgz'), job)
        self.assertEqual(os.listdir(self.here), ['up'])
        # What was sent stays on the server, to be resumed
        self.assertCountEqual(os.listdir(self.there), ['big', 'up'])


@unittest.skipUnless(sshd.AVAILABLE, 'needs sshd and sftp-server')
class OverSftp(Channels, helpers.TestCase):
    mode = method = 'sftp'

    def test_commands_are_only_used_on_the_files_sftp_shows(self):
        os.makedirs(self.there_path('d', 'sub'))
        put(self.there_path('d', 'sub', 'f'))
        channel = self.channel()
        user = str(os.getuid())
        run = shellfs.Client._run

        def elsewhere(client, script, **values):  # a root of its own
            if script.startswith('[ -f '):
                raise shellfs.Error('not there', 2)
            return run(client, script, **values)

        with mock.patch.object(shellfs.Client, '_run', elsewhere), \
                mock.patch.object(shellfs.Client, 'remove_tree') as tree, \
                mock.patch.object(shellfs.Client, 'chown') as owner:
            self.assertFalse(channel.ownership(self.there_path('d'))[2])
            channel.chown(self.there_path('d'), user, '', True)
            channel.remove(self.there_path('d'))
        tree.assert_not_called()
        owner.assert_not_called()
        self.assertEqual(os.listdir(self.there), [])

    def test_where_the_shell_sees_them_commands_are_used(self):
        os.makedirs(self.there_path('d', 'sub'))
        channel = self.channel()
        with mock.patch.object(shellfs.Client, 'chown') as owner, \
                mock.patch.object(shellfs.Client, 'remove_tree') as tree:
            channel.chown(self.there_path('d'), 'me', '', True)
            channel.remove(self.there_path('d'))
        owner.assert_called_once()
        tree.assert_called_once()
        self.assertEqual(os.listdir(self.there_path('d')), ['sub'])

    def test_a_save_never_writes_a_file_sftp_does_not_show(self):
        put(self.there_path('f'), b'old')
        run = shellfs.Client._run

        def elsewhere(client, script, **values):  # a root of its own
            if script.startswith('[ -f '):
                raise shellfs.Error('not there', 2)
            return run(client, script, **values)

        with mock.patch.object(shellfs.Client, '_run', elsewhere), \
                mock.patch.object(shellfs.Client, 'install') as install, \
                mock.patch.object(shellfs.Client, 'digest') as digest:
            self.channel().replace(self.there_path('f'),
                                   io.BytesIO(b'new').read)
            self.channel().digest(self.there_path('f'), 3)
        install.assert_not_called()
        digest.assert_not_called()
        self.assertEqual(get(self.there_path('f')), b'new')

    def test_in_a_folder_that_takes_none_the_contents_have_to_agree(self):
        os.mkdir(self.there_path('locked'))
        target = self.there_path('locked', 'f')
        put(target, b'old')
        os.chmod(self.there_path('locked'), 0o500)
        self.addCleanup(os.chmod, self.there_path('locked'), 0o700)
        with mock.patch.object(shellfs.Client, 'digest',
                               return_value='other'), \
                self.assertRaises(shellfs.NoBackup):
            self.channel().replace(target, io.BytesIO(b'new').read)
        self.assertEqual(get(target), b'old')
        self.channel().replace(target, io.BytesIO(b'new').read)
        self.assertEqual(get(target), b'new')

    def test_cancelling_during_the_install_still_writes_the_whole(self):
        put(self.there_path('f'), b'old')
        cancel = threading.Event()
        install = shellfs.Client.install

        def cancelled(client, *args):
            cancel.set()
            return install(client, *args)

        with mock.patch.object(shellfs.Client, 'install', cancelled):
            self.channel(cancel).replace(self.there_path('f'),
                                         io.BytesIO(b'new').read)
        self.assertEqual(get(self.there_path('f')), b'new')
        self.assertEqual(os.listdir(self.there), ['f'])

    def test_with_nowhere_for_a_copy_the_write_is_asked_for(self):
        put(self.there_path('f'), b'old')
        with mock.patch.object(shellfs.Client, 'scratch', return_value=None):
            with self.assertRaises(shellfs.NoBackup):
                self.channel().replace(self.there_path('f'),
                                       io.BytesIO(b'new').read)
            self.assertEqual(get(self.there_path('f')), b'old')
            self.channel().replace(self.there_path('f'),
                                   io.BytesIO(b'new').read, uncopied=True)
        self.assertEqual(get(self.there_path('f')), b'new')

    def test_the_connection_ending_is_reported(self):
        control = os.path.join(self.sockets, 'gone')
        master = self.server.master(control)
        connection = {'control': control, 'token': 'x'}
        self.assertTrue(link.alive(connection))
        master.terminate()
        master.wait()
        with self.assertRaises(remote.Gone):
            remote.Remote(connection)
        self.assertNotIn('method', connection)

    def test_a_client_never_connects_by_itself(self):
        done = subprocess.run(
            link.exec_command({'control': self.sockets + '/none'}, 'true'),
            capture_output=True, timeout=30)
        self.assertNotEqual(done.returncode, 0)

    def test_the_shell_reports_its_folder(self):
        token = 'cd' * 8
        odd = os.path.join(self.there, 'sp é%;#?')
        os.mkdir(odd)
        put(os.path.join(self.server.home, '.bashrc'),
            b'PROMPT_COMMAND="echo user-hook"\n')
        self.addCleanup(os.remove, os.path.join(self.server.home, '.bashrc'))
        done = subprocess.run(
            ['ssh', '-tt', *self.server.options(), '127.0.0.1',
             command.following('export FROM_AFTER=yes', token)],
            input=("cd '%s'\necho $FROM_AFTER\nexit\n" % odd).encode(),
            capture_output=True, timeout=30,
            env=dict(os.environ, TERM='xterm'))
        output = done.stdout.decode('utf-8', 'replace')
        uris = [part.split('\x07')[0] for part in output.split('\x1b]7;')[1:]]
        self.assertTrue(uris, output)
        self.assertEqual(link.folder_of({'token': token}, uris[-1]), odd)
        self.assertIsNone(link.folder_of({'token': 'other'}, uris[-1]))
        self.assertIn('user-hook', output)
        self.assertIn('yes\r\nuser-hook', output)  # after_command ran


@unittest.skipUnless(sshd.AVAILABLE, 'needs sshd and sftp-server')
class OverCommands(Channels, helpers.TestCase):
    mode, method = 'noftp', 'shell'


@unittest.skipUnless(sshd.AVAILABLE, 'needs sshd and sftp-server')
class SftpOnlyAccount(InPlace, Channels, helpers.TestCase):
    """The same, where no command runs: tar.gz is made here."""

    mode, method = 'onlysftp', 'sftp'

    def test_commands_and_files_start_in_the_test_home(self):
        self.assertEqual(self.channel().home(),
                         os.path.realpath(self.server.home))

    def test_commands_are_not_run(self):
        with self.assertRaises(shellfs.NoShell):
            shellfs.run(self.link, 'true\n')


class Disk(helpers.TestCase):
    def test_names_too_long_to_be_real_are_left_out_or_cut(self):
        self.assertFalse(names.listable('x' * 2000))
        self.assertTrue(names.listable('x' * 300))
        self.assertEqual(len(names.short('x' * 300)), names.MAX_SHOWN + 1)
        self.assertEqual(names.shown('a\u3164\u2800\ufe0f'),
                         'a\\u3164\\u2800\\ufe0f')

    def test_folders_without_end_are_stopped(self):
        channel = mock.Mock()
        folder = remote.Entry('d', 0o40755, 0, 0, True, False)
        channel.stat.return_value = folder
        channel.list.return_value = [folder]
        with mock.patch.object(fileops, 'MAX_FILES', 10), \
                self.assertRaisesRegex(OSError, 'too many'):
            fileops.download(channel, ['/srv/d'], self.folder, fileops.Job())
        job = fileops.Job()
        with mock.patch.object(fileops, 'MAX_FILES', 3), \
                self.assertRaisesRegex(OSError, 'too many'):
            for _ in range(5):
                job.folder()

    def test_impossible_attributes_of_a_listing_are_refused(self):
        client = shellfs.Client({})
        for line in (b'@644 -1 1 f f', b'@644 %d 1 f f' % 2 ** 63,
                     b'@77777 1 1 f f', b'@644 1 inf f f',
                     b'81a4 -5 1 0', b'fffff 1 1 0'):
            with self.subTest(line), \
                    mock.patch.object(client, '_run',
                                      return_value=line + b'\0x\0'), \
                    self.assertRaisesRegex(shellfs.Error, 'invalid'):
                client.listdir('/x')


    def test_a_server_name_cannot_leave_the_folder(self):
        channel = mock.Mock()
        channel.stat.return_value = remote.Entry('d', 0o40755, 0, 0, True,
                                                 False)
        channel.list.return_value = [
            remote.Entry(name, 0o100644, 1, 0, False, False)
            for name in ('../up', '/etc/x', '..', 'a\nb')]
        job = fileops.Job()
        fileops.download(channel, ['/srv/d'], self.folder, job)
        channel.read.assert_not_called()
        self.assertEqual(os.listdir(os.path.join(self.folder, 'd')), [])
        self.assertEqual(len(job.skipped), 4)

    def test_a_file_that_never_ends_is_stopped(self):
        channel = mock.Mock()
        channel.stat.return_value = remote.Entry('a', 0o100644, 10, 0, False,
                                                 False)

        def endless(_path, write):
            while True:
                write(bytes(1024))

        channel.read.side_effect = endless
        with mock.patch.object(fileops, 'GROWTH', 4096), \
                self.assertRaises(OSError):
            fileops.download(channel, ['/a'], self.folder, fileops.Job())
        self.assertEqual(os.listdir(self.folder), [])


@unittest.skipUnless(sshd.AVAILABLE, 'needs sshd and sftp-server')
class Channel(helpers.TestCase):
    def test_a_refused_channel_does_not_give_up_on_sftp(self):
        server = sshd.Server('sftp', 'MaxSessions 0')
        self.addCleanup(server.close)
        sockets = tempfile.mkdtemp(prefix='s-', dir='/tmp')
        self.addCleanup(shutil.rmtree, sockets)
        connection = {'control': os.path.join(sockets, 'c'), 'token': 'ab'}
        server.master(connection['control'])
        with self.assertRaises(remote.Refused):
            remote.Remote(connection)
        self.assertNotIn('method', connection)

    def test_a_passing_failure_does_not_give_up_on_sftp(self):
        connection = {'control': '/nowhere', 'token': 'ab'}
        failure = sftp.Unavailable(1, 'something passing')
        with mock.patch.object(link, 'alive', return_value=True), \
                mock.patch.object(sftp, 'Client', side_effect=failure):
            with self.assertRaises(sftp.Unavailable):
                remote.Remote(connection)
        self.assertNotIn('method', connection)


if __name__ == '__main__':
    unittest.main()
