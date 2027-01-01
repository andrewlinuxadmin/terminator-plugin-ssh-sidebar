"""Release check and installation; nothing here touches the network."""

import io
import json
import os
import tarfile
import unittest
import urllib.error
from unittest import mock

import helpers
from ssh_sidebar_lib import install, update, version

NEW = {
    'ssh_sidebar.py': 'NEW = 1\n',
    'ssh_sidebar_lib/__init__.py': '',
    'ssh_sidebar_lib/version.py': "VERSION = '9.0.0'\n",
    'ssh_sidebar_lib/ui/panel.py': '',
    'ssh_sidebar_lib/ui/sidebar.py': '',
    **{name: '' for name in install.REQUIRED if name.startswith(
        'ssh_sidebar_lib/') and name.endswith('.py')
       and not name.endswith('version.py')},
    'ssh_sidebar_lib/askpass.py': '',
    'ssh_sidebar_lib/translations/en.json': '{}',
    'ssh_sidebar_lib/ui/icons/logo.svg': '<svg/>',
    'README.md': 'not installed',
}


def archive(files, links=()):
    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode='w:gz') as tar:
        for name, text in files.items():
            data = text.encode()
            info = tarfile.TarInfo('repo-9.0.0/plugin/' + name)
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
        for name in links:
            info = tarfile.TarInfo('repo-9.0.0/plugin/' + name)
            info.type = tarfile.SYMTYPE
            info.linkname = '/etc/passwd'
            tar.addfile(info)
    return out.getvalue()


class Releases(unittest.TestCase):
    def answer(self, body):
        return mock.patch.object(update.urllib.request, 'urlopen',
                                 return_value=io.BytesIO(body))

    def test_versions(self):
        self.assertTrue(update.newer('v1.10.0', '1.9.9'))
        self.assertFalse(update.newer('v1.0', '1.0.0'))
        self.assertFalse(update.newer(None))
        self.assertIsNone(update.parse('v1; rm'))

    def test_latest_tag(self):
        with self.answer(json.dumps({'tag_name': 'v2.0.0'}).encode()) as urlopen:
            self.assertEqual(update.latest_tag(), 'v2.0.0')
        self.assertEqual(urlopen.call_args[0][0].full_url, update.API)

    def test_odd_answers(self):
        for body in (b'[]', b'{"tag_name": "../x"}', b'<html>'):
            with self.answer(body), self.assertRaises(ValueError):
                update.latest_tag()

    def test_no_release_yet_and_other_errors(self):
        def fail(code):
            return mock.patch.object(
                update.urllib.request, 'urlopen',
                side_effect=urllib.error.HTTPError('u', code, 'm', {}, None))
        with fail(404):
            self.assertIsNone(update.latest_tag())
        with fail(403), self.assertRaises(OSError):
            update.latest_tag()

    def test_link_is_built_from_our_repository(self):
        self.assertEqual(
            update.release_url('v2'), 'https://github.com/%s/releases/tag/v2'
            % version.REPOSITORY)


class Installation(helpers.TestCase):
    def setUp(self):
        super().setUp()
        self.plugins = os.path.join(self.folder, 'plugins')
        os.makedirs(os.path.join(self.plugins, 'ssh_sidebar_lib'))
        for name in ('ssh_sidebar.py', 'ssh_sidebar_lib/old.py', 'other.py'):
            with open(os.path.join(self.plugins, name), 'w') as handle:
                handle.write('OLD = 1\n')

    def install(self, data):
        with mock.patch.object(install, 'download', return_value=data):
            install.install('v9.0.0', self.plugins)

    def read(self, *parts):
        with open(os.path.join(self.folder, *parts)) as handle:
            return handle.read()

    def assert_untouched(self):
        self.assertEqual(self.read('plugins', 'ssh_sidebar.py'), 'OLD = 1\n')
        self.assertEqual(sorted(os.listdir(self.plugins)),
                         ['other.py', 'ssh_sidebar.py', 'ssh_sidebar_lib'])
        self.assertIn('old.py', os.listdir(
            os.path.join(self.plugins, 'ssh_sidebar_lib')))

    def test_replaces_the_plugin_and_keeps_a_backup(self):
        self.install(archive(NEW))
        self.assertEqual(self.read('plugins', 'ssh_sidebar.py'), 'NEW = 1\n')
        self.assertEqual(sorted(os.listdir(self.plugins)),
                         ['other.py', 'ssh_sidebar.py', 'ssh_sidebar_lib'])
        self.assertTrue(os.access(os.path.join(
            self.plugins, 'ssh_sidebar_lib', 'askpass.py'), os.X_OK))
        self.assertEqual(self.read(install.BACKUP, 'ssh_sidebar.py'),
                         'OLD = 1\n')
        self.assertEqual(sorted(os.listdir(self.folder)),
                         ['plugins', install.BACKUP])

    def test_an_unchanged_main_file_is_left_alone(self):
        main = os.path.join(self.plugins, 'ssh_sidebar.py')
        before = os.stat(main).st_ino
        self.install(archive(dict(NEW, **{'ssh_sidebar.py': 'OLD = 1\n'})))
        self.assertEqual(os.stat(main).st_ino, before)
        self.assertEqual(os.listdir(os.path.join(
            self.folder, install.BACKUP)), ['ssh_sidebar_lib'])
        self.assertNotIn('old.py', os.listdir(
            os.path.join(self.plugins, 'ssh_sidebar_lib')))

    def test_bad_downloads_change_nothing(self):
        broken = dict(NEW, **{'ssh_sidebar.py': 'def ('})
        older = dict(NEW, **{'ssh_sidebar_lib/version.py': "VERSION = '0.1'\n"})
        partial = {k: v for k, v in NEW.items() if not k.endswith('panel.py')}
        for data, error in (
                (archive(broken), SyntaxError),
                (archive(older), install.UpdateError),
                (archive(partial), install.UpdateError),
                (archive(NEW, ['ssh_sidebar_lib/link']), install.UpdateError),
                (archive(dict(NEW, **{'ssh_sidebar_lib/../x': ''})),
                 install.UpdateError),
                (b'not an archive', tarfile.TarError)):
            with self.assertRaises(error):
                self.install(data)
            self.assert_untouched()

    def test_failure_while_swapping_is_undone(self):
        rename = os.rename

        def failing(source, target):
            if target == os.path.join(self.plugins, 'ssh_sidebar.py'):
                raise OSError('disk')
            rename(source, target)

        with mock.patch.object(install.os, 'rename', failing), \
                self.assertRaises(OSError):
            self.install(archive(NEW))
        self.assert_untouched()

    def test_links_and_git_checkouts_are_left_alone(self):
        os.mkdir(os.path.join(self.plugins, '.git'))
        with self.assertRaises(install.UpdateError):
            self.install(archive(NEW))
        os.rmdir(os.path.join(self.plugins, '.git'))
        os.rename(os.path.join(self.plugins, 'ssh_sidebar.py'),
                  os.path.join(self.folder, 'real.py'))
        os.symlink(os.path.join(self.folder, 'real.py'),
                   os.path.join(self.plugins, 'ssh_sidebar.py'))
        with self.assertRaises(install.UpdateError):
            self.install(archive(NEW))

    def test_download_limits_and_address(self):
        with self.assertRaises(install.UpdateError):
            install.download('v1/../../x')
        with mock.patch.object(install, 'MAX_BYTES', 3), mock.patch.object(
                install.urllib.request, 'urlopen',
                return_value=io.BytesIO(b'1234')) as urlopen, \
                self.assertRaises(install.UpdateError):
            install.download('v9')
        self.assertTrue(urlopen.call_args[0][0].full_url.startswith(
            'https://github.com/%s/' % version.REPOSITORY))


class Repository(helpers.TestCase):
    def test_the_updater_takes_only_the_plugin_from_it(self):
        out = io.BytesIO()
        with tarfile.open(fileobj=out, mode='w:gz') as tar:
            tar.add(helpers.REPOSITORY, 'repo-9.0.0', filter=lambda i: None if
                    os.path.basename(i.name) in ('.git', '__pycache__', 'dist')
                    else i)
        install.extract(out.getvalue(), self.folder)
        self.assertEqual(sorted(os.listdir(self.folder)),
                         ['ssh_sidebar.py', 'ssh_sidebar_lib'])
        install.check(self.folder, '0.1', 'v' + version.VERSION)


class Executables(helpers.TestCase):
    def test_scripts_get_the_execute_bit_back(self):
        script = os.path.join(self.folder, install.EXECUTABLE[-1])
        os.makedirs(os.path.dirname(script))
        with open(script, 'w'):
            pass
        os.chmod(script, 0o644)
        install.make_executable(self.folder)
        self.assertTrue(os.access(script, os.X_OK))


if __name__ == '__main__':
    unittest.main()
