# Keep the screenshots up to date

After any change to what the user sees (sidebar, menus, session form,
preferences, icons, texts in English, or a new feature worth showing), update
the images in `docs/screenshots/`, the "Screenshots" section of `README.md` and
`docs/QUICKSTART.md` in the same task, and say so in the answer. Copying the
plugin to
`~/.config/terminator/plugins` does not include them.

| Image | Shows |
| --- | --- |
| `open-sidebar.png` | Terminal's context menu with the entry that opens the sidebar |
| `sidebar.png` | Sidebar with folders beside a terminal |
| `context-menu.png` | Menu of a session |
| `files-panel.png` | *Files* tab, with the menu of a file |
| `editor.png` | Internal editor with a file of the server |
| `session-form.png` | Editing a session |
| `preferences.png` | Plugin page in Terminator's preferences |
| `gear-menu.png` | Menu of the gear button |
| `follow-cd.png` | *Options* tab of a session, with *Follow cd* on |

- Look as the maintainer's Terminator does: Breeze dark, red title bar on the
  focused terminal with Terminator's own icons, Noto Sans Mono 11, green
  prompt, interface in English.
- Only example data (`example.com`, `192.0.2.x`, `demo@laptop`). The repository
  is public: never a real session, user or host.
- Capture in an isolated HOME and headless compositor, never from the real
  configuration or screen. Look at every image before using it.
- Commit and push only when asked.
