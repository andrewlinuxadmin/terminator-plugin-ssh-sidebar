# Terminator SSH sidebar

**Your servers are one double click away. Their files open beside your terminal,
without asking for the password again.**

This plugin adds a server list and a file browser to
[Terminator](https://github.com/gnome-terminator/terminator). It uses your own
`ssh`. Your passwords stay in the system keyring. One command installs it, with
no root.

![The sidebar beside a terminal, with folders, favorites and recent sessions](docs/screenshots/sidebar.png)

```bash
curl -fsSL https://raw.githubusercontent.com/andrewlinuxadmin/terminator-plugin-ssh-sidebar/refs/heads/main/install.sh | bash
```

Restart Terminator. Then tick **SSHSidebar** in *Preferences > Plugins*. Done.
Next stop: the **[quick start](docs/QUICKSTART.md)**.

---

## Why you will want it

| Today | With the sidebar |
| --- | --- |
| You search your shell history for that `ssh` command | Type part of the name and press `Enter` |
| You open another program to copy one file | Open the **Files** tab. Same connection |
| You keep passwords in a text file | They go to the system keyring |
| You would have to register every server again | Import your `~/.ssh/config`. It still applies |

---

## Features

### 🔌 Connect

- Double click for a new tab. Or split right, split below, or use this terminal.
- Connect to many servers at once.
- Send a connection to every terminal of a Terminator group.
- Jump hosts, tunnels, private keys and any `ssh -o` option.
- Run a command on connect and stay in the shell.
- Give production its own Terminator profile and color.

### 🗂️ Organize

- Folders inside folders, with drag and drop.
- Set the user, key or jump host once, for a whole folder.
- Favorites, recent sessions, search and keyboard shortcuts.
- Import from `~/.ssh/config`, from a running terminal or from a file.
- Removed something by mistake? Bring it back from the trash.

> **For example:** put 20 servers in a folder named `Production`. Set the user
> `deploy` on the folder. Each server now needs only a name and a host.

### 📁 Work with files

- Browse, upload, download, move, rename and delete.
- Drag files from your file manager to the server.
- Download a whole folder as `tar.gz`.
- Change permissions and owner.
- See the progress and the time left. Resume a broken upload.
- Let the file list follow your `cd`, if you turn it on.
- SFTP turned off on the server? Files still work.

### ✏️ Edit on the server

- Double click a file, change it, press `Ctrl+S`.
- Syntax colors, find and replace with regex, go to line and tabs.
- Prefer your own editor? Each save goes back to the server.
- Someone else changed the file? You see the differences before replacing it.

### ⚙️ And also

- A command line with shell completion, for your scripts.
- 13 languages.
- Settings inside Terminator's preferences.
- Updates from the sidebar. The previous version is kept.

---

## See it

### Browse the files of the server

![The files of the server, with the menu of a file](docs/screenshots/files-panel.png)

### Edit them without leaving the terminal

![The internal editor with find and replace](docs/screenshots/editor.png)

| Open it from the terminal's menu | Connect the way you want |
| --- | --- |
| ![Terminator's context menu with the SSH sessions sidebar entry](docs/screenshots/open-sidebar.png) | ![Ways to connect in the menu of a server](docs/screenshots/context-menu.png) |
| **A form for each server** | **Make it yours** |
| ![Editing a session, with what it takes from its folders](docs/screenshots/session-form.png) | ![Settings in Terminator's preferences](docs/screenshots/preferences.png) |

The servers shown are examples.

---

## What you need

Terminator 2.x, Python 3 and the OpenSSH client. **You install nothing on your
servers.** There is a ready command for
[your distribution](docs/QUICKSTART.md#install-the-packages).

Two things to know first:

- The **Files** tab works with connections opened from the sidebar. It does not
  see an `ssh` you typed yourself.
- Following `cd` needs bash or zsh on the server. It is off until you turn it on.

## Install, update and remove

The command at the top installs the latest release in
`~/.config/terminator/plugins/`. The [script](install.sh) needs `curl`, `tar`
and `python3`.

Run it again to update. The previous version goes to
`~/.config/terminator/ssh_sidebar_backup/`.

To install by hand, copy the contents of the `plugin` folder into your plugins
folder. To remove it, see [Uninstall](docs/USAGE.md#uninstall).

## Documentation

| Read | When you want to |
| --- | --- |
| [Quick start](docs/QUICKSTART.md) | Install and connect in a few minutes |
| [Manual](docs/USAGE.md) | Look up an option, a limit or a command |
| [Contributing](CONTRIBUTING.md) | Change the plugin |

## Reporting a problem

Turn on **Debug mode** in the plugin's preferences. Repeat the problem. Then run:

```bash
bash ~/.config/terminator/plugins/ssh_sidebar_lib/report.sh
```

**Whenever you open an
[issue](https://github.com/andrewlinuxadmin/terminator-plugin-ssh-sidebar/issues),
generate this report and attach it.** It has no names, hosts or passwords. See
[Reporting a problem](docs/USAGE.md#reporting-a-problem).

## License

Copyright 2026 Andrew Carlos.

This program is free software: you can redistribute it and/or modify it under
the terms of the GNU General Public License as published by the Free Software
Foundation, either version 3 of the License, or (at your option) any later
version. It is distributed WITHOUT ANY WARRANTY. See [LICENSE](LICENSE).
