"""install.sh, fed with a local archive instead of GitHub's."""

import os
import shutil
import subprocess
import tarfile
import unittest
from unittest import mock

import helpers

SCRIPT = os.path.join(helpers.REPOSITORY, 'install.sh')
RUN = subprocess.run


@unittest.skipUnless(os.path.exists(SCRIPT) and shutil.which('curl'),
                     'only in the repository, needs curl')
class InstallScript(helpers.TestCase):
    def setUp(self):
        super().setUp()
        self.archive = os.path.join(self.folder, 'a.tar.gz')
        self.plugins = os.path.join(self.folder, 'terminator', 'plugins')
        with tarfile.open(self.archive, 'w:gz') as tar:
            for name in ('ssh_sidebar.py', 'ssh_sidebar_lib'):
                tar.add(os.path.join(helpers.PLUGINS, name), 'repo-main/plugin/' + name,
                        filter=lambda i: None if '__pycache__' in i.name else i)

    def install(self, archive=None):
        environment = dict(
            os.environ, XDG_CONFIG_HOME=self.folder,
            SSH_SIDEBAR_ARCHIVE='file://' + (archive or self.archive))
        with open(SCRIPT) as script:  # as in "curl ... | bash"
            return RUN(['bash'], stdin=script, env=environment,
                       capture_output=True, text=True)

    def test_first_install_and_update(self):
        done = self.install()
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertTrue(os.access(os.path.join(
            self.plugins, 'ssh_sidebar_lib', 'ssh-sidebar-cli.py'), os.X_OK))
        marker = os.path.join(self.plugins, 'ssh_sidebar_lib', 'old')
        open(marker, 'w').close()
        self.assertEqual(self.install().returncode, 0)
        self.assertFalse(os.path.exists(marker))
        self.assertTrue(os.path.exists(os.path.join(
            self.folder, 'terminator', 'ssh_sidebar_backup',
            'ssh_sidebar_lib', 'old')))

    def test_the_whole_repository_installs_only_the_plugin(self):
        whole = os.path.join(self.folder, 'whole.tar.gz')
        with tarfile.open(whole, 'w:gz') as tar:
            tar.add(helpers.REPOSITORY, 'repo-main', filter=lambda i: None if
                    os.path.basename(i.name) in ('.git', '__pycache__', 'dist')
                    else i)
        done = self.install(whole)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(sorted(os.listdir(self.plugins)),
                         ['ssh_sidebar.py', 'ssh_sidebar_lib'])
        library = os.path.join(self.plugins, 'ssh_sidebar_lib')
        self.assertNotIn('tests', os.listdir(library))

    def test_failed_copy_keeps_what_is_installed(self):
        self.assertEqual(self.install().returncode, 0)
        fake = os.path.join(self.folder, 'cp')
        with open(fake, 'w') as handle:  # a full disk
            handle.write('#!/bin/sh\nexit 1\n')
        os.chmod(fake, 0o755)
        with mock.patch.dict(os.environ, PATH=self.folder + os.pathsep
                             + os.environ['PATH']):
            self.assertNotEqual(self.install().returncode, 0)
        for name in ('ssh_sidebar.py', 'ssh_sidebar_lib/ui/sidebar.py'):
            self.assertTrue(os.path.exists(os.path.join(self.plugins, name)))

    def test_takes_the_latest_release(self):
        """With a stand-in for curl that records what it is asked for."""
        asked = os.path.join(self.folder, 'asked')
        fake = os.path.join(self.folder, 'curl')
        with open(fake, 'w') as handle:
            handle.write(
                '#!/bin/sh\necho "$4" >> "%s"\n'
                'case "$4" in */latest) echo \'{"tag_name": "\'"$TAG"\'"}\';;\n'
                '*) cp "%s" "$6";; esac\n' % (asked, self.archive))
        os.chmod(fake, 0o755)

        def install(tag):
            environment = dict(
                os.environ, XDG_CONFIG_HOME=self.folder, TAG=tag,
                PATH=self.folder + os.pathsep + os.environ['PATH'])
            environment.pop('SSH_SIDEBAR_ARCHIVE', None)
            with open(SCRIPT) as script:
                return RUN(['bash'], stdin=script, env=environment,
                           capture_output=True, text=True)

        done = install('v1.2.3')
        self.assertEqual(done.returncode, 0, done.stderr)
        with open(asked) as handle:
            urls = handle.read().split()
        self.assertTrue(urls[0].endswith('/releases/latest'), urls)
        self.assertTrue(urls[1].endswith('/archive/refs/tags/v1.2.3.tar.gz'))
        done = install('x/../../main')
        self.assertNotEqual(done.returncode, 0)
        self.assertIn('could not find the latest release', done.stderr)

    def test_failed_download_changes_nothing(self):
        self.assertNotEqual(self.install('/does/not/exist').returncode, 0)
        self.assertFalse(os.path.exists(self.plugins))

    def test_links_are_not_overwritten(self):
        os.makedirs(self.plugins)
        os.symlink(self.folder,
                   os.path.join(self.plugins, 'ssh_sidebar_lib'))
        done = self.install()
        self.assertNotEqual(done.returncode, 0)
        self.assertIn('is a link', done.stderr)


if __name__ == '__main__':
    unittest.main()
