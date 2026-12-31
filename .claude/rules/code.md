# Conventions of the plugin

Details are in `CONTRIBUTING.md`.

- Code, comments, documentation and commit messages in English. Answer the
  maintainer in Brazilian Portuguese.
- Keep `ssh_sidebar.py` tiny: code goes in `ssh_sidebar_lib/`.
- Every interface text goes through `tr()` and into all the translation files.
- Own icons and the system theme: no system icon names, no fixed colors.
- *About* is always the last entry of the gear menu.
- The command line and `askpass.py` must not load Gtk. A new command or option
  also needs shell completion.
- Passwords only in the keyring.
- A change to what a configuration field means or is called needs a new format
  in `migrate.py`, with its step and test.
- A new feature or change of behavior updates
  `ssh_sidebar_lib/README.md` in the same task.
