# SSH sessions sidebar for Terminator

A Terminator plugin that attaches a sidebar to the main window, where SSH
sessions are registered and opened.

Requirements: Terminator 2.x (tested on 2.1.5), OpenSSH 8.4 or newer, libsecret
and a Secret Service provider (KeePassXC, gnome-keyring or KWallet).

## Installation

```
curl -fsSL https://raw.githubusercontent.com/andrewlinuxadmin/terminator-plugin-ssh-sidebar/refs/heads/main/install.sh | bash
```

Or by hand, copy `ssh_sidebar.py` and the `ssh_sidebar_lib` folder to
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
| `remote_command` | string | | Runs with a terminal (`-t`), then disconnects |
| `after_command` | string | | Runs after connecting and stays connected |

Rules applied when importing:

- Invalid sessions are skipped and counted; the others are imported.
- Unknown fields (including `id`) are ignored.
- For a repeated name you choose to replace or ignore. Replacing overwrites the
  whole session.
- If the file has no password, the saved one is kept only when the destination
  is unchanged (`host`, `user`, `port`, `identity`, `jump`, `options` and
  `extra_args`).

Only import files you trust: `options`, `extra_args`, `remote_command` and
`after_command` can
run commands when you connect.

## Code layout

| File | Contents |
|---|---|
| `../ssh_sidebar.py` | What Terminator loads; only imports the plugin |
| `sidebar.py` | The plugin: attaches the sidebar to the window, reload |
| `cli.py` | Command line interface |
| `about.py` | About window |
| `menus.py` | Menu entries with icons |
| `uninstall.py` | Removes the plugin's files |
| `icons.py`, `icons/` | The plugin's own icons, the same on every system |
| `watcher.py` | Notices changes to the sessions file |
| `update.py`, `install.py`, `update_ui.py`, `version.py` | Updates |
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

## Mistakes in the sessions file

`ssh_servers.json` may be edited by hand, so mistakes do not stop the plugin:

- an entry that is incomplete (no `name` or `host`) or has a wrong value is
  ignored, and written back unchanged when the plugin saves;
- if the file is not valid JSON (a missing comma or bracket, for example), the
  entries that can still be read are used. Before saving over it, the file is
  copied to `ssh_servers.json.broken-<date>-*`.

The sidebar says how many entries it ignored.

## Commands on the server

- **Remote command** runs instead of a shell; the connection ends with it.
- **Run on connect** (`after_command`, `--after-command`) runs and leaves you in a
  shell, for example `export abc=1` or `cd /var/log`. Only one of the two can be
  filled in, on a single line (separate several commands with `;`).

With bash on the server, the command runs inside the interactive shell, after the
usual profile files, so variables, aliases and the current directory stay. It is
not a login shell (`~/.bash_logout` is not run). With other shells, the command
runs first and then a login shell starts, which keeps only exported variables and
the current directory. The server needs `sh`.

## Command line

Sessions can also be created and listed without opening Terminator:

```
~/.config/terminator/plugins/ssh_sidebar_lib/cli.py add "Web server" deploy@web.example.com
~/.config/terminator/plugins/ssh_sidebar_lib/cli.py add db db.example.com -p 2222 -i ~/.ssh/id_db -L 5432:localhost:5432 --ask-password
~/.config/terminator/plugins/ssh_sidebar_lib/cli.py list
```

`cli.py add --help` shows every option. Names must be unique. Passwords are never
command line arguments: use `--ask-password`, `--ask-passphrase` or
`--password-stdin`; they are stored in the keyring. `--file` selects another
sessions file. The open sidebar shows the new session at its next check of the
file.

## Automatic refresh

The sidebar rereads `ssh_servers.json` when it changes. *Preferences > Plugins >
SSHSidebar* sets how often it is checked, in seconds (default 5, `0` turns it
off).

## Updates

When Terminator starts (this can be turned off in the preferences), and from
*Check for updates…* in the sidebar's options menu, the plugin asks GitHub for
the latest release. If it is newer than the installed one you can accept the
update: `ssh_sidebar_lib/` is replaced (and `ssh_sidebar.py` only if it changed) and
the sidebar is reloaded. The previous version is kept in
`~/.config/terminator/ssh_sidebar_backup/`. Links and git checkouts are never
overwritten.

The update trusts the repository's releases: the download is made over HTTPS
and checked for completeness and syntax, but it is not signed.

To publish a release, set `VERSION` in `ssh_sidebar_lib/version.py` and create a
GitHub release tagged `v<VERSION>`.

## Uninstall

Choose *Uninstall plugin…* in the sidebar's options menu and confirm. The plugin
files are deleted and the plugin is disabled, without closing terminals. Your
sessions (`ssh_servers.json`), preferences (`ssh_sidebar.json`) and the passwords
in the keyring are kept, so a new install finds them again.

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
