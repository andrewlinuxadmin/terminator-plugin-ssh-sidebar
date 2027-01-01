"""Signed releases: only what the listed keys signed is installed."""

import os
import subprocess
import unittest
import urllib.error

import helpers
from ssh_sidebar_lib import install


class Signature(helpers.GtkTestCase):
    def setUp(self):
        super().setUp()
        self.key = self.make_key('key')
        self.signers = os.path.join(self.folder, 'signers')
        with open(self.signers, 'w') as handle, \
                open(self.key + '.pub') as public:
            handle.write('release ' + public.read())

    def make_key(self, name):
        path = os.path.join(self.folder, name)
        subprocess.run(['ssh-keygen', '-q', '-t', 'ed25519', '-N', '',
                        '-C', 'test', '-f', path], check=True)
        return path

    def sign(self, data, key, namespace=install.NAMESPACE):
        return subprocess.run(
            ['ssh-keygen', '-Y', 'sign', '-f', key, '-n', namespace],
            input=data, capture_output=True, check=True).stdout

    def test_good_signature(self):
        install.verify(b'data', self.sign(b'data', self.key), self.signers)

    def test_bad_ones(self):
        for data, signature in (
                (b'changed', self.sign(b'data', self.key)),
                (b'data', self.sign(b'data', self.make_key('other'))),
                (b'data', self.sign(b'data', self.key, 'git')),
                (b'data', b'nonsense')):
            with self.assertRaises(install.UpdateError):
                install.verify(data, signature, self.signers)

    def served(self, files):
        def get(url, _timeout):
            self.asked.append(url)
            if url not in files:
                raise urllib.error.HTTPError(url, 404, '', {}, None)
            return files[url]

        self.asked = []
        self.patch(install, '_get', get)

    def test_without_signers_nothing_changes(self):
        self.patch(install, 'SIGNERS', os.path.join(self.folder, 'none'))
        self.served({install.ARCHIVE % 'v9': b'plain'})
        self.assertEqual(install.download('v9'), b'plain')

    def test_with_signers_the_signed_archive_is_required(self):
        self.patch(install, 'SIGNERS', self.signers)
        url = install.SIGNED % ('v9', 'v9')
        self.served({install.ARCHIVE % 'v9': b'plain'})
        with self.assertRaisesRegex(install.UpdateError, 'not signed'):
            install.download('v9')
        self.served({url: b'data', url + '.sig': self.sign(b'data', self.key)})
        self.assertEqual(install.download('v9'), b'data')


if __name__ == '__main__':
    unittest.main()
