"""install.sh, fed with a local archive instead of GitHub's."""

import os
import shutil
import subprocess
import tarfile
import unittest

import helpers

SCRIPT = os.path.join(helpers.PLUGINS, 'install.sh')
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
                tar.add(os.path.join(helpers.PLUGINS, name), 'repo-main/' + name,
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
