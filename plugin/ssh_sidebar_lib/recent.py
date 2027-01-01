"""The sessions connected to last, newest first (no Gtk here)."""

import json
import os

from ssh_sidebar_lib import store

FILE = 'ssh_recent.json'
KEPT = 30


def load(data_file):
    """The ids; [] if the file is missing or wrong."""
    try:
        with open(os.path.join(os.path.dirname(data_file), FILE),
                  encoding='utf-8') as handle:
            data = json.load(handle)
    except (OSError, ValueError, RecursionError):
        return []
    return [i for i in data if isinstance(i, str)] if isinstance(
        data, list) else []


def add(data_file, session_id):
    """Record a connection. Failing to do so must not stop it."""
    try:
        with store.lock(data_file):
            ids = [session_id] + [i for i in load(data_file)
                                  if i != session_id]
            store.write(os.path.join(os.path.dirname(data_file), FILE),
                        ids[:KEPT])
    except OSError:
        pass
