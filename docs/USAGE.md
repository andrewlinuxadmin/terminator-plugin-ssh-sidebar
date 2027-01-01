# SSH sessions sidebar for Terminator

A Terminator plugin that attaches a sidebar to the main window, where SSH
sessions are registered and opened.

Requirements: Terminator 2.x (tested on 2.1.5), OpenSSH 8.5 or newer, libsecret
and a Secret Service provider (KeePassXC, gnome-keyring or KWallet).

## Installation

```
curl -fsSL https://raw.githubusercontent.com/andrewlinuxadmin/terminator-plugin-ssh-sidebar/refs/heads/main/install.sh | bash
```

It installs the latest release.

Or by hand, copy what is in the `plugin` folder of the repository to
`~/.config/terminator/plugins/`, then enable **SSHSidebar** in
*Preferences > Plugins* and restart Terminator. `ssh_sidebar_lib/askpass.py`
must be executable.

## Usage

- **+** creates a session, the pencil edits it and the trash can removes it.
  Removed sessions can be brought back (see *Removing and restoring*).
- A selected folder can be renamed, deleted or have all its sessions connected
  with the same buttons.
- Double-click a session to connect in a new tab. Right-click it to connect in a
  split or in the current terminal.
- *Connect in a group* (same menu) lists the Terminator groups and types the
  connection in every terminal of the chosen one, in any tab or window. Each
  terminal opens its own session.
- The gear button imports and exports sessions, opens the plugin's page of
  Terminator's preferences, and has **Reload SSH sidebar**,
  which re-reads the plugin without restarting Terminator.
- The terminal context menu shows or hides the sidebar.

Session names are unique (case and surrounding spaces are ignored). The tab or
split opened for a session shows its name.

If the terminal you connect in (current terminal or group) is running a program,
such as an editor or another `ssh`, you are asked first: the command would be
typed into it.

## Keyboard

| Keys | Action |
|---|---|
| `Ctrl+Shift+B` | Show or hide the sidebar |
| `Ctrl+Shift+H` | Show it and type in the search field |
| `Down`, in the search field | Go into the list |
| `Enter`, in the search field | Connect to the first result, which is selected |
| `F2` / `Delete`, in the list | Edit or rename / remove what is selected |
| Menu key or `Shift+F10`, in the list | Open the menu of the selected row |
| `Esc`, in the search field | Clear it, then return to the terminal |

The first two can be changed or removed in the preferences.

A shortcut needs `Ctrl` with `Shift` or `Alt`, or a function key with `Ctrl`,
and cannot be one Terminator already uses. If Terminator is
later given the same keys, its binding wins.

## Several sessions at once

Select them with `Ctrl` or `Shift` and right-click to connect to all in splits,
add them to the favorites, move them to a folder or remove them. Dragging one of
the selected sessions moves all of them. More than eight connections are
confirmed first.

## Favorites, recent and duplicates

*Add to favorites* (context menu) lists a session under **Favorites** at the top.
**Recent** shows the last ones you connected to. *Duplicate…* opens a copy to
adjust; saved passwords are not copied.

## Removing and restoring

A removed session goes to the trash, which keeps the last 100 (a single larger
removal is kept whole), and its saved passwords are deleted from the keyring.
*Restore removed sessions…* (gear menu) brings sessions back, without
passwords, or deletes them for good. A folder deleted meanwhile returns with its
settings. The preferences can delete for good those removed more than a number
of days ago.

## Settings

*Preferences > Plugins > SSHSidebar*:

| Setting | Key in `ssh_sidebar.json` | Default | Meaning |
|---|---|---|---|
| Language | `language` | `"system"` | Languages without a translation show English |
| Open the sidebar when Terminator starts | `open_on_start` | `true` | Applies to windows opened from then on |
| Keep only one folder open at a time | `single_folder` | `false` | Turning it on leaves the first open folder |
| Check the sessions file every | `refresh_interval` | `5` | Seconds; `0` never checks |
| Sidebar font size | `font_size` | `0` | Points, 6 to 32; `0` is the system's |
| Show recent sessions | `show_recent`, `recent_count` | `true`, `5` | The *Recent* list, 1 to 30 sessions |
| Delete removed sessions for good after | `trash_purge`, `trash_days` | `false`, `30` | Done when Terminator starts and when the trash is used |
| Sidebar position | `side` | `"left"` | `"left"` or `"right"` |
| Show or hide the sidebar | `shortcut_toggle` | `"<Control><Shift>b"` | A Gtk accelerator; `""` is none |
| Search a session | `shortcut_search` | `"<Control><Shift>h"` | The same |
| Check for new versions | `check_updates` | `true` | When Terminator starts |

`width`, the sidebar's width in pixels, is saved when you drag its edge. Only the
keys that differ from the default need to be in the file:

```json
{"language": "pt_BR", "side": "right", "font_size": 12, "trash_purge": true}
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

A plain list of sessions (`[{...}, {...}]`) is accepted too. A `folders` list,
`[{"name": "Servers", "defaults": {"user": "deploy"}}]`, gives defaults to
folders that have none. They are shown before being applied; on the command
line, folders that already exist only change with `--folder-defaults`.

`config_format` is written by the export. Exports of 0.3.0 and older lack it and
are recognized by having every field. Any other file without it is read as the
current format.

Only `name` and `host` are required. Omitted fields keep their default. Types
must match exactly (for example, `port` is a string and `agent` is a boolean).

| Field | Type | ssh equivalent | Notes |
|---|---|---|---|
| `name` | string | | Required and unique |
| `folder` | string | | Folder in the sidebar, `/` between levels; empty for none |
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
| `extra_args` | string | | Other options; a word that is not one is refused |
| `remote_command` | string | | Runs with a terminal (`-t`), then disconnects |
| `after_command` | string | | Runs after connecting and stays connected |
| `profile` | string | | Terminator profile of the terminal it opens |
| `color` | string | | `#rrggbb` mark in the list |
| `favorite` | boolean | | Also listed under *Favorites* |

Rules applied when importing:

- Invalid sessions are skipped and counted; the others are imported.
- Unknown fields (including `id`) are ignored.
- For a repeated name you choose to replace or ignore. Replacing overwrites the
  whole session.
- If the file has no password, the saved one is kept only when the effective
  destination is unchanged (`host`, `user`, `port`, `identity`, `jump`,
  `options` and `extra_args`, with what the folders give).

Options that would run programs on your computer (`ProxyCommand`,
`LocalCommand`, `-F`, `-I` and the like) are shown before importing, and removed
unless you keep them (`--allow-commands` on the command line). Still, only import
files you trust: `remote_command` and `after_command` run on the server when you
connect.

The check is a list of what is known to be harmless. Anything else (an unknown
`-o` option, `ControlPath`, `UserKnownHostsFile`, `StrictHostKeyChecking=no`
and so on) is shown before it is imported, as is what lets the other side reach
your computer (`x11`, `agent`, remote forwards, forwards listening on the
network, `GatewayPorts`, `SendEnv`) and, for a session being replaced, a new
command to run on the server. You can import without all of it. The command
line removes what may run programs (unless `--allow-commands`) and warns about
the rest.

Reading another SSH configuration can run programs, so `import --ssh-config
OTHER_FILE` needs `--allow-commands`.

A `jump` host may not have spaces or shell characters, and an imported host,
user or `HostName` may not have shell characters either.

When a command has `'`, `\` or `!`, which shells quote differently, the line
typed in the terminal is `askpass.py --run ID` instead of the `ssh` command.

While `ssh_folders.json` is damaged, saved passwords are not handed to `ssh`,
and connecting a session in a folder asks first: it would go without the
folder's user, port or jump host.

## Mistakes in the sessions file

`ssh_servers.json` may be edited by hand, so mistakes do not stop the plugin:

- an entry that is incomplete (no `name` or `host`) or has a wrong value is
  ignored, and written back unchanged when the plugin saves;
- if the file is not valid JSON (a missing comma or bracket, for example), the
  entries that can still be read are used. Before saving over it, the file is
  copied to `ssh_servers.json.broken-<date>-*`.

The sidebar says how many entries it ignored.

The other files (folders, trash, recent and preferences) are also copied to
`<name>.broken-<date>-*` before a damaged one is rewritten, and the sidebar
names them. A file that is a symbolic link stays one.

## Session form

Every field of the form explains itself when the pointer is over it or its label.
An empty field shows what will be used, including what its folder gives, and a
refused form takes the cursor to the field to correct.

## Folders and search

- Create a folder with the folder button of the sidebar, then **drag** a session
  onto it (or onto a session inside it). Drop it on *No folder*, or below the
  list, to take it out. The context menu has *Move to folder* too.
- Folders can contain folders: *New folder inside…*, or write the path with `/`
  (`Production/Web`).
- Click the folder icon, or double-click the name, to collapse or expand it.
  Right-click a folder to add a session there, connect to all of it in splits,
  rename or delete it. What a deleted folder held goes to the folder above.
- A session may have a description (*Connection* tab), shown when the pointer
  is over it.
- The search field filters by name, user, host, port, folder and description.

The session keeps its folder in `ssh_servers.json`; the list of folders (with
the empty ones and their defaults) is in `ssh_folders.json`.

The two buttons beside the search field open or close every folder. With *Keep
only one folder open at a time*, opening a folder closes the others, and *Open
all folders* is disabled.

A long list scrolls, also while you drag a session to its top or bottom edge.

## Folder defaults

*Folder defaults…* (right-click a folder) sets **user, port, key file, jump
host, profile, color** and **`-o` options** for the sessions in it and in its
subfolders.

- A field left empty in a session takes the folder's value. The nearest folder
  wins over the ones above it, and the session wins over every folder.
- `-o` options **add up**. When the same option is set twice, the nearest one is
  used: the session's, then the subfolder's, then the folder's. `IdentityFile`,
  `CertificateFile`, `SendEnv` and the forwards are all kept, as `ssh` accepts
  several.
- A dedicated field and the matching option count as the same setting (`User`,
  `Port`, and `ProxyJump` or `ProxyCommand` for the jump host).

The session form shows what comes from which folder, what the session replaces,
and the resulting command. The folder's window shows what it gets from the
folders above. The list and the search use the effective user and port.

`-p`, `-l`, `-J` and `-o` in *other ssh arguments* also win over folders.

## Saved passwords and new destinations

A saved password belongs to where it was typed for. When an edit, a move, a
folder setting, renaming or deleting a folder changes where or how a session
connects, the sidebar asks whether to **keep** or **forget** its password. The
command line refuses the change until you add `--keep-password` or
`--forget-password`. An import forgets it and says so.

## Profile and color

A session, or a folder, may have a Terminator **profile**, applied to the tab or
split opened for it (not to the terminal you are already in, nor to a group), and
a **color** mark in the list.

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

`import --ssh-config OTHER_FILE` keeps `-F OTHER_FILE` in each session, so that
the aliases resolve.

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

Sessions and folders can be managed without opening Terminator. To call it from anywhere, link it into your `PATH`:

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
| `duplicate NAME [NEW]` | copy a session, without its passwords |
| `remove NAME [--yes] [--permanent]` | move a session to the trash (or not) and delete its secrets |
| `trash list\|restore NAME\|delete NAME\|empty` | see, bring back or delete for good removed sessions |
| `folder list\|show\|add\|rename\|remove` | manage folders; `show NAME` lists its sessions, subfolders included; `remove` asks before losing settings (`--yes`) |
| `folder defaults NAME [-u -p -i -J -o …] [--clear]` | show or set what its sessions get |
| `export [FILE] [--with-passwords]` | JSON to a file or standard output |
| `import FILE [--replace] [--folder-defaults] [--dry-run]` | import; same names are kept unless `--replace` |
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
arguments it shows the help. `--file` selects another sessions file; folders,
trash and recent are those beside it, shared by the files of that folder. The open sidebar shows changes at its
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

The sidebar rereads `ssh_servers.json` and `ssh_folders.json` when they change. Writes are locked, so the
sidebar and the command line do not undo each other. *Preferences > Plugins >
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

The download is made over HTTPS and checked for completeness and syntax. If the
installed plugin has a `release_signers` file, only a release signed with one of
its keys is accepted; without it, as now, the repository's releases are trusted
as they are.

To publish a release, set `VERSION` in `plugin/ssh_sidebar_lib/version.py` and create a
GitHub release tagged `v<VERSION>`.

## Configuration versions

The configuration files have a format number, recorded in
`ssh_sidebar_format.json` with the newest plugin version that used them. When a
new version changes the format, it first copies `ssh_servers.json`,
`ssh_folders.json` and `ssh_sidebar.json` to names such as
`ssh_servers.until-0.3.0.json`, meaning they worked up to that version, and then
converts them. If a file cannot be read, nothing is changed. An older plugin
that finds a newer format also keeps a copy, and says so. Passwords are in the
keyring and are not part of this.

To go back, close Terminator, rename the copies to the original names, delete
`ssh_sidebar_format.json` and install the older version.

## Reporting a problem

**Whenever you open an issue on GitHub, generate the problem report and attach
it:**

1. Turn on **Debug mode** in *Preferences > Plugins > SSHSidebar*.
2. Repeat what fails.
3. Run the report script that comes with the plugin:

   ```bash
   bash ~/.config/terminator/plugins/ssh_sidebar_lib/report.sh
   ```

4. Read the `ssh-sidebar-report-*.txt` file it leaves in your home folder, write
   at the top what happened and attach it to an
   [issue](https://github.com/andrewlinuxadmin/terminator-plugin-ssh-sidebar/issues).

The report has the versions of the system and of the programs involved, the
state of the configuration files (counts only), the preferences and the last
lines of the debug log. It has no session names, hosts, user names or
passwords, and nothing is sent anywhere. A file name can be given as an
argument. The script works even when the plugin does not open.

The log is `ssh_sidebar_debug.log` in Terminator's configuration folder,
readable only by you. It starts over after 512 KB, keeping the previous one as
`.old`. Turn debug mode off when you are done.

## Uninstall

Choose *Uninstall plugin…* in the sidebar's options menu and confirm. The plugin
files are deleted and the plugin is disabled, without closing terminals. Your
sessions (`ssh_servers.json`, `ssh_folders.json`), the recent list and the trash
(`ssh_recent.json`, `ssh_trash.json`), preferences (`ssh_sidebar.json`) and the passwords
in the keyring are kept, so a new install finds them again.

## Development

Code layout, tests, translations, configuration versions and releases are in
[CONTRIBUTING.md](https://github.com/andrewlinuxadmin/terminator-plugin-ssh-sidebar/blob/main/CONTRIBUTING.md).

Only the `ssh` that the sidebar starts gets the saved secret: jump hosts ask in
the terminal even when their user and address read the same. It is not handed
over either while `ssh_folders.json` is empty, unreadable or has values that
cannot be used. A `password` typed into `ssh_servers.json` is dropped at the
next save.
