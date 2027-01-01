import contextlib
import io
import json
import os
import unittest
from unittest import mock

import helpers
from ssh_sidebar_lib import folders, migrate, store, transfer

OLD = [{'id': '1', 'name': 'web', 'host': 'example.com'}]


def rename_host(documents):
    """A pretend format 2 that calls 'host' 'address'."""
    for session in documents.get('ssh_servers.json', []):
        if 'host' in session:
            session['address'] = session.pop('host')


class Upgrade(helpers.TestCase):
    """The mechanism, with the plugin still at format 1."""

    def setUp(self):
        super().setUp()
        for patcher in (mock.patch.object(migrate, 'FORMAT', 1),
                        mock.patch.dict(migrate.STEPS, clear=True)):
            patcher.start()
            self.addCleanup(patcher.stop)

    def path(self, name):
        return os.path.join(self.folder, name)

    def put(self, name, data):
        with open(self.path(name), 'w') as handle:
            handle.write(data if isinstance(data, str) else json.dumps(data))

    def get(self, name):
        with open(self.path(name)) as handle:
            return json.load(handle)

    def state(self):
        return self.get(migrate.STATE)

    def to_two(self, version='0.5.0'):
        return migrate.upgrade(self.folder, {2: rename_host}, 2, version)

    def test_first_install(self):
        self.assertEqual(migrate.upgrade(self.folder, version='0.4.0').status,
                         'current')
        self.assertEqual(self.state(), {'format': 1, 'version': '0.4.0'})
        self.assertEqual(os.listdir(self.folder), [migrate.STATE])

    def test_same_format_only_records_the_newest_version(self):
        self.put('ssh_servers.json', OLD)
        for version, recorded in (('0.4.0', '0.4.0'), ('0.10.0', '0.10.0'),
                                  ('0.9.0', '0.10.0')):
            self.assertEqual(
                migrate.upgrade(self.folder, version=version).backups, [])
            self.assertEqual(self.state()['version'], recorded)
        self.assertEqual(self.get('ssh_servers.json'), OLD)

    def test_new_format_backs_up_with_the_last_version_then_converts(self):
        self.put('ssh_servers.json', OLD)
        self.put('ssh_sidebar.json', {'font_size': 12})
        migrate.upgrade(self.folder, version='0.4.0')
        result = self.to_two()
        self.assertEqual((result.status, result.version),
                         ('upgraded', '0.4.0'))
        self.assertEqual(
            sorted(os.path.basename(p) for p in result.backups),
            ['ssh_servers.until-0.4.0.json', 'ssh_sidebar.until-0.4.0.json'])
        self.assertEqual(self.get('ssh_servers.until-0.4.0.json'), OLD)
        self.assertEqual(self.get('ssh_servers.json')[0]['address'],
                         'example.com')
        self.assertEqual(self.state(), {'format': 2, 'version': '0.5.0'})
        self.assertEqual(self.to_two().backups, [])  # only once

    def test_files_from_before_the_record(self):
        self.put('ssh_servers.json', OLD)
        self.assertEqual(self.to_two().version, '0.3.0')
        self.assertEqual(self.get('ssh_servers.until-0.3.0.json'), OLD)

    def test_steps_run_in_order(self):
        self.put('ssh_folders.json', [])
        ran = []
        steps = {n: lambda _d, n=n: ran.append(n) for n in (2, 3, 4)}
        migrate.upgrade(self.folder, steps, 4, '1.0.0')
        self.assertEqual(ran, [2, 3, 4])

    def test_an_earlier_copy_is_not_overwritten(self):
        self.put('ssh_servers.json', OLD)
        self.put('ssh_servers.until-0.3.0.json', 'precious')
        self.to_two()
        with open(self.path('ssh_servers.until-0.3.0.json')) as handle:
            self.assertEqual(handle.read(), 'precious')
        self.assertEqual(self.get('ssh_servers.until-0.3.0-2.json'), OLD)

    def test_an_unreadable_file_or_failed_step_changes_nothing(self):
        self.put('ssh_servers.json', OLD)
        self.put('ssh_sidebar.json', 'not json')
        with self.assertRaises(migrate.UpgradeError):
            self.to_two()
        os.unlink(self.path('ssh_sidebar.json'))
        with self.assertRaises(migrate.UpgradeError):
            migrate.upgrade(self.folder, {2: lambda d: d['missing']}, 2)
        self.assertEqual(os.listdir(self.folder), ['ssh_servers.json'])

    def test_a_failed_write_restores_the_files(self):
        self.put('ssh_folders.json', [{'name': 'a'}])
        self.put('ssh_servers.json', OLD)
        real = store.write

        def write(path, data):
            if path.endswith('ssh_folders.json'):
                raise OSError('full')
            real(path, data)

        with mock.patch.object(store, 'write', write), \
                self.assertRaises(OSError):
            self.to_two()
        self.assertEqual(self.get('ssh_servers.json'), OLD)
        self.assertFalse(os.path.exists(self.path(migrate.STATE)))

    def test_older_plugin_keeps_a_copy_and_changes_nothing(self):
        self.put('ssh_servers.json', OLD)
        self.put(migrate.STATE, {'format': 7, 'version': '2.0.0'})
        result = migrate.upgrade(self.folder, version='0.4.0')
        self.assertEqual((result.status, result.version), ('newer', '2.0.0'))
        self.assertEqual(self.get('ssh_servers.until-2.0.0.json'), OLD)
        self.assertEqual(self.state(), {'format': 7, 'version': '2.0.0'})
        self.assertEqual(migrate.upgrade(self.folder).backups, [])

    def test_a_damaged_record_counts_as_none(self):
        self.put('ssh_servers.json', OLD)
        for wrong in ('x', {'format': '2', 'version': '1'},
                      {'format': 2, 'version': '../../x'}):
            self.put(migrate.STATE, wrong)
            migrate.upgrade(self.folder, version='0.4.0')
            self.assertEqual(self.state(), {'format': 1, 'version': '0.4.0'})

    def test_old_exports_are_converted_on_import(self):
        self.put('export.json', {'format': transfer.FORMAT, 'version': 1,
                                 'config_format': 1,
                                 'sessions': [{'name': 'a', 'old': 'h'}]})

        def step(documents):
            for session in documents['ssh_servers.json']:
                session['host'] = session.pop('old')

        with mock.patch.object(migrate, 'FORMAT', 2), \
                mock.patch.dict(migrate.STEPS, {2: step}):
            valid, invalid = transfer.read(self.path('export.json'))
        self.assertEqual((valid[0][0]['host'], invalid), ('h', 0))

    def test_every_format_has_its_step(self):
        mock.patch.stopall()
        self.assertEqual(sorted(migrate.STEPS),
                         list(range(2, migrate.FORMAT + 1)))


class Format2(helpers.TestCase):
    """"/" became the separator of folder levels."""

    def test_names_with_a_slash_keep_being_one_folder(self):
        data = os.path.join(self.folder, 'ssh_servers.json')
        store.write(data, [{'name': 'a', 'host': 'h', 'folder': 'DEV/QA'},
                           'wrong entry'])
        store.write(folders.path_for(data), [{'name': 'DEV/QA',
                                              'collapsed': True}])
        result = migrate.upgrade(self.folder)
        self.assertEqual((result.status, result.version),
                         ('upgraded', '0.3.0'))
        listed = folders.load(data, store.load(data))
        self.assertEqual([(f['name'], f['collapsed']) for f in listed],
                         [('DEV-QA', True)])
        with open(os.path.join(
                self.folder, 'ssh_servers.until-0.3.0.json')) as handle:
            self.assertIn('DEV/QA', handle.read())


class Notices(helpers.GtkTestCase):
    """What the sidebar and the command line say about a conversion."""

    def test_sidebar(self):
        from gi.repository import Gtk
        from ssh_sidebar_lib.ui import sidebar
        self.patch(sidebar, 'get_config_dir', return_value=self.folder)
        told = self.patch(sidebar, '_tell_later')
        upgrade = self.patch(migrate, 'upgrade')
        for result, key in (
                (migrate.Result('upgraded', '0.3.0', ['b']),
                 'config_upgraded'),
                (migrate.Result('newer', '2.0.0', ['b']), 'config_newer')):
            upgrade.return_value = result
            sidebar.upgrade_config()
            self.assertEqual(told.call_args[0], (key, 'b'))
        told.reset_mock()
        upgrade.return_value = migrate.Result()
        sidebar.upgrade_config()
        told.assert_not_called()
        upgrade.side_effect = migrate.UpgradeError('broken')
        sidebar.upgrade_config()
        self.assertEqual(told.call_args[0],
                         ('config_upgrade_failed', 'broken'))
        mock.patch.stopall()
        before = set(Gtk.Window.list_toplevels())
        sidebar._tell_later('config_upgraded', 'files', version='0.3.0')
        helpers.pump(100)
        dialog, = [w for w in Gtk.Window.list_toplevels()
                   if isinstance(w, Gtk.MessageDialog) and w not in before]
        self.assertIn('0.3.0', dialog.get_property('text'))
        dialog.response(Gtk.ResponseType.CLOSE)

    def test_command_line(self):
        cli = helpers.load_cli()
        home = os.path.join(self.folder, 'terminator')
        os.makedirs(home)
        with open(os.path.join(home, 'ssh_servers.json'), 'w') as handle:
            json.dump(OLD, handle)
        errors = io.StringIO()
        with mock.patch.dict(os.environ, {'XDG_CONFIG_HOME': self.folder}), \
                mock.patch.object(migrate, 'FORMAT', 2), \
                mock.patch.dict(migrate.STEPS, {2: lambda documents: None}), \
                contextlib.redirect_stderr(errors), \
                contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(cli.main(['list']), 0)
        self.assertIn('ssh_servers.until-0.3.0.json', errors.getvalue())


if __name__ == '__main__':
    unittest.main()
