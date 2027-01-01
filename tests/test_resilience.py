"""Wrong, incomplete or badly formatted JSON must not stop the plugin."""

import json
import os
import unittest
from unittest import mock

import helpers
from helpers import GtkTestCase, texts
from ssh_sidebar_lib import files, i18n, store, transfer

if helpers.has_display():
    from ssh_sidebar_lib.ui import panel

A = {'id': 'a', 'name': 'a', 'host': 'h'}
B = {'id': 'b', 'name': 'b', 'host': 'h'}
BAD = [None, 5, 'text', [], {}, {'name': 'x'}, {'host': 'h'},
       {'name': '', 'host': 'h'}, {'name': 5, 'host': 'h'},
       {'name': 'x', 'host': ['h']}, {'name': 'x', 'host': 'a b'},
       {'name': 'x', 'host': 'h', 'port': 'ssh'},
       {'name': 'x', 'host': 'h', 'port': True},
       {'name': 'x', 'host': 'h', 'options': 'A=b'},
       {'name': 'x', 'host': 'h', 'options': [1]},
       {'name': 'x', 'host': 'h', 'x11': 'Z'},
       {'name': 'x', 'host': 'h', 'agent': 'yes'}]


class FileCase(helpers.TestCase):
    def setUp(self):
        super().setUp()
        self.file = os.path.join(self.folder, 'ssh_servers.json')

    def put(self, text):
        mode = 'wb' if isinstance(text, bytes) else 'w'
        with open(self.file, mode) as handle:
            handle.write(text)

    def text(self, path=None):
        with open(path or self.file, errors='replace') as handle:
            return handle.read()

    def names(self):
        return [s['name'] for s in store.load(self.file)]

    def copies(self):
        return [os.path.join(self.folder, n)
                for n in os.listdir(self.folder) if '.broken-' in n]


class WrongEntries(FileCase):
    def test_each_bad_entry_is_ignored(self):
        for bad in BAD:
            with self.subTest(bad=bad):
                self.put(json.dumps([A, bad, B]))
                sessions, ignored, damaged = store.read_file(self.file)
                self.assertEqual([s['name'] for s in sessions], ['a', 'b'])
                self.assertEqual((ignored, damaged), ([bad], False))

    def test_small_slips_are_accepted(self):
        self.put(json.dumps([{'name': 'a', 'host': 'h', 'port': 22,
                              'keepalive': 30, 'user': None, 'extra': 1}]))
        session = store.load(self.file)[0]
        self.assertEqual(
            (session['port'], session['keepalive'], session['user'],
             session['extra']), ('22', '30', '', 1))

    def test_missing_or_repeated_ids_stay_the_same(self):
        self.put(json.dumps([{'name': 'a', 'host': 'h'}, A, A]))
        ids = [s['id'] for s in store.load(self.file)]
        self.assertEqual(len(set(ids)), 3)
        self.assertEqual(ids, [s['id'] for s in store.load(self.file)])

    def test_saving_keeps_the_ignored_entries(self):
        self.put(json.dumps([A, *BAD]))
        store.save(self.file, [dict(store.load(self.file)[0], name='new')])
        data = json.loads(self.text())
        self.assertEqual((data[0]['name'], data[1:]), ('new', BAD))
        self.assertEqual(self.copies(), [])


class BadFormatting(FileCase):
    a, b = json.dumps(A), json.dumps(B)

    def test_what_can_be_read_is_used(self):
        cases = {
            'trailing comma': '[%s, %s,]',
            'missing comma': '[%s %s]',
            'missing bracket': '[%s, %s',
            'comment': '// mine\n[%s, %s]',
            'junk between': '[%s, oops, {"name": }, %s]',
            'truncated entry': '[%s, %s, {"name": "c", "ho',
            'unclosed entry': '[{"name": "c", "host": "h", %s, %s]',
            'wrapped in an object': '{"sessions": [%s, %s]}',
        }
        for label, template in cases.items():
            with self.subTest(label):
                self.put(template % (self.a, self.b))
                sessions, _ignored, damaged = store.read_file(self.file)
                self.assertEqual([s['name'] for s in sessions], ['a', 'b'])
                self.assertTrue(damaged)

    def test_hopeless_contents_give_an_empty_list(self):
        for content in ('{broken', 'null', '42', '"x"', '[' * 100000,
                        '{"a":' * 100000, b'\xff\xfe\x00garbage'):
            with self.subTest(content[:10]):
                self.put(content)
                self.assertEqual(store.load(self.file), [])

    def test_empty_file_is_just_empty(self):
        self.put('  \n')
        self.assertEqual(store.read_file(self.file), ([], [], False))

    def test_invalid_bytes_do_not_hide_the_other_entries(self):
        self.put(b'[' + self.a.encode() + b', \xff]')
        self.assertEqual(self.names(), ['a'])

    def test_saving_copies_the_damaged_file_first(self):
        original = '[%s, {"name": "c",' % self.a
        self.put(original)
        store.save(self.file, store.load(self.file))
        store.save(self.file, store.load(self.file))  # now well formed
        self.assertEqual([self.text(p) for p in self.copies()], [original])
        self.assertEqual(os.stat(self.copies()[0]).st_mode & 0o777, 0o600)
        self.assertEqual(self.names(), ['a'])

    def test_no_copy_means_no_overwrite(self):
        self.put('{')
        with mock.patch.object(files, 'keep_copy', side_effect=OSError), \
                self.assertRaises(OSError):
            store.save(self.file, [])
        self.assertEqual(self.text(), '{')

    def test_import_uses_the_readable_entries(self):
        self.put('{"format": "%s", "sessions": [%s, %s,]}'
                 % (transfer.FORMAT, self.a, self.b))
        items, invalid = transfer.read(self.file)
        self.assertEqual([s['name'] for s, _ in items], ['a', 'b'])
        self.assertEqual(invalid, 1)


class BadTranslations(helpers.TestCase):
    def catalog(self, content):
        with open(os.path.join(self.folder, 'xx.json'), 'w') as handle:
            handle.write(content)
        for name, value in (('FOLDER', self.folder), ('_catalogs', {})):
            patcher = mock.patch.object(i18n, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        return i18n._catalog('xx')

    def test_wrong_shapes_are_dropped(self):
        self.assertEqual(self.catalog('[1]'), {})

    def test_non_text_values_are_dropped(self):
        self.assertEqual(self.catalog('{"a": 1, "b": "B"}'), {'b': 'B'})


class BadPlaceholder(helpers.TestCase):
    def test_falls_back_to_english(self):
        broken = {'en': {'k': 'n={count}'}, 'xx': {'k': 'n={wrong}'}}
        with mock.patch.object(i18n, '_catalogs', broken), \
                mock.patch.object(i18n, 'current', return_value='xx'):
            self.assertEqual(i18n.tr('k', count=2), 'n=2')


@helpers.needs_display
class Sidebar(GtkTestCase):
    def test_shows_the_valid_sessions_and_says_what_it_ignored(self):
        path = os.path.join(self.folder, 'ssh_servers.json')
        self.patch(panel, 'data_file', return_value=path)
        with open(path, 'w') as handle:
            handle.write('[%s, {"name": "x"},]' % json.dumps(A))
        shown = panel.SessionPanel(self.window())
        self.assertEqual(
            [texts(row)[0] for row in shown.list.get_children()], ['a'])
        self.assertTrue(shown.warning.get_visible())
        self.assertIn('formatting errors', shown.warning.get_text())
        store.save(path, store.load(path))
        with open(path, 'w') as handle:
            json.dump([A], handle)
        shown.refresh()
        self.assertFalse(shown.warning.get_visible())


if __name__ == '__main__':
    unittest.main()
