"""Passwords in the Secret Service (KeePassXC, gnome-keyring, KWallet)."""

import gi

gi.require_version('Secret', '1')
from gi.repository import Secret  # noqa: E402

from ssh_sidebar_lib.i18n import tr  # noqa: E402

PASSWORD = 'password'
PASSPHRASE = 'passphrase'

SCHEMA = Secret.Schema.new(
    'org.terminator.SSHSidebar', Secret.SchemaFlags.NONE,
    {'session': Secret.SchemaAttributeType.STRING,
     'kind': Secret.SchemaAttributeType.STRING})


def _attributes(session_id, kind):
    return {'session': session_id, 'kind': kind}


def store(session_id, kind, label, value):
    if not Secret.password_store_sync(
            SCHEMA, _attributes(session_id, kind), Secret.COLLECTION_DEFAULT,
            label, value, None):
        raise RuntimeError(tr('vault_refused'))


def lookup(session_id, kind):
    return Secret.password_lookup_sync(
        SCHEMA, _attributes(session_id, kind), None)


def clear(session_id, kind):
    # KeePassXC asks before deleting; if denied, the password stays there and the
    # call raises no error. That is why we check.
    Secret.password_clear_sync(SCHEMA, _attributes(session_id, kind), None)
    if lookup(session_id, kind) is not None:
        raise RuntimeError(tr('vault_not_confirmed'))
