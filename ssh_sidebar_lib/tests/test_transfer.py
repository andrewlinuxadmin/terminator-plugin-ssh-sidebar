import json
import os
import re
import stat
import unittest
from unittest import mock

import helpers
from ssh_sidebar_lib import store, transfer


class Names(helpers.TestCase):
    def test_same_name_ignores_case_and_outer_spaces(self):
        saved = [self.session(name='Web')]
        self.assertTrue(store.name_taken(saved, self.session(name=' wEB ')))
        self.assertFalse(store.name_taken(saved, self.session(name='web2')))

    def test_a_session_does_not_clash_with_itself(self):
        session = self.session()
        self.assertFalse(store.name_taken([session], dict(session)))


class Export(helpers.TestCase):
    def test_without_passwords(self):
        data, missing = transfer.build([self.session(has_password=True)])
        item = data['sessions'][0]
        self.assertEqual(data['format'], transfer.FORMAT)
        self.assertEqual(missing, 0)
        for key in ('id', 'has_password', 'password'):
            self.assertNotIn(key, item)

    def test_with_passwords(self):
        session = self.session(has_password=True, has_passphrase=True)
        secrets = {(session['id'], 'password'): 's3cret'}
        data, missing = transfer.build(
            [session], lambda *key: secrets.get(key))
        self.assertEqual(data['sessions'][0]['password'], 's3cret')
        self.assertNotIn('passphrase', data['sessions'][0])
        self.assertEqual(missing, 1)

    def test_written_file_is_private_and_reads_back(self):
        path = os.path.join(self.folder, 'export.json')
        store.save(path, transfer.build([self.session(options=['A=b'])])[0])
        self.assertEqual(stat.S_IMODE(os.stat(path).st_mode), 0o600)
        items, invalid = transfer.read(path)
        self.assertEqual((len(items), invalid), (1, 0))
        self.assertEqual(items[0][0]['options'], ['A=b'])


class Read(helpers.TestCase):
    def read(self, data):
        path = os.path.join(self.folder, 'in.json')
        with open(path, 'w') as handle:
            handle.write(data if isinstance(data, str) else json.dumps(data))
        return transfer.read(path)

    def test_plain_list_is_accepted_with_new_ids(self):
        items, _ = self.read([{'name': 'a', 'host': 'h', 'id': 'x',
                               'has_password': True}])
        session = items[0][0]
        self.assertNotEqual(session['id'], 'x')
        self.assertFalse(session['has_password'])

    def test_bad_entries_are_counted_and_skipped(self):
        good = {'name': 'a', 'host': 'h'}
        bad = [1, {'name': 'b'}, {**good, 'host': '-oX=y'},
               {**good, 'port': 22}, {**good, 'options': [1]},
               {**good, 'options': 'A=b'}, {**good, 'x11': 'Z'},
               {**good, 'extra_args': '"'},
               {**good, 'remote_command': 'a\nb'}]
        items, invalid = self.read([good, *bad])
        self.assertEqual((len(items), invalid), (1, len(bad)))

    def test_not_a_sessions_file(self):
        for data in ('{broken', {}, {'sessions': []}, 5,
                     {'format': transfer.FORMAT, 'sessions': {}}):
            with self.subTest(data=data), self.assertRaises(ValueError):
                self.read(data)


class Plan(helpers.TestCase):
    def items(self, *names):
        return [(self.session(name=name, host='new'), {}) for name in names]

    def test_only_duplicates_are_asked(self):
        decide = mock.Mock(return_value='ignore')
        actions, ignored = transfer.plan(
            [self.session(name='A')], self.items('a', 'b'), decide)
        decide.assert_called_once_with('a')
        self.assertEqual(([s['name'] for s, _, _ in actions], ignored),
                         (['b'], 1))

    def test_replace_points_to_the_old_session(self):
        old = self.session(name='a')
        actions, _ = transfer.plan(
            [old], self.items('a'), lambda name: 'replace')
        self.assertIs(actions[0][2], old)

    def test_duplicates_inside_the_file(self):
        actions, ignored = transfer.plan(
            [], self.items('a', 'A'), lambda name: 'ignore')
        self.assertEqual((len(actions), ignored), (1, 1))

    def test_cancel(self):
        self.assertIsNone(transfer.plan(
            [self.session(name='a')], self.items('b', 'a'), lambda name: None))


class Apply(helpers.TestCase):
    def setUp(self):
        super().setUp()
        self.path = os.path.join(self.folder, 'ssh_servers.json')
        self.vault = mock.Mock()
        self.old = self.session(name='a', has_password=True)
        self.other = self.session(name='keep')
        store.save(self.path, [self.old, self.other])

    def replace(self, secrets=None, **changes):
        new = self.session(name='a', **changes)
        done = transfer.apply(
            self.path, [(new, secrets or {}, self.old)], self.vault)
        saved = store.find(store.load(self.path), self.old['id'])
        return done, saved

    def test_add_stores_the_secret_outside_the_file(self):
        new = self.session(name='b')
        done = transfer.apply(
            self.path, [(new, {'password': 's3cret'}, None)], self.vault)
        self.assertEqual(done['added'], 1)
        self.vault.store.assert_called_once_with(
            new['id'], 'password', 'SSH password: b', 's3cret')
        with open(self.path) as handle:
            self.assertNotIn('s3cret', handle.read())
        self.assertEqual(len(store.load(self.path)), 3)

    def test_same_destination_keeps_the_saved_password(self):
        done, saved = self.replace(remote_command='top')
        self.assertTrue(saved['has_password'])
        self.assertEqual((done['replaced'], done['dropped']), (1, 0))
        self.vault.clear.assert_not_called()

    def test_password_is_never_reused_for_another_destination(self):
        for changes in ({'host': 'evil'}, {'user': 'x'}, {'port': '2'},
                        {'jump': 'evil'}, {'options': ['HostName=evil']},
                        {'extra_args': '-4'}, {'identity': '/k'}):
            with self.subTest(changes=changes):
                store.save(self.path, [self.old])
                done, saved = self.replace(**changes)
                self.assertFalse(saved['has_password'])
                self.assertEqual(done['dropped'], 1)

    def test_locked_vault_is_reported(self):
        self.vault.store.side_effect = RuntimeError('locked')
        done, saved = self.replace({'password': 'n'}, host='other')
        self.assertEqual(done['failed'], 1)
        self.assertFalse(saved['has_password'])

    def test_broken_file_stops_before_the_vault(self):
        with open(self.path, 'w') as handle:
            handle.write('{')
        with self.assertRaises(ValueError):
            self.replace({'password': 'n'})
        self.vault.store.assert_not_called()


class Documentation(helpers.TestCase):
    def test_the_readme_example_imports_completely(self):
        readme = os.path.join(helpers.PLUGINS, 'ssh_sidebar_lib', 'README.md')
        with open(readme, encoding='utf-8') as handle:
            example = re.findall(r'```json\n(.*?)```', handle.read(), re.S)[1]
        path = os.path.join(self.folder, 'example.json')
        with open(path, 'w', encoding='utf-8') as handle:
            handle.write(example)
        items, invalid = transfer.read(path)
        self.assertEqual((len(items), invalid), (3, 0))

    def test_the_readme_lists_every_field(self):
        readme = os.path.join(helpers.PLUGINS, 'ssh_sidebar_lib', 'README.md')
        with open(readme, encoding='utf-8') as handle:
            text = handle.read()
        for field in [*transfer.FIELDS, *transfer.SECRETS]:
            self.assertIn('| `%s` |' % field, text)


if __name__ == '__main__':
    unittest.main()
