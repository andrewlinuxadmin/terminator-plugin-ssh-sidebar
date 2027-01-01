"""Translations (translations/<language>.json) and language preference.

English is the base: a key missing in a language, or a language without a file,
falls back to it. The preference is kept in <config>/ssh_sidebar.json. No Gtk
dependency, so that askpass.py can use it too.
"""

import json
import os

from ssh_sidebar_lib import settings

FOLDER = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                      'translations')
SETTINGS_FILE = settings.FILE
SYSTEM = 'system'
BASE = 'en'

_catalogs = {}
_preference = SYSTEM


def available():
    """{code: the language's own name}, English first."""
    try:
        codes = sorted(name[:-5] for name in os.listdir(FOLDER)
                       if name.endswith('.json'))
    except OSError:  # uninstalled while running: use what is already loaded
        codes = sorted(_catalogs)
    codes.sort(key=lambda code: code != BASE)
    return {code: _catalog(code).get('lang_name', code) for code in codes}


def _catalog(code):
    if code not in _catalogs:
        try:
            with open(os.path.join(FOLDER, code + '.json'),
                      encoding='utf-8') as handle:
                _catalogs[code] = json.load(handle)
        except (OSError, ValueError):
            _catalogs[code] = {}
        catalog = _catalogs[code]
        # A badly written translation falls back to English
        _catalogs[code] = {k: v for k, v in catalog.items()
                           if isinstance(v, str)} \
            if isinstance(catalog, dict) else {}
    return _catalogs[code]


def match(locale_name, codes):
    """The available code for a locale ("pt_BR.UTF-8"), or None."""
    name = locale_name.split('.')[0].split('@')[0].replace('-', '_')
    if not name:
        return None
    if name in ('C', 'POSIX'):
        return BASE
    language, _, country = name.partition('_')
    language, country = language.lower(), country.upper()
    exact = language + ('_' + country if country else '')
    if exact in codes:
        return exact
    if language == 'pt':
        # Only Brazil uses pt_BR; other Portuguese-speaking countries follow pt_PT
        choice = 'pt_PT'
    elif language == 'zh':
        # There is no Traditional Chinese: TW, HK and MO stay in English
        choice = 'zh_CN' if country in ('', 'SG') else None
    else:
        choice = language
    return choice if choice in codes else None


def system_language(environ=None, codes=None):
    """The system language, with the same precedence as gettext."""
    environ = os.environ if environ is None else environ
    codes = available() if codes is None else codes
    messages = next((environ[k] for k in ('LC_ALL', 'LC_MESSAGES', 'LANG')
                     if environ.get(k)), '')
    candidates = [messages]
    # LANGUAGE is a list of preferences, ignored in the C locale
    if messages.split('.')[0] not in ('', 'C', 'POSIX'):
        candidates = environ.get('LANGUAGE', '').split(':') + candidates
    for candidate in candidates:
        found = match(candidate, codes)
        if found:
            return found
    return BASE


def current():
    if _preference != SYSTEM and _preference in available():
        return _preference
    return system_language()


def preference():
    return _preference


def use(choice):
    global _preference
    _preference = choice or SYSTEM


def load(config_dir):
    """Apply the saved preference; missing or invalid file means system."""
    use(settings.load(config_dir)['language'])


def save(config_dir, choice):
    settings.save(config_dir, language=choice)
    use(choice)


RTL = ('ar',)


def tr(key, **values):
    text = _catalog(current()).get(key) or _catalog(BASE).get(key, key)
    if not values:
        return text
    if current() in RTL:  # keep a name or a path in one piece, in its order
        values = {k: v if isinstance(v, int) else '\u2068%s\u2069' % v
                  for k, v in values.items()}
    try:
        return text.format(**values)
    except (KeyError, IndexError, ValueError):  # wrong {placeholder}
        return _catalog(BASE).get(key, key).format(**values)
