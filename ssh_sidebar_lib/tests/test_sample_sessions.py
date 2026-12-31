"""tools/sample-sessions.py, part of the repository only."""

import contextlib
import importlib.util
import io
import os
import unittest
from unittest import mock

import helpers
from ssh_sidebar_lib import folders, store

SCRIPT = os.path.join(helpers.PLUGINS, 'tools', 'sample-sessions.py')


@unittest.skipUnless(os.path.exists(SCRIPT), 'installed copy, without tools/')
class SampleSessions(helpers.TestCase):
    def test_creates_waits_and_removes_only_its_own(self):
        spec = importlib.util.spec_from_file_location('sample', SCRIPT)
        sample = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(sample)
        data = os.path.join(self.folder, 'ssh_servers.json')
        store.save(data, [self.session(name='mine', folder='Own')])
        seen = []

        def answer(_prompt):
            seen.append(len(store.load(data)))
            return 'y' if len(seen) > 1 else 'maybe'

        with mock.patch('builtins.input', answer), \
                contextlib.redirect_stdout(io.StringIO()) as output:
            self.assertEqual(sample.main(['2', '3', '--file', data]), 0)
        self.assertEqual(seen, [4, 4])  # nothing removed before the answer
        self.assertIn('Removed 5 of 5', output.getvalue())
        for line in ('[1/5] created folder test-', '[5/5] created session ',
                     '[1/5] removed session ', '[5/5] removed folder '):
            self.assertIn(line, output.getvalue())
        self.assertEqual([s['name'] for s in store.load(data)], ['mine'])
        self.assertEqual([f['name'] for f in
                          folders.load(data, store.load(data))], ['Own'])


if __name__ == '__main__':
    unittest.main()
