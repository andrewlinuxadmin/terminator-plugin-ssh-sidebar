"""The small windows of the files panel."""

from gi.repository import Gtk

from ssh_sidebar_lib import names
from ssh_sidebar_lib.i18n import tr

LISTED = 10  # names shown in a question


def listing(found):
    lines = [names.short(n) for n in found[:LISTED]]
    if len(found) > LISTED:
        lines.append('… (+%d)' % (len(found) - LISTED))
    return '\n'.join(lines)


def ask(window, title, detail, buttons, destroys=None):
    """buttons: (label, response) pairs after Cancel, which is the default.
    destroys: the response that loses something."""
    dialog = Gtk.MessageDialog(transient_for=window, modal=True,
                               message_type=Gtk.MessageType.QUESTION,
                               text=title)
    dialog.format_secondary_text(detail)
    dialog.add_button(tr('cancel'), Gtk.ResponseType.CANCEL)
    for label, response in buttons:
        button = dialog.add_button(label, response)
        if response == destroys:
            button.get_style_context().add_class('destructive-action')
    dialog.set_default_response(Gtk.ResponseType.CANCEL)
    response = dialog.run()
    dialog.destroy()
    return response


def _form(window, title, action):
    dialog = Gtk.Dialog(title=title, transient_for=window, modal=True)
    dialog.add_buttons(tr('cancel'), Gtk.ResponseType.CANCEL,
                       action, Gtk.ResponseType.OK)
    dialog.set_default_response(Gtk.ResponseType.OK)
    area = dialog.get_content_area()
    area.set_spacing(6)
    area.set_border_width(8)
    return dialog, area


def prompt(window, title, label, text, action):
    """The text typed, or None."""
    dialog, area = _form(window, title, action)
    area.pack_start(Gtk.Label(label=label, xalign=0), False, False, 0)
    entry = Gtk.Entry(text=text, activates_default=True, width_chars=40)
    entry.set_direction(Gtk.TextDirection.LTR)
    area.pack_start(entry, False, False, 0)
    area.show_all()
    value = None
    if dialog.run() == Gtk.ResponseType.OK:
        value = entry.get_text()
    dialog.destroy()
    return value


class Permissions:
    """Nine check boxes and the same as an octal number."""

    ROWS = ('perm_owner', 'perm_group', 'perm_others')
    COLUMNS = ('perm_read', 'perm_write', 'perm_execute')

    def __init__(self, window, title, mode, warning='', mixed=0,
                 folders=False):
        """mixed: the bits that differ between the items. Their boxes start
        in between, and stay as each item has them unless set."""
        self.mixed = mixed & 0o7777
        self.mode = mode & 0o7777 & ~self.mixed
        self.dialog, area = _form(window, title, tr('apply'))
        if warning:
            area.pack_start(Gtk.Label(label=warning, xalign=0, wrap=True,
                                      max_width_chars=40), False, False, 0)
        grid = Gtk.Grid(row_spacing=4, column_spacing=12)
        for column, key in enumerate(self.COLUMNS):
            grid.attach(Gtk.Label(label=tr(key)), column + 1, 0, 1, 1)
        self.checks = {}
        for row, who in enumerate(self.ROWS):
            grid.attach(Gtk.Label(label=tr(who), xalign=0), 0, row + 1, 1, 1)
            for column, what in enumerate(self.COLUMNS):
                bit = 0o400 >> (row * 3 + column)
                check = Gtk.CheckButton(active=bool(self.mode & bit),
                                        inconsistent=bool(self.mixed & bit),
                                        halign=Gtk.Align.CENTER)
                check.get_accessible().set_name(
                    '%s: %s' % (tr(who), tr(what)))
                check.connect('toggled', self._checked, bit)
                self.checks[bit] = check
                grid.attach(check, column + 1, row + 1, 1, 1)
        area.pack_start(grid, False, False, 0)
        self.entry = Gtk.Entry(text='' if self.mixed else '%o' % self.mode,
                               max_length=4,
                               width_chars=6, halign=Gtk.Align.START,
                               activates_default=True)
        self.entry.set_direction(Gtk.TextDirection.LTR)
        self.entry.connect('changed', self._typed)
        row = Gtk.Box(spacing=8)
        label = Gtk.Label(label=tr('perm_octal'), xalign=0)
        label.set_mnemonic_widget(self.entry)
        row.pack_start(label, False, False, 0)
        row.pack_start(self.entry, False, False, 0)
        area.pack_start(row, False, False, 0)
        self.recursive = Gtk.CheckButton(label=tr('files_owner_recursive'),
                                         no_show_all=not folders)
        area.pack_start(self.recursive, False, False, 0)
        self.exact = Gtk.CheckButton(label=tr('files_chmod_exact'),
                                     margin_start=20, no_show_all=True)
        self.recursive.connect('toggled', lambda check: self.exact.set_visible(
            check.get_active()))
        area.pack_start(self.exact, False, False, 0)
        area.show_all()

    def _checked(self, check, bit):
        touched = bool(self.mixed & bit)
        self.mixed &= ~bit
        check.set_inconsistent(False)
        mode = self.mode | bit if check.get_active() else self.mode & ~bit
        if mode != self.mode:
            self.mode = mode
            if not touched and not self.mixed:
                self.entry.set_text('%o' % mode)

    def _typed(self, entry):
        mode = self.read()
        if mode is not None:
            self.mode, self.mixed = mode, 0  # a number says every bit
            for bit, check in self.checks.items():
                check.set_inconsistent(False)
                check.set_active(bool(mode & bit))

    def read(self):
        """The mode in the entry, or None if it is not one."""
        text = self.entry.get_text().strip()
        if not 3 <= len(text) <= 4 or set(text) - set('01234567'):
            return None
        return int(text, 8)

    def run(self):
        """(mode, the bits of it to set in each item, also inside folders,
        and to folders exactly), or None."""
        found = None
        if self.dialog.run() == Gtk.ResponseType.OK:
            if self.entry.get_text().strip():
                value = self.read()
            else:
                value = self.mode
            if value is not None:
                inside = self.recursive.get_active()
                found = (value, 0o7777 & ~self.mixed, inside,
                         inside and self.exact.get_active())
        self.dialog.destroy()
        return found


class Owner:
    """The user and group; an empty entry keeps what each file has."""

    def __init__(self, window, title, user, group, folders, named,
                 several=False):
        self.dialog, area = _form(window, title, tr('save'))
        grid = Gtk.Grid(row_spacing=4, column_spacing=12)
        self.entries = []
        for row, (key, value) in enumerate((('perm_owner', user),
                                            ('perm_group', group))):
            grid.attach(Gtk.Label(label=tr(key), xalign=0), 0, row, 1, 1)
            entry = Gtk.Entry(text=value, max_length=33, width_chars=20,
                              activates_default=True)
            entry.set_direction(Gtk.TextDirection.LTR)
            entry.get_accessible().set_name(tr(key))
            grid.attach(entry, 1, row, 1, 1)
            self.entries.append(entry)
        area.pack_start(grid, False, False, 0)
        if several:
            area.pack_start(Gtk.Label(label=tr('files_owner_keep'), xalign=0,
                                      wrap=True, max_width_chars=40),
                            False, False, 0)
        self.recursive = Gtk.CheckButton(label=tr('files_owner_recursive'),
                                         no_show_all=not folders)
        area.pack_start(self.recursive, False, False, 0)
        if not named:
            area.pack_start(Gtk.Label(label=tr('files_owner_ids'), xalign=0,
                                      wrap=True, max_width_chars=40),
                            False, False, 0)
        area.show_all()

    def run(self):
        """(user, group, recursive), or None."""
        value = None
        if self.dialog.run() == Gtk.ResponseType.OK:
            user, group = [e.get_text().strip() for e in self.entries]
            value = user, group, self.recursive.get_active()
        self.dialog.destroy()
        return value


def write_uncopied(window, what):
    """Is a file to be written into although no copy of it can be kept?"""
    return ask(window, tr('files_no_copy_title'),
               tr('files_no_copy_ask') + '\n\n' + what,
               ((tr('files_write_anyway'), 1),)) == 1
