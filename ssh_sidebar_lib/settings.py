"""User preferences, stored in <config>/ssh_sidebar.json (no Gtk here)."""

import json
import os

FILE = 'ssh_sidebar.json'
MAX_INTERVAL = 86400
MIN_FONT, MAX_FONT = 6, 32  # points; 0 keeps the system font size
DEFAULTS = {
    'language': 'system',   # 'system' or a translations/<code>.json code
    'open_on_start': True,  # show the sidebar when a window opens
    'refresh_interval': 5,  # seconds between sessions file checks; 0 = never
    'check_updates': True,  # look for a new release when Terminator starts
    'font_size': 0,         # of the sidebar, in points; 0 = system's
    'single_folder': False,  # opening a folder closes the others
}


def load(config_dir):
    """All preferences. Missing or invalid values fall back to the defaults."""
    try:
        with open(os.path.join(config_dir, FILE), encoding='utf-8') as handle:
            data = json.load(handle)
    except (OSError, ValueError):
        data = {}
    if not isinstance(data, dict):
        data = {}
    values = {key: data[key] if type(data.get(key)) is type(default)
              else default for key, default in DEFAULTS.items()}
    if not 0 <= values['refresh_interval'] <= MAX_INTERVAL:
        values['refresh_interval'] = DEFAULTS['refresh_interval']
    size = values['font_size']
    if size and not MIN_FONT <= size <= MAX_FONT:
        values['font_size'] = DEFAULTS['font_size']
    return values


def save(config_dir, **changes):
    """Change some preferences, keeping the others."""
    values = dict(load(config_dir), **changes)
    os.makedirs(config_dir, exist_ok=True)
    path = os.path.join(config_dir, FILE)
    with open(path + '.tmp', 'w', encoding='utf-8') as handle:
        json.dump(values, handle)
        handle.write('\n')
    os.replace(path + '.tmp', path)
