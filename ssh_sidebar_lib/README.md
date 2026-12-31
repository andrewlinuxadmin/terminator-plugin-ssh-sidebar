# SSH sessions sidebar for Terminator

A Terminator plugin that attaches a sidebar to the main window, where SSH
sessions are registered and opened.

Requirements: Terminator 2.x (tested on 2.1.5), OpenSSH 8.4 or newer, libsecret
and a Secret Service provider (KeePassXC, gnome-keyring or KWallet).

## Installation

Copy `ssh_sidebar.py` and the `ssh_sidebar_lib` folder to
`~/.config/terminator/plugins/`, then enable **SSHSidebar** in
*Preferences > Plugins* and restart Terminator. `ssh_sidebar_lib/askpass.py`
must be executable.

## Usage

- **+** creates a session, the pencil edits it and the trash can removes it.
- Double-click a session to connect in a new tab. Right-click it to connect in a
  split or in the current terminal.
- The gear button imports and exports sessions, and has **Reload SSH sidebar**,
  which re-reads the plugin without restarting Terminator.
- The terminal context menu shows or hides the sidebar.

Session names are unique (case and surrounding spaces are ignored).

## Settings

*Preferences > Plugins > SSHSidebar*:

| Setting | Default | Meaning |
|---|---|---|
| Language | System default | Languages without a translation show English |
| Open the sidebar when Terminator starts | on | Applies to windows opened from then on |

They are stored in `~/.config/terminator/ssh_sidebar.json`:

```json
{"language": "system", "open_on_start": true}
```

## Passwords

Sessions are saved in `~/.config/terminator/ssh_servers.json`, without
passwords. Passwords and key passphrases are kept in the keyring.

A saved password is only given to `ssh` when it asks for the password of the
session's own destination, once per connection. Jump hosts, two-factor codes and
host key confirmations are asked in the terminal.

## Importing and exporting

Exporting asks whether to include passwords. If you include them they are
written **in plain text**, so protect or delete the file afterwards.

### How to create a file to import

Write a UTF-8 JSON file with this structure:

```json
{
  "format": "terminator-ssh-sidebar",
  "version": 1,
  "sessions": [
    {
      "name": "Web server",
      "host": "web.example.com",
      "user": "deploy",
      "password": "change-me"
    },
    {
      "name": "Database through the bastion",
      "host": "10.0.0.5",
      "port": "2222",
      "user": "admin",
      "identity": "~/.ssh/id_ed25519",
      "passphrase": "change-me-too",
      "jump": "admin@bastion.example.com",
      "compress": true,
      "keepalive": "60",
      "local_forwards": "5432:localhost:5432 8080:localhost:80",
      "options": ["StrictHostKeyChecking=accept-new"]
    },
    {
      "name": "Graphical host",
      "host": "lab.example.com",
      "x11": "X",
      "agent": true,
      "extra_args": "-4",
      "remote_command": "tmux new -A -s main"
    }
  ]
}
```

A plain list of sessions (`[{...}, {...}]`) is accepted too.

Only `name` and `host` are required. Omitted fields keep their default. Types
must match exactly (for example, `port` is a string and `agent` is a boolean).

| Field | Type | ssh equivalent | Notes |
|---|---|---|---|
| `name` | string | | Required and unique |
| `host` | string | destination | Required; no user, spaces or leading `-` |
| `port` | string | `-p` | `"1"` to `"65535"` |
| `user` | string | `user@` | |
| `password` | string | | Stored in the keyring |
| `identity` | string | `-i` | Path to the private key |
| `passphrase` | string | | Key passphrase, stored in the keyring |
| `x11` | string | `-X` / `-Y` | `""`, `"X"` or `"Y"` |
| `agent` | boolean | `-A` | |
| `compress` | boolean | `-C` | |
| `verbose` | boolean | `-v` | |
| `jump` | string | `-J` | |
| `keepalive` | string | `-o ServerAliveInterval=` | Seconds |
| `local_forwards` | string | `-L` | Space separated |
| `remote_forwards` | string | `-R` | Space separated |
| `dynamic_forwards` | string | `-D` | Space separated |
| `options` | list of strings | `-o` | Each one as `Key=value` |
| `extra_args` | string | | Any other arguments |
| `remote_command` | string | | Runs with a terminal (`-t`) |

Rules applied when importing:

- Invalid sessions are skipped and counted; the others are imported.
- Unknown fields (including `id`) are ignored.
- For a repeated name you choose to replace or ignore. Replacing overwrites the
  whole session.
- If the file has no password, the saved one is kept only when the destination
  is unchanged (`host`, `user`, `port`, `identity`, `jump`, `options` and
  `extra_args`).

Only import files you trust: `options`, `extra_args` and `remote_command` can
run commands when you connect.

## Code layout

| File | Contents |
|---|---|
| `../ssh_sidebar.py` | The plugin: attaches the sidebar to the window |
| `panel.py` | Session list, context menu and connection |
| `dialog.py` | Session form |
| `store.py` | `ssh_servers.json` and validation |
| `vault.py` | Keyring access |
| `command.py` | Builds the `ssh` command |
| `askpass.py` | Gives the password to `ssh` |
| `transfer.py`, `transfer_ui.py` | Import and export |
| `settings.py`, `prefs_page.py` | Preferences and their page |
| `i18n.py`, `translations/` | One JSON file per language; English is the base |
| `tests/` | Unit tests |

To add a language, copy `translations/en.json` to `<code>.json` (for example
`nl.json`) and translate the values. Keep the `{placeholders}`.

## Tests

From the repository root (from an installed copy, prefix the path with
`plugins/`):

```
python3 -m unittest discover -s ssh_sidebar_lib/tests
```

Interface tests need a graphical session and are skipped without one. No test
uses the real keyring or changes your configuration.

The integration tests start a real Terminator, with a temporary home and
configuration folder, to check layouts, the four connection modes, reloading and
the startup setting. They are opt-in because windows appear on screen for about a
minute:

```
SSH_SIDEBAR_INTEGRATION=1 python3 -m unittest discover -s ssh_sidebar_lib/tests
```

To run everything without windows, use a headless compositor:

```
dbus-run-session -- mutter --headless --wayland --no-x11 \
    --virtual-monitor 1600x900 -- \
    env SSH_SIDEBAR_INTEGRATION=1 \
    python3 -m unittest discover -s ssh_sidebar_lib/tests
```
