"""Passwords in the Secret Service (KeePassXC, gnome-keyring, KWallet)."""

import contextlib
import threading

import gi

gi.require_version('Secret', '1')
from gi.repository import GLib, Secret  # noqa: E402

from ssh_sidebar_lib import log  # noqa: E402
from ssh_sidebar_lib.i18n import tr  # noqa: E402

PASSWORD = 'password'
PASSPHRASE = 'passphrase'

SCHEMA = Secret.Schema.new(
    'org.terminator.SSHSidebar', Secret.SchemaFlags.NONE,
    {'session': Secret.SchemaAttributeType.STRING,
     'kind': Secret.SchemaAttributeType.STRING})


# Set by the panel: a context manager that stops clicks while the keyring waits
guard = contextlib.nullcontext


def _responsive(function, *args):
    """function(*args), keeping the interface alive while the keyring answers.

    It may take as long as the user needs to unlock it. Inside a running main
    loop the call goes to a thread; elsewhere (command line, askpass) it is
    just called.
    """
    if (not GLib.main_depth()
            or threading.current_thread() is not threading.main_thread()):
        return function(*args)
    loop = GLib.MainLoop()
    outcome = {}

    def work():
        try:
            outcome['value'] = function(*args)
        except BaseException as ex:
            outcome['error'] = ex
        GLib.idle_add(loop.quit)

    threading.Thread(target=work, daemon=True).start()
    with guard():
        loop.run()
    if 'error' in outcome:
        log.error('keyring_failed', outcome['error'])
        raise outcome['error']
    return outcome['value']


def _attributes(session_id, kind):
    return {'session': session_id, 'kind': kind}


def store(session_id, kind, label, value):
    if not _responsive(
            Secret.password_store_sync, SCHEMA, _attributes(session_id, kind),
            Secret.COLLECTION_DEFAULT, label, value, None):
        raise RuntimeError(tr('vault_refused'))


def lookup(session_id, kind):
    return _responsive(Secret.password_lookup_sync,
                       SCHEMA, _attributes(session_id, kind), None)


def clear(session_id, kind):
    # KeePassXC asks before deleting; if denied, the password stays there and the
    # call raises no error. That is why we check.
    _responsive(Secret.password_clear_sync,
                SCHEMA, _attributes(session_id, kind), None)
    if lookup(session_id, kind) is not None:
        raise RuntimeError(tr('vault_not_confirmed'))
