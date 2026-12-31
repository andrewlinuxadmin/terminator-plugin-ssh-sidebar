# Terminator SSH sidebar

A [Terminator](https://github.com/gnome-terminator/terminator) plugin that adds a
sidebar to the main window to register and open SSH sessions. Passwords are kept
in the system keyring through libsecret.

## Install

Copy `ssh_sidebar.py` and the `ssh_sidebar_lib` folder into
`~/.config/terminator/plugins/`, then enable **SSHSidebar** in
Preferences > Plugins.

Usage, settings, the import file format and the code layout are described in the
[plugin documentation](ssh_sidebar_lib/README.md).

## Development

Run the tests from the repository root:

```
python3 -m unittest discover -s ssh_sidebar_lib/tests
```

See [Tests](ssh_sidebar_lib/README.md#tests) for the integration tests.
