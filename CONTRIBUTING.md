# Developing the SSH sidebar

Everything needed to change the plugin. How to use it is in the
[plugin documentation](docs/USAGE.md).

## Getting started

The plugin is Python with Gtk 3, loaded by Terminator 2.x. There is nothing to
build. It needs what Terminator already needs, plus OpenSSH and libsecret.
GtkSourceView is optional: the internal editor uses it if installed, and its
tests also run without it.

```bash
git clone https://github.com/andrewlinuxadmin/terminator-plugin-ssh-sidebar.git
cd terminator-plugin-ssh-sidebar
./test.sh
```

To try your changes, copy them over the installed plugin and use **Reload SSH
sidebar** in the gear menu (or restart Terminator):

```bash
cp -r plugin/. ~/.config/terminator/plugins/
```

`cp` does not delete: after renaming or removing a file, remove the old one from
the installed copy.

## Layout of the repository

| Path | Contents |
| --- | --- |
| `plugin/` | The plugin: all that is installed and updated |
| `plugin/ssh_sidebar.py` | What Terminator loads; only imports the plugin. Keep it tiny |
| `plugin/ssh_sidebar_lib/` | Its code, translations and icons |
| `tests/` | Tests |
| `tools/` | Release and sample data scripts |
| `docs/` | [Usage](docs/USAGE.md) and screenshots |
| `test.sh`, `install.sh` | Run the tests; install the plugin |

Nothing used only for development goes inside `plugin/`: a test checks it. The
installer and the updater take only `plugin/ssh_sidebar.py` and
`plugin/ssh_sidebar_lib/`.

In the library, `ui/` holds the interface and is the only place that may load
Gtk or Terminator, which another test checks. What the command line and
`askpass.py` use stays outside it.

### Modules of `ssh_sidebar_lib/`

| File | Contents |
| --- | --- |
| `ui/sidebar.py` | The plugin: attaches the sidebar to the window, menus, reload |
| `ui/panel.py` | Session list and context menu |
| `ui/connect.py` | Opens sessions in terminals |
| `destination.py` | Where a saved password would be sent |
| `files.py` | Safe writing of the configuration files |
| `ui/background.py` | Slow work without freezing windows |
| `ui/tree.py`, `folders.py` | Folders, search and drag and drop |
| `ui/dialog.py`, `ui/folder_dialog.py`, `ui/appearance.py` | Session and folder forms |
| `recent.py`, `trash.py`, `ui/trash_ui.py` | Recent sessions and removed ones |
| `locking.py` | One writer at a time (sidebar and command line) |
| `link.py` | The terminal's connection (`ControlMaster`) that the files panel shares |
| `sftp.py`, `shellfs.py`, `remote.py` | Files of the server: SFTP client, the same with commands, and the one interface over both |
| `pipes.py` | Talking to `ssh` without blocking, with cancel and timeout |
| `fileops.py`, `names.py` | Transfers and changes; checking names that come from the server |
| `private.py` | Folders only this user can use, for sockets and temporary files |
| `ui/files_panel.py`, `ui/files_jobs.py`, `ui/files_edit.py`, `ui/files_dialogs.py` | The *Files* tab, its transfer queue, remote editing and windows |
| `ui/notify.py` | Desktop notification of what ended out of sight |
| `ui/editor.py`, `ui/editor_view.py` | The internal editor, and its text widget (GtkSourceView if installed) |
| `textfile.py`, `search.py`, `recovery.py` | Encodings, line endings and line operations; find and replace; unsaved text |
| `risk.py` | What in an imported file would run programs here |
| `capture.py` | A session from the `ssh` running in a terminal |
| `progress.py` | Speed and time left of a transfer |
| `busy.py` | Whether a terminal is running a program |
| `ui/shortcuts.py` | Keyboard shortcuts |
| `store.py` | `ssh_servers.json` and validation |
| `settings.py`, `ui/prefs_page.py` | Preferences and their page |
| `log.py`, `report.sh` | Debug log and the problem report users attach to issues. Reports are public: never log a name, host, user, path, ssh question, secret or exception message |
| `migrate.py` | Versions of the configuration files |
| `command.py` | Builds the `ssh` command and checks `-o` options |
| `vault.py`, `askpass.py` | Keyring, and giving the password to `ssh` |
| `transfer.py`, `ui/transfer_ui.py` | Import, export and the gear menu |
| `sshconfig.py`, `ui/sshconfig_ui.py` | Import from `~/.ssh/config` |
| `ssh-sidebar-cli.py`, `completion.py` | Command line and shell completion |
| `update.py`, `install.py`, `ui/update_ui.py`, `version.py` | Updates |
| `uninstall.py` | Removes the plugin's files |
| `ui/watcher.py` | Notices changes to the sessions file |
| `i18n.py`, `translations/` | One JSON file per language; English is the base |
| `ui/icons.py`, `ui/icons/`, `ui/menus.py`, `ui/fonts.py`, `ui/about.py` | Interface pieces |

## How it fits into Terminator

**The sidebar.** Terminator's window takes a single child (a terminal, a split
or the tabs). The plugin puts a `Gtk.Paned` between them, with the sidebar on
one side. So that Terminator does not notice, `Window.add`, `remove` and
`get_child` are redirected (see the top of `ui/sidebar.py`). Splitting, tabs and
zoom all go through these, so test them after touching that code.

**Plugin instances.** Terminator reloads plugins for every new terminal: keep
state in the module or in the windows, never in the plugin instance.

**Files panel.** Whatever comes from the server is hostile until checked: names
(`names.py`), packet sizes (`sftp.py`), and text shown (`names.shown`, never
markup). Downloads are written through folder descriptors and never follow a
link. Remote commands are sent on the input, never on the command line
(`shellfs.py`). The shell of a connection reports its folder as
`file://<token>.ssh_sidebar/…`: the `_` makes GLib refuse it, so that
Terminator does not use a server folder for a local split.

**Security rules of the file code.** Review changes against these:

- Names, paths, sizes and answers of the server are untrusted. Check with
  `names.safe`/`names.listable` before using a name, and show it with
  `names.shown`, never as markup (escape it for a notification or a label with
  markup).
- Write downloads through folder descriptors, never follow a link, never add
  execute permission.
- No `shell=True` and no server text in a command line: remote commands go on
  the input, quoted.
- A destructive command (`rm -rf`, `chown -R`, `chmod -R`, writing with
  commands) only where `Remote._trusted` says the shell sees the folder SFTP
  shows.
- Never write into a file without a copy of it unless the user said so.
- Bound everything the server can make grow (packets, listings, depth, sizes).
- Temporary files and sockets are private (0700/0600); a server file is never
  run, and `%f` of an editor command is only a whole argument.

**Reload.** *Reload SSH sidebar* drops the `ssh_sidebar_lib` modules, imports
them again and rebuilds the sidebars. A new module must not leave timers,
signal handlers or patches behind when it is replaced.

**Preferences.** Terminator has no settings for plugins; `ui/prefs_page.py`
replaces `PrefsEditor.set_plugin` to draw ours.

**Passwords.** They are only in the keyring. `ssh` asks `askpass.py`, which
answers only the prompt of the destination of the session. Never write a secret
to a file, a command line, an environment variable or a log.

## Rules

- Documentation, comments and commit messages are in English.
- `ssh-sidebar-cli.py`, `askpass.py` and what they import must not load Gtk.
- Every text of the interface goes through `tr()`, in every language file.
- Icons are the plugin's own (`ui/icons/`), so they look the same on every system.
  Symbolic ones use only fills, to take the color of the theme.
- No fixed colors: follow the system theme.
- *About* stays the last entry of the gear menu.
- A script meant to be run must be listed in `EXECUTABLE` of `install.py`.
- The repository is public: no real server, user or host name in tests,
  examples or screenshots.

## Translations

`translations/en.json` is the base; a missing key falls back to it. To add a
language, copy it to `<code>.json` (for example `nl.json`) and translate the
values, keeping the `{placeholders}`. A new text needs its key in every file:
the tests compare the keys and placeholders with English, and check that every
key used in the code exists.

## Configuration files and their versions

In `~/.config/terminator/`:

| File | Contents |
| --- | --- |
| `ssh_servers.json` | Sessions |
| `ssh_folders.json` | Folders |
| `ssh_sidebar.json` | Preferences |
| `ssh_recent.json` | Ids of the last used sessions |
| `ssh_trash.json` | Removed sessions |
| `.ssh_sidebar.lock` | Empty; locked while writing |
| `ssh_sidebar_format.json` | `{"format": 2, "version": "0.4.0"}`, written by `migrate.py` |

`format` numbers the shape of the other three files. It is independent of the
plugin version and changes only when their contents do. `version` is the newest
plugin that used that format.

The sidebar (on start and on reload) and the command line (on the default
sessions file) call `migrate.upgrade()` before reading anything:

| Recorded format | What happens |
| --- | --- |
| none, no files | first install: the current format is recorded |
| none, with files | format 1, used until 0.3.0 |
| the current one | only the version is brought up to date |
| older | copies `<name>.until-<version>.json`, then the steps run in order |
| newer (a downgrade) | copies are made, nothing is converted, the user is told |

A conversion changes nothing if a file cannot be parsed or a step fails, and
puts the files back if writing fails. Existing copies are never overwritten.

### Do you need a new format?

Not for a new field with a default: add it to `DEFAULTS` of `store.py` (older
files get the default) or of `settings.py`. You need one when an existing field
is renamed, changes type or meaning, or a file is renamed or restructured.

### Adding a format

1. Add 1 to `FORMAT` in `migrate.py`.
2. Write the step and register it in `STEPS` under the new number. It receives
   `{file name: parsed JSON}` of the files that exist and changes it in place:

   ```python
   def to_2(documents):
       for session in documents.get('ssh_servers.json', []):
           if isinstance(session, dict) and 'keepalive' in session:
               session['alive_interval'] = session.pop('keepalive')

   STEPS = {2: to_2}
   ```

3. Accept data that is already in the new form, and entries that are wrong:
   the files can be edited by hand.
4. Add a test with files as the previous release wrote them.
5. Update the import format in the plugin documentation. Exports carry
   `config_format`, and old ones go through the same steps when imported, as a
   `documents` holding only `ssh_servers.json`.

A step must never be changed or removed once released: users jump versions.

Without `ssh_sidebar_format.json`, files that already have what format 2 writes
(or an unreadable record) are not converted. A file written by hand with `/` in
a folder name and none of those fields is converted once, keeping a copy.

## Tests

```bash
./test.sh                   # latest Terminator release, downloaded apart
./test.sh 2.1.4             # that release
./test.sh --unit-only       # skip the tests that start Terminator
./test.sh --visible         # windows on your screen
./test.sh --x11             # force X11 in a Wayland session
./test.sh --list            # number the tests
./test.sh --test 41         # only that test
./test.sh -j 4              # processes at a time (default: one per core)
./test.sh --terminator-latest   # print the newest Terminator release
```

As many processes run at once as there are processor cores. A module with more than 12
tests is cut into several processes (`CHUNK` in `tests/run.py`), so a test must
not depend on another having run before it. Each integration scenario has a
process of its own. In `tests/integration_driver.py`, wait for a condition with
`until()` rather than adding empty steps.

GitHub is asked for the newest release at most once a day: the answer is kept in
`latest.json`, beside the downloads. `--terminator-latest` always asks. If GitHub
refuses or there is no network, the last answer is used, or else the newest
release downloaded.

Python and Markdown files pass their linters, at any line length (settings in
`.flake8` and `.markdownlint-cli2.jsonc`):

```bash
flake8
git ls-files '*.md' | xargs npx markdownlint-cli2
```

`test.sh` calls `tests/with_terminator.py`. Downloads are kept in
`~/.cache/terminator-ssh-sidebar/versions` (`--cache` changes it). The tests get
a temporary `HOME`, temporary configuration, data and runtime folders and their
own D-Bus session, and the script checks afterwards that no file of your
Terminator configuration changed.

To use the installed Terminator instead:

```bash
tests/run.py                              # unit tests
tests/run.py --integration --headless     # plus real Terminators
```

`run.py` runs each module, and each integration scenario, in its own process
(`-j` sets how many at once). Each test is printed as it finishes, with its
number (`#41`), which changes only when tests are added or removed.

`--headless` needs `dbus-run-session` and either `mutter` or `xvfb-run`. The
session is detected: under X.org the tests run on X11, under Wayland on
Wayland. Headless X11 uses Xvfb, or else the Xwayland of mutter.

### Writing tests

- Derive from `helpers.TestCase` (temporary folder, English) or
  `helpers.GtkTestCase` (also windows and patches).
- Gtk only prints an error raised in a click or timer. `helpers` collects them
  and fails the test; do not replace `sys.excepthook`.
- Do not use attribute names of `unittest.TestCase`, such as `self.id`.
- Do not replace the window you are testing with a canned answer: patch only
  `run()` of the dialog, so that its code runs.
- Never use the real keyring or configuration: mock `vault` and the folder.
- The files of the server are tested against an unprivileged `sshd` on
  `127.0.0.1` with throwaway keys (`tests/sshd.py`), skipped without `sshd` and
  `sftp-server`. Its account is yours: tests use only folders they make.
- `tests/hostile_sftp.py` is a server that lies, for the SFTP client.
- Before a change is done, run `./test.sh` and `./test.sh --x11`.
- Integration scenarios are steps in `integration_driver.py`, a plugin loaded
  by a real Terminator, checked in `test_integration.py`.

### Sample data

To try the sidebar with many entries:

```bash
tools/sample-sessions.py 10 200
```

It creates 10 folders and 200 sessions with random `test-*` names through the
command line, waits, and removes what it created when you answer `y`, without
going through the trash. Some folders go inside others (`--depth`, 3 by default;
1 keeps them all at the top). It writes to your own sessions unless `--file` is
given.

A test that waits more than 60 seconds (a window nobody answers) stops and
prints where it is. When an English text changes, update every translation and
then its hash in `tests/translated_from.json`.

## Releases

1. Change `VERSION` in `plugin/ssh_sidebar_lib/version.py`. If the configuration format changed, check
   step 4 above.
2. Run `./test.sh` (and with the oldest Terminator you care about).
3. Commit, push and publish a GitHub release tagged `v<VERSION>`.
4. If releases are signed, run `tools/release.sh v<VERSION>` and upload the two
   files it makes with the command it prints.

Installed plugins look at the latest release, download the archive of its tag
and replace `ssh_sidebar.py` and `ssh_sidebar_lib/` with those of `plugin/`, keeping the previous
version in `~/.config/terminator/ssh_sidebar_backup`. The updater that runs is
the **old** one: keep the files listed in its `REQUIRED` (`install.py`) and do
not count on it for new steps (do them when the new version starts, as
`make_executable` and `migrate` do). `install.sh` also installs the latest
release; only the script itself is read from `main`.

### Signed releases

Signing is off until `plugin/ssh_sidebar_lib/release_signers` exists. From the version
that ships it on, the *Update* button only accepts an archive signed by one of
its keys, so **losing the key means users have to reinstall by hand**. To turn
it on, make a key used for nothing else (keep it out of the repository, with a
passphrase) and commit only its public half:

```bash
ssh-keygen -t ed25519 -f ~/.ssh/ssh-sidebar-release -C release
echo "release $(cat ~/.ssh/ssh-sidebar-release.pub)" \
    > plugin/ssh_sidebar_lib/release_signers
```

Every release after that needs step 4. `install.sh` does not check signatures.

## License

GPL-3.0-or-later. Contributions are accepted under the same license.

## Importing from others

`risk.py` lists what is known to be harmless; everything else is shown to the
user. Add an `-o` option to `SAFE` only if it cannot run a program, write a
file, change the destination unseen or weaken the host key check. All reading of
ssh flags goes through `risk.parse`.
