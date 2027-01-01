"""The window of a folder's defaults."""

from gi.repository import GLib, Gtk

from ssh_sidebar_lib import folders
from ssh_sidebar_lib.ui import appearance, background
from ssh_sidebar_lib.ui.dialog import show_error
from ssh_sidebar_lib.i18n import tr

ENTRIES = (('user', 'user'), ('port', 'port'), ('identity', 'identity'),
           ('jump', 'jump'))


class FolderDialog:
    def __init__(self, parent, name, values, given=None):
        """given: what folders.inherited() says the folders above give."""
        self.dialog = Gtk.Dialog(title=tr('defaults_title', name=name),
                                 transient_for=parent, modal=True)
        self.dialog.add_buttons('_' + tr('cancel'), Gtk.ResponseType.CANCEL,
                                '_' + tr('save'), Gtk.ResponseType.OK)
        self.dialog.set_default_response(Gtk.ResponseType.OK)
        grid = Gtk.Grid(row_spacing=6, column_spacing=10)
        grid.set_border_width(10)
        note = Gtk.Label(label=tr('defaults_note'), xalign=0,
                         max_width_chars=50)
        note.set_line_wrap(True)
        grid.attach(note, 0, 0, 2, 1)
        self.widgets = {}
        for key, label in ENTRIES:
            self.widgets[key] = Gtk.Entry(text=values.get(key, ''),
                                          hexpand=True,
                                          activates_default=True)
        self.widgets['profile'] = appearance.profile_combo(
            values.get('profile', ''))
        self.widgets['color'] = appearance.color_combo(values.get('color', ''))
        for key in ('sftp', 'follow'):
            self.widgets[key] = appearance.sftp_combo(values.get(key, ''))
        view = Gtk.TextView(monospace=True, accepts_tab=False)
        view.get_buffer().set_text('\n'.join(values.get('options', [])))
        view.set_tooltip_text(tr('help_options'))
        self.widgets['options'] = view
        labels = dict(ENTRIES, profile='profile', color='color',
                      sftp='sftp', follow='follow', options='options')
        given = given or {}
        self.notes = {}
        row = 0
        for key, widget in self.widgets.items():
            row += 1
            label = Gtk.Label(label=tr(labels[key]), xalign=0)
            label.set_mnemonic_widget(widget)
            grid.attach(label, 0, row, 1, 1)
            if key == 'options':
                scroll = Gtk.ScrolledWindow(shadow_type=Gtk.ShadowType.IN,
                                            hexpand=True)
                scroll.set_size_request(-1, 90)
                scroll.add(widget)
                widget = scroll
            grid.attach(widget, 1, row, 1, 1)
            lines = self._from_above(key, given)
            if lines:
                row += 1
                note = Gtk.Label(xalign=0, max_width_chars=50)
                note.set_line_wrap(True)
                note.set_markup('<i>%s</i>' % GLib.markup_escape_text(
                    '\n'.join(lines)))
                self.notes[key] = note
                grid.attach(note, 1, row, 1, 1)
        area = self.dialog.get_content_area()
        area.set_border_width(6)
        for key in ('user', 'port', 'identity', 'jump', 'options'):
            self.widgets[key].set_direction(Gtk.TextDirection.LTR)
        area.add(grid)
        area.show_all()

    @staticmethod
    def _from_above(key, given):
        if key not in given:
            return []
        if key == 'options':
            return [tr('inherited', value=option, folder=folder)
                    for option, folder in given[key]]
        value, folder = given[key]
        if key == 'color':
            value = appearance.color_name(value)
        elif key in ('sftp', 'follow'):
            value = tr('sftp_' + value)
        return [tr('inherited', value=value, folder=folder)]

    def read(self):
        values = {key: self.widgets[key].get_text().strip()
                  for key, _label in ENTRIES}
        for key in ('profile', 'color', 'sftp', 'follow'):
            values[key] = self.widgets[key].get_active_id() or ''
        buffer = self.widgets['options'].get_buffer()
        text = buffer.get_text(*buffer.get_bounds(), False)
        values['options'] = [line.strip() for line in text.splitlines()
                             if line.strip()]
        return values

    def run(self, save):
        """Show until saved (calling save(values)) or cancelled.

        save returning False keeps the window open.
        """
        while self.dialog.run() == Gtk.ResponseType.OK:
            values = self.read()
            problem = background.run(
                lambda: folders.check_defaults(values), self.dialog)
            if problem:
                show_error(self.dialog, tr('review'), problem)
                continue
            try:
                if save(values) is False:
                    continue
            except (OSError, ValueError) as ex:
                show_error(self.dialog, tr('save_failed'), str(ex))
                continue
            break
        self.dialog.destroy()
