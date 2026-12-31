"""User preferences, stored in <config>/ssh_sidebar.json (no Gtk here)."""

import json
import os

FILE = 'ssh_sidebar.json'
DEFAULTS = {
    'language': 'system',   # 'system' or a translations/<code>.json code
    'open_on_start': True,  # show the sidebar when a window opens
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
    return {key: data[key] if type(data.get(key)) is type(default)
            else default for key, default in DEFAULTS.items()}


def save(config_dir, **changes):
    """Change some preferences, keeping the others."""
    values = dict(load(config_dir), **changes)
    os.makedirs(config_dir, exist_ok=True)
    path = os.path.join(config_dir, FILE)
    with open(path + '.tmp', 'w', encoding='utf-8') as handle:
        json.dump(values, handle)
        handle.write('\n')
    os.replace(path + '.tmp', path)
