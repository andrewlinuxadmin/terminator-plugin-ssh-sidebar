"""Plugin options in Preferences > Plugins.

Terminator does not offer this: PrefsEditor.set_plugin is an empty method and the
pane only says "this plugin has no configuration options". We replace that method
to put our own content there when SSHSidebar is selected.
"""

import os
import shlex

from gi.repository import GLib, Gtk, Pango

from terminatorlib.prefseditor import PrefsEditor
from terminatorlib.util import err

from ssh_sidebar_lib import i18n, settings
from ssh_sidebar_lib import install as installer
from ssh_sidebar_lib.ui import shortcuts
from ssh_sidebar_lib.i18n import tr
from ssh_sidebar_lib.version import VERSION

PLUGIN = 'SSHSidebar'
_originals = {}


def report_command():
    script = os.path.join(installer.plugins_folder(), installer.LIB, 'report.sh')
    home = os.path.expanduser('~') + os.sep
    if script.startswith(home):
        return 'bash ~/' + shlex.quote(script[len(home):])
    return 'bash ' + shlex.quote(script)


def build(values, on_change):
    """The pane contents; on_change(key, value) on every change."""
    names = i18n.available()
    combo = Gtk.ComboBoxText(hexpand=True)
    combo.append(i18n.SYSTEM, tr('system_default',
                                 name=names[i18n.system_language()]))
    for code, name in names.items():
        combo.append(code, name)
    if not combo.set_active_id(i18n.preference()):
        combo.set_active_id(i18n.SYSTEM)
    combo.connect('changed', lambda box: on_change(
        'language', box.get_active_id()))

    page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
    page.set_border_width(16)
    note = Gtk.Label(label=tr('prefs_saved_now'), xalign=0)
    note.set_line_wrap(True)
    page.pack_start(note, False, False, 0)

    row = Gtk.Box(spacing=10)
    row.pack_start(Gtk.Label(label=tr('language')), False, False, 0)
    row.pack_start(combo, True, True, 0)
    page.pack_start(row, False, False, 0)
    startup = Gtk.CheckButton(label=tr('open_on_start'),
                              active=values['open_on_start'])
    startup.connect('toggled', lambda check: on_change(
        'open_on_start', check.get_active()))
    page.pack_start(startup, False, False, 0)

    row = Gtk.Box(spacing=10)
    row.pack_start(Gtk.Label(label=tr('refresh_interval')), False, False, 0)
    interval = Gtk.SpinButton.new_with_range(0, settings.MAX_INTERVAL, 1)
    interval.set_value(values['refresh_interval'])
    interval.connect('value-changed', lambda spin: on_change(
        'refresh_interval', spin.get_value_as_int()))
    row.pack_start(interval, False, False, 0)
    page.pack_start(row, False, False, 0)

    row = Gtk.Box(spacing=10)
    row.pack_start(Gtk.Label(label=tr('font_size')), False, False, 0)
    font = Gtk.SpinButton.new_with_range(0, settings.MAX_FONT, 1)
    font.set_value(values['font_size'])
    previous = [values['font_size']]

    def font_changed(spin):
        size = spin.get_value_as_int()
        if 0 < size < settings.MIN_FONT:  # skip the sizes too small to read
            spin.set_value(0 if previous[0] else settings.MIN_FONT)
            return
        previous[0] = size
        on_change('font_size', size)

    font.connect('value-changed', font_changed)
    row.pack_start(font, False, False, 0)
    page.pack_start(row, False, False, 0)

    single = Gtk.CheckButton(label=tr('single_folder'),
                             active=values['single_folder'])
    single.connect('toggled', lambda check: on_change(
        'single_folder', check.get_active()))
    page.pack_start(single, False, False, 0)

    def switched_number(flag, number, label, unit, maximum):
        """A check box and the number that only matters when it is on."""
        check = Gtk.CheckButton(label=tr(label), active=values[flag])
        spin = Gtk.SpinButton.new_with_range(1, maximum, 1)
        spin.set_value(values[number])
        spin.set_sensitive(values[flag])

        def toggled(button):
            spin.set_sensitive(button.get_active())
            on_change(flag, button.get_active())

        check.connect('toggled', toggled)
        spin.connect('value-changed', lambda widget: on_change(
            number, widget.get_value_as_int()))
        line = Gtk.Box(spacing=10)
        line.pack_start(check, False, False, 0)
        line.pack_start(spin, False, False, 0)
        if unit:
            line.pack_start(Gtk.Label(label=tr(unit)), False, False, 0)
        page.pack_start(line, False, False, 0)
        return check, spin

    show_recent, recent_count = switched_number(
        'show_recent', 'recent_count', 'show_recent', None,
        settings.MAX_RECENT)
    trash_purge, trash_days = switched_number(
        'trash_purge', 'trash_days', 'trash_purge', 'days', settings.MAX_DAYS)

    def labelled(label, widget):
        line = Gtk.Box(spacing=10)
        line.pack_start(Gtk.Label(label=tr(label)), False, False, 0)
        line.pack_start(widget, False, False, 0)
        page.pack_start(line, False, False, 0)
        return widget

    side = Gtk.ComboBoxText()
    side.append('left', tr('side_left'))
    side.append('right', tr('side_right'))
    side.set_active_id(values['side'])
    side.connect('changed', lambda box: on_change('side', box.get_active_id()))
    labelled('side', side)
    current = {key: values[key]
               for key in ('shortcut_toggle', 'shortcut_search')}

    def shortcut(key):
        def changed(text):
            current[key] = text
            on_change(key, text)

        others = [lambda other=other: current[other]
                  for other in current if other != key]
        return labelled(key, shortcuts.field(values[key], changed, others))

    keys = {key: shortcut(key) for key in current}

    updates = Gtk.CheckButton(label=tr('check_updates'),
                              active=values['check_updates'])
    updates.connect('toggled', lambda check: on_change(
        'check_updates', check.get_active()))
    page.pack_start(updates, False, False, 0)
    debug = Gtk.CheckButton(label=tr('debug_mode'), active=values['debug'])
    debug.connect('toggled', lambda check: on_change(
        'debug', check.get_active()))
    page.pack_start(debug, False, False, 0)
    # selectable, so that the command can be copied
    command = Gtk.Label(label=tr('debug_help', command=report_command()),
                        xalign=0, selectable=True)
    command.set_line_wrap(True)
    command.set_line_wrap_mode(Pango.WrapMode.WORD_CHAR)
    command.set_max_width_chars(40)
    command.set_can_focus(False)
    page.pack_start(command, False, False, 0)
    version = Gtk.Label(label=tr('version', version=VERSION), xalign=0)
    page.pack_start(version, False, False, 0)

    page.language = combo
    page.open_on_start = startup
    page.refresh_interval = interval
    page.check_updates = updates
    page.debug = debug
    page.font_size = font
    page.single_folder = single
    page.side = side
    page.shortcut_toggle = keys['shortcut_toggle']
    page.shortcut_search = keys['shortcut_search']
    page.show_recent, page.recent_count = show_recent, recent_count
    page.trash_purge, page.trash_days = trash_purge, trash_days
    page.show_all()
    return page


def _replace_content(editor, widget):
    """Swap what is on the right side of the plugins tab."""
    label = editor._ssh_label
    paned = editor._ssh_paned_prefs
    current = paned.get_child2()
    if current is widget:
        return
    if current:
        paned.remove(current)
        if current is not label:
            current.destroy()
    paned.pack2(widget, True, False)


def show(editor, plugin_name, enabled, on_change, read):
    """Show our options or give back Terminator's original notice."""
    if not hasattr(editor, '_ssh_label'):
        label = editor.builder.get_object('pluginpanelabel')
        if not isinstance(label.get_parent(), Gtk.Paned):
            return  # the preferences layout changed in a newer version
        editor._ssh_label = label
        editor._ssh_paned_prefs = label.get_parent()
    if plugin_name != PLUGIN or not enabled():
        _replace_content(editor, editor._ssh_label)
        return

    def changed(key, value):
        on_change(key, value)
        if key == 'language':
            # Redraw in the new language, outside the combo's own signal
            GLib.idle_add(lambda: show(
                editor, plugin_name, enabled, on_change, read))

    _replace_content(editor, build(read(), changed))


def open_preferences(terminal):
    """Terminator's preferences, on the Plugins tab with this plugin chosen."""
    editor = PrefsEditor(terminal)
    plugins = editor.builder.get_object('pluginlist')
    notebook = editor.builder.get_object('notebook1')
    for number in range(notebook.get_n_pages()):
        if plugins.is_ancestor(notebook.get_nth_page(number)):
            notebook.set_current_page(number)
    row = editor.pluginiters.get(PLUGIN)
    if row:
        plugins.get_selection().select_iter(row)
    return editor


def install(enabled, on_change, read):
    if _originals:
        return
    _originals.update(set_plugin=PrefsEditor.set_plugin,
                      on_plugin_toggled=PrefsEditor.on_plugin_toggled)

    def set_plugin(editor, plugin_name):
        _originals['set_plugin'](editor, plugin_name)
        try:
            show(editor, plugin_name, enabled, on_change, read)
        except Exception as ex:
            err('SSHSidebar: preferences: %s' % ex)

    def on_plugin_toggled(editor, cell, path):
        _originals['on_plugin_toggled'](editor, cell, path)
        # Enabling or disabling the selected plugin updates the pane right away
        previous = getattr(editor, 'previous_plugin_selection', None)
        if previous == PLUGIN:
            set_plugin(editor, previous)

    PrefsEditor.set_plugin = set_plugin
    PrefsEditor.on_plugin_toggled = on_plugin_toggled


def uninstall():
    for name, original in _originals.items():
        setattr(PrefsEditor, name, original)
    _originals.clear()
