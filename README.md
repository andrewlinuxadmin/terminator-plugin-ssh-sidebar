# Terminator SSH sidebar

A [Terminator](https://github.com/gnome-terminator/terminator) plugin that adds a
sidebar to the main window to register and open SSH sessions. Passwords are kept
in the system keyring through libsecret.

## Screenshots

Open the sidebar from the terminal's context menu (right click), with
**SSH sessions sidebar**:

![Terminator's context menu with the SSH sessions sidebar entry](docs/screenshots/open-sidebar.png)

The sidebar, with favorites, recent sessions, folders inside folders and color
marks:

![The sidebar beside a terminal](docs/screenshots/sidebar.png)

The menu of a session:

![Ways to connect in the context menu](docs/screenshots/context-menu.png)

| Session form | Plugin preferences |
|---|---|
| ![Editing a session, with what it takes from its folders](docs/screenshots/session-form.png) | ![Settings in Terminator's preferences](docs/screenshots/preferences.png) |

The sessions and servers shown are examples.

## Install

```
curl -fsSL https://raw.githubusercontent.com/andrewlinuxadmin/terminator-plugin-ssh-sidebar/refs/heads/main/install.sh | bash
```

It installs the latest release.

The [script](install.sh) needs `curl`, `tar` and `python3`. It copies the plugin
to `~/.config/terminator/plugins/` (no root needed). Then restart Terminator and,
on a first install, enable **SSHSidebar** in *Preferences > Plugins*. Running it
again updates the plugin and keeps the previous version in
`~/.config/terminator/ssh_sidebar_backup/`.

To install by hand, copy what is in the `plugin` folder into the plugins folder.

Usage, settings, the import file format and the code layout are described in the
[plugin documentation](docs/USAGE.md).

## Reporting a problem

Turn on **Debug mode** in the plugin's preferences, repeat the problem and run:

```bash
bash ~/.config/terminator/plugins/ssh_sidebar_lib/report.sh
```

**Whenever you open an
[issue](https://github.com/andrewlinuxadmin/terminator-plugin-ssh-sidebar/issues),
generate this report and attach it.** It has no names, hosts or passwords. See
[Reporting a problem](docs/USAGE.md#reporting-a-problem).

## Development

To change the plugin or contribute, read [CONTRIBUTING.md](CONTRIBUTING.md).

## License

Copyright 2026 Andrew Carlos.

This program is free software: you can redistribute it and/or modify it under
the terms of the GNU General Public License as published by the Free Software
Foundation, either version 3 of the License, or (at your option) any later
version. It is distributed WITHOUT ANY WARRANTY. See [LICENSE](LICENSE).
