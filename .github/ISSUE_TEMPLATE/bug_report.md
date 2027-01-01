---
name: Bug report
about: Something in the SSH sidebar does not work
labels: bug
---

# Bug report

**Generate the problem report and attach it to this issue.**

1. Turn on **Debug mode** in *Preferences > Plugins > SSHSidebar*.
2. Repeat what fails.
3. Run:

   ```bash
   bash ~/.config/terminator/plugins/ssh_sidebar_lib/report.sh
   ```

4. Read the `ssh-sidebar-report-*.txt` file left in your home folder and drag it
   into this issue. It has no session names, hosts, user names or passwords.

## About the Files tab or an editor (if that is what fails)

- Server: Linux / other; with or without a shell (SFTP only):
- Follow `cd`: on / off. Editor: internal / external:

Do not write server names, users or real paths.

## What you did

## What you expected

## What happened
