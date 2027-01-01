# SSH sessions sidebar for Terminator

A Terminator plugin that attaches a sidebar to the main window, where SSH
sessions are registered and opened.

Requirements: Terminator 2.x (tested on 2.1.5), OpenSSH 8.5 or newer, libsecret
and a Secret Service provider (KeePassXC, gnome-keyring or KWallet). Optional:
GtkSourceView, for syntax highlighting in the editor of files, and a desktop
notification service (any freedesktop one), for the notice of an external
editor's upload. The server needs nothing installed for the *Files* tab beyond
what is said in *Files of the server*.

## Installation

```bash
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

## Files of the server

The **Files** tab of the sidebar shows the files of the server of the terminal
that has the focus, for connections started from the sidebar. The header says
which server is listed, and the questions before deleting, moving or replacing
say it again. The tab opens channels in the terminal's own `ssh` connection
(`ControlMaster`), so no password or two-factor code is asked again. An `ssh`
typed by hand is not covered (save it first: see *Saving a terminal's
session*). When a connection the tab was showing ends, it says which one, with
the **Reconnect** button, which connects the saved session again in the same
terminal. Messages of what went well go away when the connection ends or
another is shown; a failure you have not seen stays, and so does what a
transfer left halfway until the next connection.

- The header shows the session's color and name, with the address below. The
  list says whether a folder is still being read (a spinner) or is empty.
- Browse with double-click, the *parent folder* button or by typing a path.
  Folders can also be expanded in place, and *Open* in a folder's menu enters
  it. The *Refresh* button reads the folder again. The eye button shows hidden
  files. A link has an arrow after its name. Rest
  the pointer on an entry to see its permissions and date. *Sort by* (context
  menu) orders by name, size or date.
- **Download**, **Download as tar.gz** and **Upload files/folders** (toolbar and
  context menu; the tooltip of the upload button names the folder they go to,
  and *Download* needs a selection). Files dragged from the file manager are uploaded to the folder
  they are dropped on, after a question that names them and the server.
- **New folder**, **Rename** (`F2`), **Move to** (or drag onto a folder),
  **Permissions** and **Delete** (`Delete`), which asks first. Deleting removes a
  folder with what it holds, without following links. Renaming and moving never
  replace what exists; downloads and uploads ask before replacing. A link has no
  permissions of its own, so *Permissions* does not apply to it. When several
  items have different permissions, their boxes start in between and each item
  keeps its own bits unless you set the box (typing a number sets them all).
  With a folder selected, **Also everything inside the folders** changes the
  whole tree, after a question, using `chmod` and `find` on the server. Execute
  is added only to folders and to files that can already run; special bits are
  not spread and links are not followed. Removing execute changes files only, so
  folders stay open (`700` leaves them `711` if they were open to others),
  unless you also turn on **Apply to folders exactly**: folders then get the
  chosen bits, and without execute they cannot be entered, by you or others.
  They are changed from the deepest up, so none is left half done. It needs a shell that sees the same folders. A
  path that cannot be listed leaves the folder shown, with the error.
- **Owner and group** (context menu) shows who owns the entry and changes the
  owner, the group or both, by name or number, optionally with everything inside
  the selected folders. A field left empty or unchanged keeps what each file has, also inside
  folders (with several items the fields start empty). It asks before,
  naming the server, and never follows a link (a link is changed itself, or
  skipped where the server cannot do that). An account that only has SFTP takes
  numbers only. Changing the owner usually needs root on the server; the refusal
  is shown.
- **Edit** a text file (double-click it, or the context menu), in the internal
  editor or in one of your own: see *Editing files* below.

| Keys, in the file list | Action |
| --- | --- |
| `Enter` | Enter a folder, or edit a file |
| `Backspace` | Parent folder |
| `F5` | Refresh |
| `F2` | Rename |
| `Delete` | Delete, after a question |
| Menu key or `Shift+F10` | Context menu |

Downloading over files that exist asks whether to skip or replace them. An
interrupted download is not resumed: download it again.

### Transfers

Transfers run one after the other. Below a progress bar are the percentage, what
was done of the total, the speed and the time left for the running transfer; the
time appears once enough was measured, and only when the total is known. The
stop button beside it cancels the transfer; with others waiting it asks whether
to cancel this one or all. A file an editor is saving is never cancelled by it. A
file that is already being written into (see *How a file is saved*) is finished
first, so that it is not left cut short. When a transfer ends, the tab says how
many files went where; after a download, **Open folder** shows them.

- Downloads check the free space first, and a file that arrives shorter than it
  is on the server is reported.
- A downloaded file gets the read and write permissions it has on the server,
  never the execute ones.
- What was already sent of a cancelled or interrupted upload stays on the server.
  Upload it again and choose **Resume** (offered when something there is smaller,
  or is a folder): if what is there is the start of your
  file, only the rest is sent; otherwise you are asked whether to replace it.
  Comparing needs `sha256sum` on the server.
- An upload never writes through a link on the server: it is left as it is and
  named in the list of what was skipped.
- An upload over a file of up to 10 MB saves it as the editor does (see *How a
  file is saved*). Over a larger one it writes into the file, keeping its owner
  and permissions, as `scp` does; until it ends, that file is incomplete. Where
  no copy could be kept while saving, that upload stops and the file is not
  changed.
- Logging out in the terminal waits for the transfer that uses its connection,
  and closing the Terminator window asks first if a transfer is running or an
  edited file was not sent.

Inside a folder that is downloaded or uploaded, symbolic links, devices, sockets
and pipes are left out, and so are files that cannot be read and names that
could not be created safely here (with control characters, for example); a list
of what was left out is shown. A tar.gz made by the server keeps links as `tar`
stores them, and its content is whatever the server chose to put there: check it
before extracting. One the server makes is stopped at 32 GB, or when it does not
fit in the free space. Without `tar` or `gzip` on the server, and for an account
that only has SFTP, the tar.gz is made on your computer, without links. A
selection from several folders is stored relative to the folder that holds them
all.

Deleting a folder and changing owners use `rm -rf` and `chown -R` on the server
only after checking that the shell sees the very folder SFTP shows (an empty
file is made there over SFTP and looked for). Where it does not, as with an SFTP
root of its own, the entries are handled one by one over SFTP. The same check is
made before a file is saved with commands and before `sha256sum` is used to
resume an upload; where it fails, SFTP alone is used. In a folder that takes no
new file, a save uses commands only if size, date, permissions and contents are
the same on both sides. A tar.gz is made by the server only after the marker check; else it
is made on your computer. A file over 64 MB is not written into over SFTP, since
no copy of it is kept.

If the server refuses the SFTP subsystem, the same actions use commands over
`ssh`, which need `sh` there. Cancelling a deletion made this way does not stop the `rm`
already running on the server. A server that allows only one session per
connection (`MaxSessions 1`) has no channel left for the panel.

### What the server has to have

Connecting needs nothing on the server beyond its login shell. With SFTP the
panel works without any command. Commands are used when they are there and they
make a better job of it; when one is not, the action goes another way or is
refused, with a message naming the command, before anything is changed.

| Missing on the server | With SFTP | Without SFTP (commands) |
| --- | --- | --- |
| `sh` | All work but recursive permissions; tar.gz is made on your computer | The panel cannot be used |
| `cat` | Saving and transfers go over SFTP | No reading or writing of files |
| `stat` | All work; owners are shown as numbers | Nothing but listing, which needs GNU `find` |
| `find` | Recursive permissions are refused | Listing works; recursive permissions are refused |
| `rm` | Deleting and saving go over SFTP | No deleting or saving |
| `mv`, `mkdir`, `rmdir`, `readlink` | Not used | The action that needs it is refused |
| `chmod` | Recursive permissions are refused | Permissions cannot be changed; new files stay private (`0600`) |
| `chown` | Only numbers are accepted | Owner and group cannot be changed |
| `cp` | Not used | Not needed (`cat` makes the copy) |
| `mktemp` | A save into a read-only folder asks before writing without a copy | The same |
| `sha256sum`, `head` | Resuming reads the server's part again to compare it | The same |
| `tar`, `gzip` | tar.gz is made on your computer | The same |
| `base64` | Not used | Not used |

BusyBox and BSD forms of `stat` and `find` are handled.

### The connection

With the panel on, the connection is the usual one, shared with it: nothing is
run on the server that was not run before. The line typed in the terminal is
`askpass.py … --run ID` instead of the `ssh` command. In a new tab or split,
`askpass.py` clears that line off the screen and shows `ssh user@host` in its
place (the same with a saved password). In the current terminal, or in a group,
the line stays: nothing already on your screen is cleared. It holds no secret. If your `ssh`
configuration (or the session's options) already sets a `ControlPath`, it is
kept, and the panel works only if that configuration opens a shared connection
there.

Turn the panel off for a session (*Options* tab), a folder (*Folder defaults*)
or everything (*Preferences > Plugins*, on by default). The nearest setting wins,
and with it off the connection is made exactly as without the panel. On the
command line: `--sftp on|off|inherit` on `add`, `edit` and `folder defaults`.

### Limits and known limitations

- Only connections started from the sidebar are covered, not an `ssh` typed in
  the terminal.
- A server with `MaxSessions 1` has no channel left for the panel. Without SFTP
  it needs `sh`; a server with neither SFTP nor a POSIX shell
  cannot be used. Windows servers and network equipment were not tested.
- Transfers stop beyond 200,000 files and folders; folders deeper than 64 levels
  are not copied, and over SFTP alone deleting stops beyond 100.
- A folder with more than 100,000 entries (or 16 MB of names) is not listed.
  Names longer than 255 bytes are not created on this computer, names longer
  than 1024 are left out, and the list shows 200 characters of a name.
- The editors take files up to 10 MB; the internal one also refuses more than
  500,000 lines or a line longer than 20000 characters.
- Changing permissions inside folders needs a shell, and was tested with GNU
  `chmod` and `find` only.

### Security

- Whatever comes from the server is treated as hostile. A name never makes a
  download leave the chosen folder, downloads never follow a link or add execute
  permission, and invisible or text-reversing characters are shown as codes.
- A file of the server is only read or handed to your editor, never run.
- The shared connection's socket is in a folder only you can use
  (`$XDG_RUNTIME_DIR/ssh-sidebar-UID`, else under `/tmp`). As with any
  `ControlMaster`, programs running as your user can use it while the connection
  lasts. Turn the panel off where that matters.
- Copies with the **contents** of files stay on this computer for a while: the
  external editor's under `/tmp` (see *External editor*) and unsaved text of the
  internal one under `~/.cache` (see *Internal editor*). Both are readable only
  by you.
- The desktop notification shows the server's address and the file's path, and
  your desktop may keep it in its history or show it on a locked screen.
- The debug log and the problem report have no names, hosts or paths.

### Following `cd`

The **Follow terminal** button pins the panel to the terminal that had the focus
when you pressed it, and a line says *Pinned to* the server. With **Follow cd**
on, the panel also shows the folder of that terminal's shell as you `cd`
(*following cd*); without it, only the pin is in effect. The pin is released when
that terminal's connection ends: the panel follows the focus again.

**Follow cd** is what lets the panel know that folder. It is **off by default**,
and is turned on the same three ways, or with `--follow on|off|inherit`; a
connection already open has to be made again.

Turning it on changes what is run on the server: `ssh` is given a small script
instead of the plain login shell. It adds a hook to **bash** and **zsh** that
reports the current folder (OSC 7) before each prompt (the panel starts to
follow at the next prompt); nothing is written to the
server's configuration. Because of that:

- the server does not print the "last login" line; `/etc/motd` is shown by the
  script;
- bash is not a login shell (`logout` still works and runs `~/.bash_logout`,
  which `exit` and `Ctrl+D` do not);
- other shells, `tmux` and sessions with a *Remote command* (also one set in the
  `ssh` configuration) do not report the folder;
- the server needs a POSIX `sh`, and `mktemp` and `cat` for the hook. Without
  them you get the usual shell, which does not report the folder (without `sh`,
  *Run on connect* does not run either). **Network equipment, Windows servers
  and restricted shells with no `sh` in their `PATH` may refuse the connection:
  leave it off, and *Run on connect* empty, for them.**

The hook marks its reports with a random token of the connection, so that the
local shell or another server cannot pose as this one. The token is not a
secret kept from other users: it is part of the command line of `ssh` (seen with
`ps` on this computer and on the server). Knowing it lets nobody in; it only
matters to someone who could already write to your terminal.

## Editing files

Double-clicking a file of the *Files* tab opens it in the **internal editor**.
To have your own editor instead, set *Edit files of the server with* in
*Preferences > Plugins*. *Edit* in the context menu follows that setting, and
the entry below it opens the other editor. Text files up to 10 MB are edited; others are refused. A file holding a null character, also in UTF-16, counts as binary, and one of
more than 500,000 lines is refused. Characters that hide text or change its
reading order (`U+202E`, `U+200B` and the like) are named in the status bar and
above differences. A link is followed when the file is opened, and its target is
shown; if it leads elsewhere at the time of a save, you are asked first. A
file is only read and shown, never run. Saving does not wait for the transfers.

**How a file is saved.** If the account can run commands, the new text is sent
beside the file and then written into it, so it stays the same file: owner,
permissions, ACLs, extended attributes, security context and hard links are
kept. A copy is held while it is written and put back if that fails (if even
that fails, the message names the copy). An account that only has SFTP replaces
the file by renaming, keeping its permissions and, where allowed, its owner; a
file with hard links is written into instead. SFTP shows no ACLs, extended
attributes or security context, so **renaming loses them** there. If a write in
place fails, the message says that the file may be incomplete and where the copy
of the old contents is; the tab keeps your text. A deleted file is created again
with the permissions it had.

A file is never written into without that copy unasked. If it cannot be made
(disk full, quota), nothing is changed. If the server does not permit it (a
writable file in a folder that takes no new file, for an account that only has
SFTP), you are asked whether to write without one.

A lost connection does not lose the tab: connect to the same session again and
save, and the tab uses the new connection (never one to another server). This
also holds when the old connection died and left its socket behind.

### Internal editor

One window per Terminator window, with a tab per file; the title names the
server and path, and tabs of files with the same name also show their folder or
server. Above the text are the color and name of the session. It offers find and replace (also by regular expression, which
is stopped if it takes more than a few seconds; *Replace all* also takes
expressions that match an empty place, such as `^`), go to line, undo and redo,
auto indent, line operations (comment, indent, duplicate, delete, move, upper
and lower case), wrapping, zoom and removing trailing spaces on save. Tabs or
spaces follow what the file already uses.

- An encoding that had to be guessed is marked in the status bar. Text
  recovered from before a change on the server shows the differences on save.
- **Save** sends the text to the server. If the file changed there meanwhile, you
  see the differences (*On the server* and *Your text*) and choose to replace
  it, which loses what was changed there, reload it or cancel; if the
  server already has exactly your text, nothing is asked. Saving again before a
  save ends saves once more right after. A text grown beyond 10 MB is not sent.
  A failed save keeps the text in the tab.
- **Show changes** compares the text with what the server had; **Reload from
  server** reads it again; **Save a copy** writes it to this computer (a file
  that exists keeps its permissions).
- A file keeps its encoding, byte order mark and line ending. What is not UTF-8
  is read as ISO 8859-1, which loses nothing; *Options* can reopen it with
  another encoding, or save it with another encoding or line ending.
- A file without write permission opens read-only: a bar says so, and *Replace*
  is disabled. A line longer than 20000
  characters is refused: use an external editor.
- Unsaved text is copied within two seconds to `~/.cache/ssh-sidebar-recovery/`,
  readable only by you, and offered back if Terminator died (*Cancel* at that
  question leaves the file closed and keeps the copy). The copy goes away
  when the text is saved or discarded, and in any case after 30 days. It holds
  the text as it is, secrets included. Each window keeps its own copy of a file.

Syntax highlighting, the current line, bracket matching and visible whitespace
need **GtkSourceView** 4 or 3 with its GObject introspection data (`gtksourceview4`
on Fedora, `gir1.2-gtksource-4` on Debian and Ubuntu). It is optional: without
it the editor works, without those. Files over 1 MiB are not highlighted.

| Keys | Action |
| --- | --- |
| `Ctrl+S` | Save |
| `Ctrl+F` / `Ctrl+H` | Find / find and replace; `Esc` or the bar's button closes it |
| `Enter` / `Shift+Enter` (in the search field) | Next / previous match |
| `F3` / `Shift+F3`, `Ctrl+G` / `Ctrl+Shift+G` | Next / previous match |
| `Ctrl+L` | Go to line |
| `Ctrl+Z` / `Ctrl+Shift+Z` | Undo / redo |
| `Ctrl+D` | Duplicate the line |
| `Ctrl+Shift+K` | Delete the line |
| `Alt+Up` / `Alt+Down` | Move the line |
| `Ctrl+/` | Comment or uncomment |
| `Tab` / `Shift+Tab` | Indent (with a selection) / unindent |
| `Ctrl+U` / `Ctrl+Shift+U` | Upper / lower case |
| `Ctrl+Shift+D` | Show changes |
| `F5` | Reload from server |
| `Ctrl++` / `Ctrl+-` / `Ctrl+0` | Zoom in / out / normal |
| `Ctrl+W` | Close the tab |

### External editor

The file is copied to a private folder under `/tmp`, in folders named after the
server and the folders it has there, so that an editor shows where it came from
and files of the same name never mix
(`…/ssh-sidebar-edit-XXXX/user@host/etc/nginx/nginx.conf`).

*External editor for the server files*, in the preferences, says what opens it:

- **System default**: the program your system uses for plain text.
- One of the installed programs that open plain text, listed by name.
- **Other program**: the path of an executable, typed or chosen with *Browse*, or
  a command (`%f` is the file; without it the file is added at the end). A path
  that does not exist or cannot be run is said so below the field. `%f` has to be
  an argument of its own or the value of an option (`--file=%f`): the file has
  its name from the server, which inside other text could be run as code. For a
  shell, give it as a parameter: `sh -c 'vim "$1"' _ %f`.

No shell is involved. Choose a program that opens its own window. This setting
is only changed there (or in `ssh_sidebar.json`): imports and servers never set
it.

**Each time you save, the file is sent back**, without asking, unless it changed
on the server meanwhile: then you see the differences and can replace it, fetch
the server's version beside your copy (`server-<name>`) or cancel. A file that
grew beyond 10 MB is not sent, and you are told. If the *Files* tab with that
server is not in front of you when a file arrives, a desktop notification says
so. Closing the
Terminator window removes the copies the server has. A copy with changes that
were not sent stays, and is removed after a week.

## Saving a terminal's session

Gear menu, *Save session from this terminal…*: the `ssh` running in the focused
terminal fills the form of a new session, and nothing is saved until you confirm
it. Passwords are never read. Key files named relatively are taken from the
folder where that `ssh` runs. Options that would run programs here or on the
server, or give the server access to this computer (`ProxyCommand`,
`LocalCommand`, agent forwarding, a remote command and the like), are listed
first, grouped by what they do (run a program on this computer, reach into this
computer, run on the server), to **Save with it** or **Save without it**.

## Keyboard

| Keys | Action |
| --- | --- |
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

*Preferences > Plugins > SSHSidebar*, in the sections *Appearance*, *Sessions*,
*Files and editor* and *Advanced* (the page scrolls on a small screen):

| Setting | Key in `ssh_sidebar.json` | Default | Meaning |
| --- | --- | --- | --- |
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
| Show the server's files (SFTP) for connections from the sidebar | `sftp` | `true` | The *Files* tab; a session or folder can say otherwise |
| Follow `cd`: the server's shell reports its folder to the Files tab | `follow` | `false` | Changes what is run on the server; a session or folder can say otherwise |
| Edit files of the server with | `edit_with` | `"internal"` | `"internal"` or `"external"` |
| External editor for the server files | `editor` | `""` | `""` is the system's, `"desktop:<entry>"` an installed program, else a path or command |
| Check for new versions when Terminator starts | `check_updates` | `true` | *Check for updates…* of the gear menu works either way |
| Debug mode (to report problems) | `debug` | `false` | See *Reporting a problem* |

The internal editor keeps its own choices, made in its *Options* menu:
`edit_wrap` (`false`), `edit_tab` (`4`), `edit_spaces` (`true`),
`edit_whitespace` (`false`) and `edit_trim` (`false`).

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
| --- | --- | --- | --- |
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
| `sftp` | string | `-o ControlMaster=yes` | Files tab: `"on"`, `"off"` or `""` (folder, then preferences) |
| `follow` | string | | Follow `cd`: the same values |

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

When a command has `'`, `\` or `!`, which shells quote differently, or when the
files panel is on, the line typed in the terminal is `askpass.py --run ID`
instead of the `ssh` command.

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
host, profile, color, the files panel, follow `cd`** and **`-o` options** for the sessions in
it and in its subfolders.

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

```text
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

```bash
ln -s ~/.config/terminator/plugins/ssh_sidebar_lib/ssh-sidebar-cli.py ~/.local/bin/
```

| Command | What it does |
| --- | --- |
| `list [WORD…] [--folder F] [--json]` | list or search the sessions |
| `show NAME [--json]` | every field and the `ssh` command |
| `connect NAME` | connect in this terminal |
| `add NAME [user@]HOST [options]` | create a session |
| `edit NAME [options]` | change only what is given (`--name`, `-H HOST`, `--no-compress`, `--forget-password`, …) |
| `duplicate NAME [NEW]` | copy a session, without its passwords |
| `remove NAME [--yes] [--permanent]` | move a session to the trash (or not) and delete its secrets |
| `trash list\|restore NAME\|delete NAME\|empty` | see, bring back or delete for good removed sessions |
| `folder list\|show\|add\|rename\|remove` | manage folders; `show NAME` lists its sessions, subfolders included; `remove` asks before losing settings (`--yes`) |
| `folder defaults NAME [-u -p -i -J -o --sftp --follow …] [--clear]` | show or set what its sessions get |
| `export [FILE] [--with-passwords]` | JSON to a file or standard output |
| `import FILE [--replace] [--folder-defaults] [--dry-run]` | import; same names are kept unless `--replace` |
| `import --ssh-config [FILE]` | import the hosts of `~/.ssh/config` |
| `completion SHELL` | completion script |

```bash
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
| --- | --- |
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

Versions up to 0.6.0 do not know the Files tab: going back to one of them, the
`sftp` and `follow` settings of folders are lost the first time it writes the
folders file.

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
files are deleted and the plugin is disabled, without closing terminals; the
question says if a transfer is running or an edited file was not sent. Disabling
the plugin in the preferences does not stop them either, and says so. Your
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
