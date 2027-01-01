import glob
import json
import os
import re
import string
import unittest
from unittest import mock

import helpers
from ssh_sidebar_lib import i18n, settings

LIB = os.path.dirname(i18n.FOLDER)
EXPECTED = {'en', 'pt_BR', 'pt_PT', 'es', 'fr', 'it', 'de', 'ru', 'zh_CN',
            'ja', 'ko', 'ar', 'hi'}


def read(code):
    with open(os.path.join(i18n.FOLDER, code + '.json'),
              encoding='utf-8') as handle:
        return json.load(handle)


def placeholders(text):
    return sorted(field for _, field, _, _ in string.Formatter().parse(text)
                  if field)


class CatalogFiles(unittest.TestCase):
    def test_expected_languages_exist(self):
        self.assertEqual(set(i18n.available()), EXPECTED)

    def test_names_shown_in_the_settings(self):
        names = i18n.available()
        self.assertEqual(list(names)[0], 'en')
        self.assertEqual(names['pt_BR'], 'Português')
        self.assertEqual(names['pt_PT'], 'Português (Portugal)')

    def test_same_keys_and_placeholders_as_english(self):
        english = read('en')
        for code in EXPECTED:
            catalog = read(code)
            with self.subTest(code):
                self.assertEqual(set(catalog), set(english))
                for key, text in catalog.items():
                    self.assertTrue(text.strip(), key)
                    self.assertEqual(placeholders(text),
                                     placeholders(english[key]), key)

    def test_every_key_used_in_the_code_exists(self):
        used = set()
        sources = glob.glob(os.path.join(LIB, '**', '*.py'), recursive=True)
        sources.append(os.path.join(LIB, '..', 'ssh_sidebar.py'))
        for path in sources:
            with open(path, encoding='utf-8') as handle:
                used |= set(re.findall(r"\btr\(\s*'(\w+[a-z0-9])'[,)]",
                                       handle.read()))
        self.assertTrue(used)
        self.assertEqual(used - set(read('en')), set())


class SystemLanguage(unittest.TestCase):
    def check(self, environ, expected):
        self.assertEqual(i18n.system_language(environ), expected, environ)

    def test_locale_names(self):
        for name, expected in (
                ('pt_BR.UTF-8', 'pt_BR'), ('pt_PT.UTF-8', 'pt_PT'),
                ('pt_AO', 'pt_PT'), ('es_AR.UTF-8', 'es'),
                ('fr_CA', 'fr'), ('de_AT@euro', 'de'),
                ('zh_CN.UTF-8', 'zh_CN'), ('zh_SG', 'zh_CN'),
                ('zh_TW.UTF-8', 'en'), ('ar_EG', 'ar'), ('hi_IN', 'hi'),
                ('sv_SE.UTF-8', 'en'), ('C', 'en'), ('POSIX', 'en'), ('', 'en')):
            self.check({'LANG': name}, expected)
        self.check({}, 'en')

    def test_precedence(self):
        self.check({'LANG': 'fr_FR', 'LC_MESSAGES': 'it_IT'}, 'it')
        self.check({'LC_MESSAGES': 'it_IT', 'LC_ALL': 'de_DE'}, 'de')
        self.check({'LANG': 'fr_FR', 'LANGUAGE': 'sv:es:it'}, 'es')
        self.check({'LANG': 'fr_FR', 'LANGUAGE': 'sv'}, 'fr')

    def test_language_variable_is_ignored_in_c_locale(self):
        self.check({'LANG': 'C.UTF-8', 'LANGUAGE': 'fr'}, 'en')


class Preference(helpers.TestCase):
    def test_saved_choice_wins_over_system(self):
        i18n.save(self.folder, 'fr')
        i18n.use('en')
        i18n.load(self.folder)
        with mock.patch.dict(os.environ, {'LANG': 'de_DE'}, clear=True):
            self.assertEqual(i18n.current(), 'fr')
            self.assertEqual(i18n.tr('cancel'), 'Annuler')

    def test_system_choice_follows_the_environment(self):
        i18n.save(self.folder, i18n.SYSTEM)
        with mock.patch.dict(os.environ, {'LANG': 'pt_BR.UTF-8'}, clear=True):
            self.assertEqual(i18n.tr('cancel'), 'Cancelar')

    def test_missing_or_broken_settings_mean_system(self):
        for content in (None, '{broken', '[]', '{"language": 5}'):
            if content is not None:
                path = os.path.join(self.folder, i18n.SETTINGS_FILE)
                with open(path, 'w') as handle:
                    handle.write(content)
            i18n.use('fr')
            i18n.load(self.folder)
            self.assertEqual(i18n.preference(), i18n.SYSTEM, content)

    def test_removed_language_falls_back_to_system(self):
        i18n.use('xx')
        with mock.patch.dict(os.environ, {'LANG': 'it_IT'}, clear=True):
            self.assertEqual(i18n.current(), 'it')

    def test_missing_translation_falls_back_to_english(self):
        catalogs = {'fr': {'save': 'Enregistrer'}}
        with mock.patch.dict(i18n._catalogs, catalogs):
            i18n.use('fr')
            self.assertEqual(i18n.tr('save'), 'Enregistrer')
            self.assertEqual(i18n.tr('cancel'), 'Cancel')
            self.assertEqual(i18n.tr('no_such_key'), 'no_such_key')

    def test_values_are_inserted(self):
        self.assertEqual(i18n.tr('remove_question', name='{x}'),
                         'Remove the session "{x}"?')


class Settings(helpers.TestCase):
    def test_defaults(self):
        self.assertEqual(settings.load(self.folder),
                         dict(
            language='system', open_on_start=True, refresh_interval=5,
            font_size=0,
            check_updates=True, debug=False, single_folder=False, show_recent=True, recent_count=5, trash_purge=False, trash_days=30, side='left', width=220, shortcut_toggle='<Control><Shift>b', shortcut_search='<Control><Shift>h',
            sftp=True, follow=False, editor='', edit_with='internal',
            edit_wrap=False, edit_tab=4, edit_spaces=True,
            edit_whitespace=False, edit_trim=False))

    def test_changing_one_value_keeps_the_others(self):
        settings.save(self.folder, open_on_start=False)
        i18n.save(self.folder, 'de')
        self.assertEqual(settings.load(self.folder),
                         dict(
            settings.DEFAULTS, language='de', open_on_start=False))

    def test_wrong_types_fall_back_to_the_defaults(self):
        with open(os.path.join(self.folder, settings.FILE), 'w') as handle:
            handle.write('{"open_on_start": "no", "language": null}')
        self.assertEqual(settings.load(self.folder), settings.DEFAULTS)


class Uninstalled(helpers.TestCase):
    def test_texts_still_work_when_the_files_are_gone(self):
        i18n.use(i18n.SYSTEM)
        i18n.tr('close')  # loaded before the folder disappears
        with mock.patch.object(i18n, 'FOLDER',
                               os.path.join(self.folder, 'gone')):
            self.assertIsInstance(i18n.tr('uninstall_done'), str)


if __name__ == '__main__':
    unittest.main()
