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
- *Connect in a group* (same menu) lists the Terminator groups and types the
  connection in every terminal of the chosen one, in any tab or window. Each
  terminal opens its own session.
- The gear button imports and exports sessions, opens the plugin's page of
  Terminator's preferences, and has **Reload SSH sidebar**,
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
| `folder` | string | | Folder in the sidebar; empty for none |
| `description` | string | | Free text, several lines allowed |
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
| `ssh-sidebar-cli.py` | Command line interface |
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
| `folders.py`, `tree.py` | Folders, search and drag and drop |
| `transfer.py`, `transfer_ui.py` | Import and export |
| `sshconfig.py`, `sshconfig_ui.py` | Import from `~/.ssh/config` |
| `settings.py`, `prefs_page.py` | Preferences and their page |
| `fonts.py` | Font size of the sidebar |
| `ssh-sidebar-cli.py`, `completion.py` | Command line and shell completion |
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

## Session form

Every field of the form explains itself when the pointer is over it or its label.

## Folders and search

- Create a folder with the folder button of the sidebar, then **drag** a session
  onto it (or onto a session inside it). Drop it on *No folder*, or below the
  list, to take it out. The context menu has *Move to folder* too.
- Click the folder icon, or double-click the name, to collapse or expand it.
  Right-click a folder to add a session there, rename or delete it. Deleting a
  folder keeps its sessions.
- A session may have a description (*Connection* tab), shown when the pointer
  is over it.
- The search field filters by name, user, host, port, folder and description; `Enter`
  connects to the first result and `Esc` clears it.

Folders have one level. The session keeps its folder in `ssh_servers.json`; the
list of folders (with the empty ones) is in `ssh_folders.json`. Exports keep the
folder of each session, but not empty folders. On the command line:
`ssh-sidebar-cli.py add NAME HOST --folder Servers`.

## Hosts from `~/.ssh/config`

*Import from ~/.ssh/config…* (options menu) lists the hosts found, including
files brought in by `Include`, so you can choose. Each session is named after the
alias and connects to it, so `ssh` keeps applying your configuration (user, port,
key, jump host, wildcard defaults). Left out, with the reason shown:

- patterns (`Host *`, `*.example.com`, `web?`, `!name`); `Match` blocks are not
  hosts either;
- code hosting used by git (user `git`, or GitHub, GitLab, Bitbucket, Codeberg,
  SourceHut, Azure DevOps and Google source servers);
- entries that do not open a shell: `SessionType none`, `RequestTTY no`, or a
  `RemoteCommand` without `RequestTTY yes`;
- names that `ssh` rejects.

Hosts already in the sidebar (same name, alias or `user@host:port`) are marked
and start unticked.

Only the first name of a `Host` line with several is listed. A name that is
already in the sidebar asks whether to replace or ignore it.

## Extra `-o` options

In the *Advanced* tab, one option per line, written `Key=value` without spaces
around `=` and without `-o`:

```
StrictHostKeyChecking=no
ProxyCommand=ncat --proxy-type socks5 --proxy 127.0.0.1:1080 %h %p
```

Before saving, the form and the command line check the format and ask `ssh`
whether it knows the option and accepts the value.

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

Everything can be done without opening Terminator. To call it from anywhere, link it into your `PATH`:

```
ln -s ~/.config/terminator/plugins/ssh_sidebar_lib/ssh-sidebar-cli.py ~/.local/bin/
```

| Command | What it does |
|---|---|
| `list [WORD…] [--folder F] [--json]` | list or search the sessions |
| `show NAME [--json]` | every field and the `ssh` command |
| `connect NAME` | connect in this terminal |
| `add NAME [user@]HOST [options]` | create a session |
| `edit NAME [options]` | change only what is given (`--name`, `-H HOST`, `--no-compress`, `--forget-password`, …) |
| `remove NAME [--yes]` | delete a session and its secrets |
| `folder list\|show\|add\|rename\|remove` | manage folders; `show NAME` lists its sessions |
| `export [FILE] [--with-passwords]` | JSON to a file or standard output |
| `import FILE [--replace] [--dry-run]` | import; same names are kept unless `--replace` |
| `import --ssh-config [FILE]` | import the hosts of `~/.ssh/config` |
| `completion SHELL` | completion script |

```
ssh-sidebar-cli.py add "Web server" deploy@web.example.com --folder Production
ssh-sidebar-cli.py add db db.example.com -p 2222 -i ~/.ssh/id_db -L 5432:localhost:5432 --ask-password
ssh-sidebar-cli.py edit db --description "Main database"
ssh-sidebar-cli.py list
```

On a terminal `list` shows a table grouped by folder; in a pipe it writes tab
separated lines
(name, address, folder). `COMMAND --help` shows every option. Names are unique.
Passwords are never command line arguments: use `--ask-password`,
`--ask-passphrase` or `--password-stdin`; they are stored in the keyring.
Without
arguments it shows the help. `--file` selects another sessions file. The open sidebar shows changes at its
next check of the file.

### Shell completion

Completes commands, options, session and folder names, `-o` option names and the
hosts of `~/.ssh/config`, for `ssh-sidebar-cli.py`.

| Shell | Setup |
|---|---|
| bash | `echo 'source <(ssh-sidebar-cli.py completion bash)' >> ~/.bashrc` |
| zsh | `echo 'source <(ssh-sidebar-cli.py completion zsh)' >> ~/.zshrc` (after `compinit`) |
| fish | `ssh-sidebar-cli.py completion fish > ~/.config/fish/completions/ssh-sidebar-cli.py.fish` |
| nushell | `ssh-sidebar-cli.py completion nushell \| save -f ~/.config/nushell/ssh-sidebar.nu`, then add `source ssh-sidebar.nu` to `config.nu` (completes the `ssh-sidebar-cli.py` name) |
| PowerShell | `ssh-sidebar-cli.py completion powershell >> $PROFILE` |

The script calls the copy installed in Terminator's plugins folder, wherever it
was generated from (or the one that generated it, if the plugin is not installed).
The bash and nushell scripts are tested; zsh, fish and PowerShell are not.

## Font size

*Preferences > Plugins > SSHSidebar* sets the font size of the sidebar (session
and folder names, addresses and search), in points from 6 to 32. `0`, the
default, keeps the system font size. It applies immediately.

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
sessions (`ssh_servers.json`, `ssh_folders.json`), preferences (`ssh_sidebar.json`) and the passwords
in the keyring are kept, so a new install finds them again.

## Tests

From the repository root (from an installed copy, prefix the path with
`plugins/`):

```
ssh_sidebar_lib/tests/run.py                              # unit tests
ssh_sidebar_lib/tests/run.py --integration                # plus real Terminators
ssh_sidebar_lib/tests/run.py --integration --headless     # the same, no windows
ssh_sidebar_lib/tests/run.py --integration --headless --x11   # force X11
```

`run.py` runs each test module, and each integration scenario, in its own
process (`-j` sets how many at once, 8 at most by default). `--headless` needs
`dbus-run-session` and either `mutter` or `xvfb-run`.

The session is detected: started under X.org the tests run on X11, under
Wayland on Wayland. `--x11` forces X11 in a Wayland session. Headless X11 uses
Xvfb if it is installed, otherwise the Xwayland of mutter.

The result of each test is printed as soon as it finishes, with its number
(`#41`), which changes only when tests are added or removed. `--list` prints the
numbers and `--test 41` runs that test alone.

Interface tests need a graphical session and are skipped without one. No test
uses the real keyring or changes your configuration.

The integration tests start a real Terminator, with a temporary home and
configuration folder, to check layouts, the connection modes, reloading,
updating, uninstalling and the startup setting.

The usual `python3 -m unittest discover -s ssh_sidebar_lib/tests` also works,
one test at a time.

### Another Terminator version

`with_terminator.py` runs the tests against a release of Terminator downloaded
from GitHub, without installing it. From the repository root, `./test.sh` calls it
with the same arguments:

```
ssh_sidebar_lib/tests/with_terminator.py              # latest release
ssh_sidebar_lib/tests/with_terminator.py 2.1.4        # that release
ssh_sidebar_lib/tests/with_terminator.py --unit-only  # skip the real Terminators
ssh_sidebar_lib/tests/with_terminator.py --visible    # windows on your screen
ssh_sidebar_lib/tests/with_terminator.py --x11        # force X11 under Wayland
ssh_sidebar_lib/tests/with_terminator.py --list       # number the tests
ssh_sidebar_lib/tests/with_terminator.py --test 41    # only that test
ssh_sidebar_lib/tests/with_terminator.py --terminator-latest     # print the newest release
```

Downloads are kept in `~/.cache/terminator-ssh-sidebar/versions` (`--cache`
changes it). The tests get a temporary `HOME`, temporary configuration, data and
runtime folders and their own D-Bus session, and the script checks afterwards
that no file in your Terminator configuration folder changed. Python, Gtk and
the libraries Terminator needs still come from the system, as do `mutter` and
`dbus-run-session`, used unless `--visible` is given.
