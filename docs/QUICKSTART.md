# Quick start

Save your SSH servers in a sidebar, connect with a double click, and work with
their files without typing the password again.

<img src="screenshots/sidebar.png" alt="The sidebar beside a terminal" width="700">

The names and addresses in this guide are examples.

- [Requirements](#requirements)

1. [Install](#1-install-one-time)
2. [Add your first server](#2-add-your-first-server)
3. [Everyday tasks](#3-everyday-tasks)
4. [Work with files](#4-work-with-files)
5. [Edit a file on the server](#5-edit-a-file-on-the-server)
6. [Examples](#6-examples)
7. [Something failed?](#7-something-failed)

---

## Requirements

The plugin uses only the Python standard library and the bindings that
Terminator already uses. There is nothing to install with `pip`.

| Dependency | Used for | Needed? | Fedora, RHEL | Debian, Ubuntu |
| --- | --- | --- | --- | --- |
| Terminator 2.x | Runs the plugin | Yes | `terminator` | `terminator` |
| Python 3 | Runs the plugin | Yes | `python3` | `python3` |
| PyGObject | Python access to GTK | Yes | `python3-gobject` | `python3-gi` |
| GTK 3 | The interface | Yes | `gtk3` | `gir1.2-gtk-3.0` |
| VTE | The terminal | Yes | `vte291` | `gir1.2-vte-2.91` |
| libsecret | Passwords | Yes | `libsecret` | `gir1.2-secret-1` |
| OpenSSH client 8.5 or newer | Connections and files | Yes | `openssh-clients` | `openssh-client` |
| A keyring service | Keeping saved passwords | To save passwords | KeePassXC, GNOME Keyring or KWallet | the same |
| GtkSourceView 4 or 3 | Syntax colors in the editor | Optional | `gtksourceview4` | `gir1.2-gtksource-4` |
| A notification service | Notice of an external editor's upload | Optional | your desktop's | your desktop's |
| `curl` and `tar` | The one-line installer | To install | `curl`, `tar` | `curl`, `tar` |

Installing Terminator usually brings Python, PyGObject, GTK and VTE with it.

### Install the packages

Run the command of your distribution. It installs only what your computer
needs. Nothing has to be installed on the servers.

#### Fedora

```bash
sudo dnf install terminator python3 python3-gobject gtk3 vte291 libsecret gtksourceview4 openssh-clients curl tar
```

**RHEL, AlmaLinux, Rocky Linux.** Terminator comes from
[EPEL](https://docs.fedoraproject.org/en-US/epel/). On AlmaLinux and Rocky:

```bash
sudo dnf install epel-release
```

On RHEL:

```bash
sudo dnf install "https://dl.fedoraproject.org/pub/epel/epel-release-latest-$(rpm -E %rhel).noarch.rpm"
```

Then, on all three:

```bash
sudo dnf install terminator python3 python3-gobject gtk3 vte291 libsecret gtksourceview4 openssh-clients curl tar
```

**Debian, Ubuntu, Linux Mint** (on Ubuntu, Terminator is in `universe`)

```bash
sudo apt install terminator python3 python3-gi gir1.2-gtk-3.0 gir1.2-vte-2.91 gir1.2-secret-1 gir1.2-gtksource-4 openssh-client curl tar
```

#### Arch Linux, Manjaro

```bash
sudo pacman -S terminator python python-gobject gtk3 vte3 libsecret gtksourceview4 openssh curl tar
```

**openSUSE** (package names not verified)

```bash
sudo zypper install terminator python3 python3-gobject typelib-1_0-Gtk-3_0 typelib-1_0-Vte-2_91 typelib-1_0-Secret-1 typelib-1_0-GtkSource-4 openssh-clients curl tar
```

**Alpine Linux** (`terminator` is in the `community` repository)

```bash
doas apk add terminator python3 py3-gobject3 gtk+3.0 vte3 libsecret gtksourceview4 openssh-client-default curl tar bash
```

#### Void Linux

```bash
sudo xbps-install -S terminator python3 python3-gobject gtk+3 vte3 libsecret gtksourceview4 openssh curl tar bash
```

#### Gentoo

```bash
sudo emerge -av x11-terms/terminator dev-python/pygobject x11-libs/gtk+:3 x11-libs/vte:2.91 app-crypt/libsecret x11-libs/gtksourceview:4 net-misc/openssh net-misc/curl
```

To save passwords you also need a keyring running, such as KeePassXC, GNOME
Keyring or KWallet. Most desktops already have one.

---

## 1. Install (one time)

```bash
curl -fsSL https://raw.githubusercontent.com/andrewlinuxadmin/terminator-plugin-ssh-sidebar/refs/heads/main/install.sh | bash
```

Then:

1. Restart Terminator.
2. Right-click the terminal, open **Preferences > Plugins** and tick **SSHSidebar**.
3. Restart Terminator again if the sidebar does not show.

To show and hide the sidebar, press `Ctrl+Shift+B` or use the terminal menu:

<img src="screenshots/open-sidebar.png" alt="The terminal menu with the SSH sessions sidebar entry" width="600">

---

## 2. Add your first server

1. Press **+** at the bottom of the sidebar.
2. Fill in the form.
3. Press **Save**.
4. Double-click the server. It opens in a new tab.

> **For example:**
>
> | Field | Value |
> | --- | --- |
> | Name | `web1` |
> | Host | `web1.example.com` |
> | User | `deploy` |
> | Port | `2222` |
> | Private key | `~/.ssh/id_ed25519` |

<img src="screenshots/session-form.png" alt="The session form" width="420">

Only **Name** and **Host** are required. The bottom of the form shows the `ssh`
command that will run. Grey values come from the folder of the server.

### Or bring the servers you already have

Open the gear menu:

<img src="screenshots/gear-menu.png" alt="The gear menu of the sidebar" width="600">

| You have | Choose |
| --- | --- |
| Hosts in `~/.ssh/config` | **Import from ~/.ssh/config…** |
| A terminal already connected | Click it, then **Save session from this terminal…** |
| A file exported on another computer | **Import sessions…** |

---

## 3. Everyday tasks

| I want to | Do this |
| --- | --- |
| Find a server | `Ctrl+Shift+H`, type, press `Enter` |
| Connect in a split or in this terminal | Right-click the server |
| Connect to several at once | Select with `Ctrl` or `Shift`, then right-click |
| Keep a server on top | Right-click, **Add to favorites** |
| Organize in folders | Folder button at the bottom, then drag servers into it |
| Change or delete a server | Pencil or trash button |
| Undo a delete | Gear menu, **Restore removed sessions…** |

The menu of a server:

<img src="screenshots/context-menu.png" alt="The context menu of a server" width="600">

A restored server comes back without its password.

---

## 4. Work with files

Connect **from the sidebar**, then open the **Files** tab.

<img src="screenshots/files-panel.png" alt="The Files tab with the menu of a file" width="700">

| I want to | Do this |
| --- | --- |
| Open a folder | Double-click it, or type the path |
| Upload | Drag files from your file manager, or press the upload button |
| Download | Select, then press the download button |
| Download a folder compressed | Right-click, **Download as tar.gz…** |
| Rename or delete | `F2` or `Delete` |
| Move | Drag onto a folder |
| Change permissions or owner | Right-click, **Permissions…** or **Owner and group…** |
| Continue a broken upload | Upload again and choose **Resume** |

> ✅ Connect from the sidebar: the files show up.
> ❌ Type `ssh` yourself: no files. Save that terminal as a session first.

### Make the file list follow your `cd`

1. Edit the server, open the **Options** tab and set **Follow cd** to **On**.
2. Connect again.
3. In the **Files** tab, press the pin button (**Pin this terminal**).

<img src="screenshots/follow-cd.png" alt="The Options tab with Follow cd on" width="420">

> **For example:** type `cd /var/log` in the terminal. The **Files** tab shows
> `/var/log`.

It works with bash and zsh, without `tmux`. Leave it off for network equipment
and Windows servers.

---

## 5. Edit a file on the server

Double-click the file. Change it. Press `Ctrl+S`. It is saved on the server.

<img src="screenshots/editor.png" alt="The internal editor with find and replace" width="650">

> **For example, change a port:** double-click `config.yml`, press `Ctrl+H`,
> find `8080`, replace it with `9090`, press `Ctrl+S`.

| Keys | Action |
| --- | --- |
| `Ctrl+F` | Find |
| `Ctrl+H` | Find and replace |
| `Ctrl+L` | Go to a line |
| `Ctrl+Z` | Undo |

If someone else changed the file meanwhile, you see the differences before
anything is replaced.

Prefer your own editor? Choose it in **Preferences > Plugins**. Each time you
save there, the file is sent back.

---

## 6. Examples

### The same user and key for many servers

1. Create a folder named `Production`.
2. Right-click it and choose **Folder defaults…**.
3. Set **User** to `deploy` and fill in the key file.
4. Drag your servers into the folder.

New servers there need only a name and a host. A value typed in a server wins
over the folder.

### Reach a database behind the server

In the **Tunnels** tab of the server:

| Field | Value |
| --- | --- |
| Local (-L) | `5432:localhost:5432` |

Connect, then point your database client to `localhost:5432` on your computer.

### Go through a bastion host

In the **Options** tab, set **Jump host (-J)** to
`admin@bastion.example.com`.

### Start in the project folder

In the **Options** tab, set **Run on connect** to `cd /var/www/example.com`.
You stay connected, already in that folder.

### From the command line

```bash
~/.config/terminator/plugins/ssh_sidebar_lib/ssh-sidebar-cli.py add web1 deploy@web1.example.com -p 2222
```

```bash
~/.config/terminator/plugins/ssh_sidebar_lib/ssh-sidebar-cli.py list
```

---

## 7. Something failed?

1. Turn on **Debug mode** in **Preferences > Plugins > SSHSidebar**.
2. Repeat what failed.
3. Create the report:

   ```bash
   bash ~/.config/terminator/plugins/ssh_sidebar_lib/report.sh
   ```

4. Attach the file to an
   [issue](https://github.com/andrewlinuxadmin/terminator-plugin-ssh-sidebar/issues).

<img src="screenshots/preferences.png" alt="The plugin page in Terminator's preferences" width="600">

---

## Need more?

The [full manual](USAGE.md) covers every option, limit and the command line.
