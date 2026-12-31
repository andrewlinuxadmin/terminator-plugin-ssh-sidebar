"""Delete the plugin's files (no Gtk here). The user's data is not touched."""

import os
import shutil

from ssh_sidebar_lib.install import BACKUP, LIB, MAIN, UpdateError


def remove(plugins):
    """Remove the plugin from the plugins folder, and its update backup."""
    if os.path.exists(os.path.join(plugins, '.git')):
        raise UpdateError('this is a git checkout; delete it by hand')
    targets = [os.path.join(plugins, name) for name in (MAIN, LIB)]
    # The main file first: without it Terminator no longer loads anything
    for path in targets:
        if os.path.islink(path) or os.path.isfile(path):
            os.remove(path)  # only the link, never what it points to
        elif os.path.isdir(path):
            shutil.rmtree(path)
    pycache = os.path.join(plugins, '__pycache__')
    if os.path.isdir(pycache):
        for name in os.listdir(pycache):
            if name.startswith(MAIN[:-3] + '.'):
                os.remove(os.path.join(pycache, name))
    shutil.rmtree(os.path.join(os.path.dirname(plugins), BACKUP),
                  ignore_errors=True)
