"""Plugin options in Preferences > Plugins.

Terminator does not offer this: PrefsEditor.set_plugin is an empty method and the
pane only says "this plugin has no configuration options". We replace that method
to put our own content there when SSHSidebar is selected.
"""

from gi.repository import GLib, Gtk

from terminatorlib.prefseditor import PrefsEditor
from terminatorlib.util import err

from ssh_sidebar_lib import i18n, settings
from ssh_sidebar_lib.i18n import tr
from ssh_sidebar_lib.version import VERSION

PLUGIN = 'SSHSidebar'
_originals = {}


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

    updates = Gtk.CheckButton(label=tr('check_updates'),
                              active=values['check_updates'])
    updates.connect('toggled', lambda check: on_change(
        'check_updates', check.get_active()))
    page.pack_start(updates, False, False, 0)
    version = Gtk.Label(label=tr('version', version=VERSION), xalign=0)
    page.pack_start(version, False, False, 0)

    page.language = combo
    page.open_on_start = startup
    page.refresh_interval = interval
    page.check_updates = updates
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
