"""User preferences, stored in <config>/ssh_sidebar.json (no Gtk here)."""

import json
import os

from ssh_sidebar_lib import files, locking

FILE = 'ssh_sidebar.json'
MAX_INTERVAL = 86400
MAX_RECENT = 30
MAX_DAYS = 3650
MIN_WIDTH, MAX_WIDTH = 160, 900
MIN_FONT, MAX_FONT = 6, 32  # points; 0 keeps the system font size
DEFAULTS = {
    'language': 'system',   # 'system' or a translations/<code>.json code
    'open_on_start': True,  # show the sidebar when a window opens
    'refresh_interval': 5,  # seconds between sessions file checks; 0 = never
    'check_updates': True,  # look for a new release when Terminator starts
    'debug': False,         # record what the plugin does, to report problems
    'font_size': 0,         # of the sidebar, in points; 0 = system's
    'single_folder': False,  # opening a folder closes the others
    'show_recent': True,     # list the last used sessions under Recent
    'recent_count': 5,       # how many
    'trash_purge': False,    # delete old removed sessions for good
    'trash_days': 30,        # how long they are kept, when purging
    'side': 'left',          # of the window: 'left' or 'right'
    'width': 220,            # of the sidebar, in pixels; follows the dragging
    'sftp': True,            # files panel, unless a session or folder says
    'follow': False,         # it follows "cd": changes what is run on the server
    # command or "desktop:<id>" for the server's files; '' is the system's
    'editor': '',
    'edit_with': 'internal',  # or 'external'
    'edit_wrap': False,      # of the internal editor, and the next ones
    'edit_tab': 4,           # width of a tab
    'edit_spaces': True,     # indent with spaces, in files with no indent yet
    'edit_whitespace': False,
    'edit_trim': False,      # remove trailing spaces on save
    'shortcut_toggle': '<Control><Shift>b',  # show or hide; '' is none
    'shortcut_search': '<Control><Shift>h',  # show it and type a search
}


def load(config_dir):
    """All preferences. Missing or invalid values fall back to the defaults."""
    try:
        with open(os.path.join(config_dir, FILE), encoding='utf-8') as handle:
            data = json.load(handle)
    except (OSError, ValueError, RecursionError):
        data = {}
    if not isinstance(data, dict):
        data = {}
    values = {key: data[key] if type(data.get(key)) is type(default)
              else default for key, default in DEFAULTS.items()}
    if not 0 <= values['refresh_interval'] <= MAX_INTERVAL:
        values['refresh_interval'] = DEFAULTS['refresh_interval']
    if not 1 <= values['recent_count'] <= MAX_RECENT:
        values['recent_count'] = DEFAULTS['recent_count']
    if not 1 <= values['trash_days'] <= MAX_DAYS:
        values['trash_days'] = DEFAULTS['trash_days']
    if values['edit_with'] not in ('internal', 'external'):
        values['edit_with'] = DEFAULTS['edit_with']
    if values['edit_tab'] not in (2, 4, 8):
        values['edit_tab'] = DEFAULTS['edit_tab']
    if values['side'] not in ('left', 'right'):
        values['side'] = DEFAULTS['side']
    if not MIN_WIDTH <= values['width'] <= MAX_WIDTH:
        values['width'] = DEFAULTS['width']
    size = values['font_size']
    if size and not MIN_FONT <= size <= MAX_FONT:
        values['font_size'] = DEFAULTS['font_size']
    return values


def save(config_dir, **changes):
    """Change some preferences, keeping the others."""
    path = os.path.join(config_dir, FILE)
    with locking.lock(path):
        values = dict(load(config_dir), **changes)
        files.write(path, values)
