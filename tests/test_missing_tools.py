"""Servers that do not have what the plugin would run there."""

import hashlib
import io
import os
import shutil
import subprocess
import tarfile
import tempfile
import unittest

import helpers
import sshd

from ssh_sidebar_lib import command, fileops, link, remote, shellfs


def put(path, data, mode=0o644):
    with open(path, 'wb') as handle:
        handle.write(data)
    os.chmod(path, mode)


def get(path):
    with open(path, 'rb') as handle:
        return handle.read()


class Lacking:
    """A server whose commands come from a folder the test empties."""

    mode = method = None

    @classmethod
    def setUpClass(cls):
        cls.server = sshd.Server(cls.mode, path=True)
        cls.sockets = tempfile.mkdtemp(prefix='s-', dir='/tmp')
        cls.control = os.path.join(cls.sockets, 'c')
        cls.server.master(cls.control)

    @classmethod
    def tearDownClass(cls):
        cls.server.close()
        shutil.rmtree(cls.sockets)

    def setUp(self):
        super().setUp()
        self.addCleanup(self.server.restore)
        self.link = {'control': self.control, 'token': 'ab' * 8}
        self.there = tempfile.mkdtemp(dir=self.server.home)
        self.here = os.path.join(self.folder, 'here')
        os.mkdir(self.here)
        os.mkdir(self.at('d'))
        put(self.at('d', 'in'), b'inside')
        put(self.at('f'), b'old contents')

    def at(self, *parts):
        return os.path.join(self.there, *parts)

    def hide(self, *names):
        self.server.hide(*names)

    def channel(self):
        found = remote.Remote(self.link)
        self.assertEqual(found.method, self.method)
        self.addCleanup(found.client.close)
        return found

    def lacks(self, tool, action, *args, **kwargs):
        with self.assertRaises(shellfs.Lacking) as raised:
            action(*args, **kwargs)
        self.assertEqual(raised.exception.tool, tool)
        self.assertIn('"%s"' % tool, str(raised.exception))

    def names(self, folder=''):
        return sorted(os.listdir(self.at(folder)))

    def save(self, data=b'new contents'):
        self.channel().replace(self.at('f'), io.BytesIO(data).read)

    # Works over both -----------------------------------------------------

    def test_saving_needs_no_cp(self):
        self.hide('cp')
        self.save()
        self.assertEqual(get(self.at('f')), b'new contents')
        self.assertEqual(self.names(), ['d', 'f'])

    def test_no_mktemp_sha256sum_or_head(self):
        self.hide('mktemp', 'sha256sum', 'head')
        self.save()
        self.assertEqual(get(self.at('f')), b'new contents')
        self.assertEqual(self.channel().digest(self.at('f'), 3),
                         hashlib.sha256(b'new').hexdigest())

    def test_sha256sum_without_head(self):
        self.hide('head')  # never the digest of nothing: the file is read
        self.assertEqual(self.channel().digest(self.at('f'), 3),
                         hashlib.sha256(b'old').hexdigest())

    def test_no_base64(self):
        self.hide('base64')
        self.assertIn('f', [e.name for e in self.channel().list(self.there)])

    def test_targz_without_tar_or_gzip_is_made_here(self):
        for tool in ('tar', 'gzip'):
            with self.subTest(tool):
                self.server.restore()
                self.hide(tool)
                output = os.path.join(self.here, tool + '.tar.gz')
                fileops.targz(self.channel(), self.there, ['d', 'f'], output,
                              fileops.Job())
                with tarfile.open(output) as archive:
                    self.assertEqual(sorted(archive.getnames()),
                                     ['d', 'd/in', 'f'])

    def test_targz_with_a_tar_that_cannot_do_it(self):
        self.hide('tar')
        put(os.path.join(self.server.folder, 'bin', 'tar'),
            b'#!/bin/sh\necho "tar: invalid option -- z" >&2\nexit 2\n', 0o755)
        self.addCleanup(os.remove,
                        os.path.join(self.server.folder, 'bin', 'tar'))
        output = os.path.join(self.here, 'x.tar.gz')
        fileops.targz(self.channel(), self.there, ['f'], output, fileops.Job())
        with tarfile.open(output) as archive:
            self.assertEqual(archive.getnames(), ['f'])


@unittest.skipUnless(sshd.AVAILABLE, 'needs sshd and sftp-server')
class Sftp(Lacking, helpers.TestCase):
    mode, method = 'sftp', 'sftp'

    def test_saving_without_cat_or_rm_goes_over_sftp(self):
        for tool in ('cat', 'rm'):
            with self.subTest(tool):
                self.server.restore()
                self.hide(tool)
                self.save(tool.encode())
                self.assertEqual(get(self.at('f')), tool.encode())
                self.assertEqual(self.names(), ['d', 'f'])

    def test_deleting_a_folder_without_rm_goes_over_sftp(self):
        self.hide('rm')
        self.channel().remove(self.at('d'))
        self.assertEqual(self.names(), ['f'])

    def test_no_chown_goes_over_sftp_by_number(self):
        self.hide('chown')
        group = str(os.getgid())
        self.channel().chown(self.at('f'), '', group)
        self.lacks('chown', self.channel().chown, self.at('f'), '', 'wheel')

    def test_no_chmod_or_find_for_a_whole_folder(self):
        for tool in ('chmod', 'find'):
            with self.subTest(tool):
                self.server.restore()
                self.hide(tool)
                self.lacks(tool, self.channel().chmod_tree, self.at('d'),
                           0o700, 0o077)
                self.assertEqual(
                    os.stat(self.at('d', 'in')).st_mode & 0o777, 0o644)

    def test_no_sh(self):
        self.hide('sh')
        channel = self.channel()
        self.save()
        channel.remove(self.at('d'))
        self.assertEqual(self.names(), ['f'])


@unittest.skipUnless(sshd.AVAILABLE, 'needs sshd and sftp-server')
class Commands(Lacking, helpers.TestCase):
    mode, method = 'noftp', 'shell'

    def test_no_sh(self):
        self.hide('sh')
        with self.assertRaises(shellfs.NoShell) as raised:
            self.channel().list(self.there)
        self.assertIn('"sh"', str(raised.exception))

    def test_listing_without_find(self):
        self.hide('find')
        self.assertEqual([e.name for e in self.channel().list(self.there)],
                         ['d', 'f'])

    def test_listing_without_stat(self):
        self.hide('stat')  # GNU find says it all
        self.assertEqual([e.name for e in self.channel().list(self.there)],
                         ['d', 'f'])
        self.hide('find')  # never an empty folder
        self.lacks('stat', self.channel().list, self.there)

    def test_nothing_changes_without_stat(self):
        self.hide('stat')
        self.lacks('stat', self.save)
        self.lacks('stat', self.channel().remove, self.at('f'))
        self.assertEqual(get(self.at('f')), b'old contents')

    def test_without_cat_no_file_is_emptied_or_left(self):
        self.hide('cat')
        self.lacks('cat', self.save)
        self.lacks('cat', self.channel().write, self.at('new'),
                   io.BytesIO(b'x').read)
        self.lacks('cat', self.channel().write, self.at('f'),
                   io.BytesIO(b'x').read, new=False)
        self.lacks('cat', self.channel().read, self.at('f'), print)
        with self.assertRaises(shellfs.Lacking):  # not "skipped"
            fileops.download(self.channel(), [self.at('f')], self.here,
                             fileops.Job())
        self.assertEqual(os.listdir(self.here), [])
        self.assertEqual(get(self.at('f')), b'old contents')
        self.assertEqual(self.names(), ['d', 'f'])

    def test_each_action_names_what_is_missing(self):
        channel = self.channel()
        for tool, action, args in (
                ('mkdir', channel.mkdir, [self.at('n')]),
                ('mv', channel.rename, [self.at('f'), self.at('g')]),
                ('rm', channel.remove, [self.at('f')]),
                ('rm', channel.remove, [self.at('d')]),
                ('chmod', channel.chmod, [self.at('f'), 0o600]),
                ('chown', channel.chown, [self.at('f'), '', 'wheel']),
                ('find', channel.chmod_tree, [self.at('d'), 0o700, 0o077]),
                ('readlink', channel.readlink, [self.at('f')])):
            with self.subTest(tool):
                self.server.restore()
                self.hide(tool)
                self.lacks(tool, action, *args)
                self.assertEqual(self.names(), ['d', 'f'])
                self.assertEqual(
                    os.stat(self.at('d', 'in')).st_mode & 0o777, 0o644)

    def test_a_new_file_stays_private_without_chmod(self):
        self.hide('chmod')
        self.channel().write(self.at('n'), io.BytesIO(b'x').read, 0o755)
        self.assertEqual(os.stat(self.at('n')).st_mode & 0o777, 0o600)
        self.assertEqual(get(self.at('n')), b'x')

    def test_a_read_only_folder_without_mktemp_is_asked_about(self):
        self.hide('mktemp')
        os.chmod(self.there, 0o500)
        self.addCleanup(os.chmod, self.there, 0o700)
        with self.assertRaises(shellfs.NoBackup):
            self.save()
        self.assertEqual(get(self.at('f')), b'old contents')


@unittest.skipUnless(sshd.AVAILABLE, 'needs sshd and sftp-server')
class Connecting(helpers.TestCase):
    """The terminal gets a shell, whatever the scripts around it need."""

    @classmethod
    def setUpClass(cls):
        cls.server = sshd.Server('sftp', path=True)

    @classmethod
    def tearDownClass(cls):
        cls.server.close()

    def setUp(self):
        super().setUp()
        self.addCleanup(self.server.restore)

    def session(self, remote_command, shell='bash'):
        done = subprocess.run(
            ['ssh', '-tt', *self.server.options(), '127.0.0.1',
             remote_command],
            input=b'echo al""ive\nexit\n', capture_output=True, timeout=30,
            env=dict(os.environ, TERM='xterm'))
        output = done.stdout.decode('utf-8', 'replace')
        self.assertIn('alive', output)
        return output

    def both(self):
        return (('follow', command.following('echo aft""er', 'ab' * 8)),
                ('after', command.after_connecting('echo aft""er')))

    def test_missing_commands(self):
        for missing in ((), ('base64',), ('mktemp',), ('cat',), ('rm',),
                        ('cat', 'mktemp', 'base64', 'rm')):
            for kind, line in self.both():
                with self.subTest(missing=missing, kind=kind):
                    self.server.restore()
                    self.hide(*missing)
                    output = self.session(line)
                    self.assertIn('after', output)
                    follows = kind == 'follow' and not (
                        {'mktemp', 'cat'} & set(missing))
                    self.assertEqual('\x1b]7;file://' in output, follows,
                                     output)

    def hide(self, *names):
        self.server.hide(*names)

    def test_following_without_sh_still_opens_the_shell(self):
        self.hide('sh')
        output = self.session(command.following('', 'ab' * 8))
        self.assertNotIn('\x1b]7;file://', output)

    def test_a_restricted_shell(self):
        wrapper = os.path.join(self.server.folder, 'wrapper')
        with open(wrapper) as handle:
            text = handle.read()
        self.addCleanup(put, wrapper, text.encode())
        restricted = os.path.join(self.server.folder, 'bin', 'rbash')
        os.symlink(shutil.which('bash'), restricted)
        self.addCleanup(os.remove, restricted)
        put(wrapper, text.replace('bin/bash;', 'bin/rbash;').encode())
        for kind, line in self.both():
            with self.subTest(kind):
                self.assertIn('after', self.session(line))
        control = os.path.join(self.folder, 'c')
        master = self.server.master(control)
        self.addCleanup(master.terminate)
        self.assertEqual(shellfs.run({'control': control}, 'echo ok\n'),
                         b'ok\n')


@unittest.skipUnless(sshd.AVAILABLE, 'needs sshd and sftp-server')
class Bsd(helpers.TestCase):
    """find without -printf and the stat of BSD, over commands."""

    def test_listing_and_saving(self):
        server = sshd.Server('noftp', path=True)
        self.addCleanup(server.close)
        stat_, find = shutil.which('stat'), shutil.which('find')
        server.hide('stat', 'find')
        put(os.path.join(server.folder, 'bin', 'stat'), (
            '#!/bin/sh\n'
            'f=; [ "$1" = -L ] && { f=-L; shift; }\n'
            '[ "$1" = -f ] || { echo "stat: illegal option" >&2; exit 1; }\n'
            'exec %s $f -c "%%f %%s %%Y" "$3"\n' % stat_).encode(), 0o755)
        put(os.path.join(server.folder, 'bin', 'find'), (
            '#!/bin/sh\n'
            'for a; do [ "$a" = -printf ] && '
            '{ echo "find: -printf: unknown" >&2; exit 1; }; done\n'
            'exec %s "$@"\n' % find).encode(), 0o755)
        control = os.path.join(self.folder, 'c')
        server.master(control)
        there = tempfile.mkdtemp(dir=server.home)
        put(os.path.join(there, 'f'), b'old')
        os.mkdir(os.path.join(there, 'd'))
        channel = remote.Remote({'control': control, 'token': 'x'})
        self.assertEqual([(e.name, e.is_dir) for e in channel.list(there)],
                         [('d', True), ('f', False)])
        channel.replace(os.path.join(there, 'f'), io.BytesIO(b'new').read)
        self.assertEqual(get(os.path.join(there, 'f')), b'new')
        channel.chmod_tree(os.path.join(there, 'd'), 0o700, 0o077)
        self.assertEqual(os.stat(os.path.join(there, 'd')).st_mode & 0o777,
                         0o711)  # folders stay open
