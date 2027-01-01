"""Attaches the sidebar to Terminator's window and manages the plugin.

Terminator's window is a Gtk.Window and takes a single child (terminal, split or
tabs). To attach the sidebar we put a Gtk.Paned between the window and that
child:

    Window -> Gtk.Paned -> [ sidebar | original child ]

Terminator's code must not notice the Paned, so Window.add, remove and get_child
(and the child's get_parent) are redirected to keep behaving as if the child sat
directly in the window.
"""

import importlib.util
import os
import sys

from gi.repository import Gdk, GLib, Gtk

from terminatorlib import plugin
from terminatorlib.config import Config
from terminatorlib.terminator import Terminator
from terminatorlib.util import err, get_config_dir
from terminatorlib.version import APP_VERSION
from terminatorlib.window import Window

from ssh_sidebar_lib import folders, i18n, install, migrate
from ssh_sidebar_lib.ui import fonts, icons, prefs_page
from ssh_sidebar_lib import recent, settings
from ssh_sidebar_lib.ui import shortcuts
from ssh_sidebar_lib import log, trash, uninstall
from ssh_sidebar_lib.version import VERSION
from ssh_sidebar_lib.ui import files_jobs, transfer_ui, update_ui
from ssh_sidebar_lib.ui.dialog import show_error
from ssh_sidebar_lib.i18n import tr
from ssh_sidebar_lib.ui.panel import SessionPanel, data_file, refresh_all
from ssh_sidebar_lib.ui.files_panel import FilesPanel
from ssh_sidebar_lib.ui.watcher import FileWatcher, signature

SAVE_WIDTH_AFTER = 600  # ms without dragging
UPDATE_DELAY = 5  # seconds after start, to stay out of the way
# The file Terminator loads; it only imports SSHSidebar from here
MAIN_FILE = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__)))), 'ssh_sidebar.py')

# Terminator reloads plugins for every new terminal, so state lives in the
# module and in the windows, never in the plugin instance.
_original = {}
_enabled = False
_css = None
_watcher = None
_update_checked = False
_cache = None  # of the preferences, see _cached_settings

# Terminator's window is transparent: whatever does not paint its own
# background shows what is behind it. Only the sidebar and the separator are
# painted, so the terminals' transparency is left alone.
CSS = b"""
.ssh-sidebar {
    background-color: @theme_bg_color;
    padding: 6px;
}
/* relative, so that the font size preference still applies */
.ssh-sidebar label.ssh-name {
    font-size: 90%;
}
.ssh-sidebar label.ssh-title {
    padding-top: 4px;
    padding-bottom: 2px;
}
.ssh-tabs button {
    min-width: 0;
    padding-left: 6px;
    padding-right: 6px;
}
.ssh-tools button {
    min-width: 16px;
    padding: 3px;
}
paned.ssh-paned > separator {
    background-color: @theme_bg_color;
}
"""


def _load_css(window):
    global _css
    if _css:
        return
    _css = Gtk.CssProvider()
    _css.load_from_data(CSS)
    Gtk.StyleContext.add_provider_for_screen(
        window.get_screen(), _css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)


def _build_sidebar(window):
    fonts.apply(window.get_screen(), _settings()['font_size'])
    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
    box.set_size_request(settings.MIN_WIDTH, -1)
    box.get_style_context().add_class('ssh-sidebar')

    header = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
    title = Gtk.Label(xalign=0)
    title.set_markup('<b>%s</b>' % GLib.markup_escape_text(tr('title')))
    header.pack_start(title, True, True, 0)

    close = icons.button('close', Gtk.IconSize.MENU)
    close.set_relief(Gtk.ReliefStyle.NONE)
    keys = shortcuts.label(
        settings.load(get_config_dir())['shortcut_toggle'])
    close.set_tooltip_text(
        '%s (%s)' % (tr('hide_tooltip'), keys) if keys else tr('hide_tooltip'))
    close.get_accessible().set_name(tr('hide_tooltip'))
    close.connect('clicked', lambda _button: _set_visible(window, False))
    header.pack_end(close, False, False, 0)

    gear = icons.button('settings', Gtk.IconSize.MENU)
    gear.set_relief(Gtk.ReliefStyle.NONE)
    gear.set_tooltip_text(tr('settings_tooltip'))
    gear.connect('clicked', lambda button: _open_menu(window, button))
    header.pack_end(gear, False, False, 0)
    box.pack_start(header, False, False, 0)

    panel = SessionPanel(window)
    window._ssh_panel = panel
    files = FilesPanel(window)
    window._ssh_files = files
    stack = window._ssh_stack = Gtk.Stack()
    stack.add_titled(panel, 'sessions', tr('tab_sessions'))
    stack.add_titled(files, 'files', tr('tab_files'))
    # Gtk's own switcher: signal handlers in Python on the stack crash PyGObject
    # when a window that was never destroyed is collected at exit
    switcher = Gtk.StackSwitcher(stack=stack, halign=Gtk.Align.CENTER)
    switcher.get_style_context().add_class('ssh-tabs')
    box.pack_start(switcher, False, False, 0)
    box.pack_start(stack, True, True, 0)

    box.show_all()
    # Keeps a show_all() on the window from reopening a hidden sidebar
    box.set_no_show_all(True)
    return box


def _paned(window):
    return getattr(window, '_ssh_paned', None)


def _sidebar(paned):
    return paned.get_child2() if paned.ssh_right else paned.get_child1()


def _content(paned):
    return paned.get_child1() if paned.ssh_right else paned.get_child2()


def _pack_sidebar(paned, box):
    (paned.pack2 if paned.ssh_right else paned.pack1)(box, False, False)


def _pack_content(paned, child):
    (paned.pack1 if paned.ssh_right else paned.pack2)(child, True, False)


def _set_visible(window, visible):
    paned = _paned(window)
    if paned:
        _sidebar(paned).set_visible(visible)


def _position_for(paned, width):
    """The separator's position that gives the sidebar this width."""
    if not paned.ssh_right:
        return width
    handle = paned.get_handle_window()
    return max(paned.get_allocated_width() - width
               - (handle.get_width() if handle else 1), 0)


def _keep_width(paned):
    """Give the sidebar the saved width, and save the one it is dragged to."""
    state = {'placed': False, 'timer': None}

    def place():
        if paned.get_allocated_width() > 1:
            paned.set_position(_position_for(paned, _settings()['width']))
            state['placed'] = True
        return False

    def allocated(*_args):
        if not state['placed']:
            GLib.idle_add(place)

    def save():
        state['timer'] = None
        box = _sidebar(paned) if paned.get_parent() else None
        if box and box.get_visible():
            width = box.get_allocated_width()
            if width != _settings()['width'] and \
                    settings.MIN_WIDTH <= width <= settings.MAX_WIDTH:
                _save_setting('width', width)
        return False

    def moved(*_args):
        if state['placed']:
            if state['timer']:
                GLib.source_remove(state['timer'])
            state['timer'] = GLib.timeout_add(SAVE_WIDTH_AFTER, save)

    def destroyed(*_args):
        if state['timer']:
            GLib.source_remove(state['timer'])
            state['timer'] = None

    paned.connect('size-allocate', allocated)
    paned.connect('notify::position', moved)
    paned.connect('destroy', destroyed)


def _focus_terminal(window):
    terminal = Terminator().last_focused_term
    visible = list(window.get_visible_terminals())
    if visible:
        (terminal if terminal in visible else visible[0]).grab_focus()


def _on_key(window, event):
    """The shortcuts; keys they do not use go on to the terminal."""
    paned = _paned(window)
    if not paned:
        return False
    values = _cached_settings()
    box = _sidebar(paned)
    if shortcuts.taken_by_terminator(*shortcuts.pressed(event)):
        return False  # Terminator's bindings come first
    if shortcuts.matches(event, values['shortcut_toggle']):
        box.set_visible(not box.get_visible())
        if not box.get_visible():
            _focus_terminal(window)
        return True
    if shortcuts.matches(event, values['shortcut_search']):
        box.set_visible(True)
        window._ssh_stack.set_visible_child_name('sessions')
        window._ssh_panel.search.grab_focus()
        return True
    return False


def _move_sidebars():
    """Attach again, on the side now chosen."""
    for window in Terminator().windows:
        paned = _paned(window)
        if paned:
            visible = _sidebar(paned).get_visible()
            _detach(window)
            _attach(window)
            _set_visible(window, visible)
    return False


def _rebuild_sidebars():
    """Recreate the sidebar contents (e.g. after changing the language)."""
    for window in Terminator().windows:
        paned = _paned(window)
        if not paned:
            continue
        old = _sidebar(paned)
        visible, position = old.get_visible(), paned.get_position()
        old.destroy()
        _pack_sidebar(paned, _build_sidebar(window))
        paned.set_position(position)
        _set_visible(window, visible)
    return False


def _open_menu(window, button):
    menu = transfer_ui.build_menu(
        window, lambda: GLib.idle_add(_reload),
        lambda: GLib.idle_add(_uninstall, window))
    menu.attach_to_widget(button, None)
    menu.popup_at_widget(button, Gdk.Gravity.SOUTH_EAST,
                         Gdk.Gravity.NORTH_EAST, None)


def upgrade_config():
    """Convert the files of an older version, and say what was done."""
    try:
        result = migrate.upgrade(get_config_dir())
    except (OSError, migrate.UpgradeError) as ex:
        err('SSHSidebar: configuration not converted: %s' % ex)
        _tell_later('config_upgrade_failed', str(ex))
        return
    if result.status != 'current' and result.backups:
        files = '\n'.join(sorted(result.backups))
        err('SSHSidebar: configuration %s, copies in %s' % (
            result.status, files))
        _tell_later('config_newer' if result.status == 'newer'
                    else 'config_upgraded', files, version=result.version)


def _tell_later(key, detail, **values):
    """A message window once Terminator is running."""
    def show():
        dialog = Gtk.MessageDialog(message_type=Gtk.MessageType.INFO,
                                   text=tr(key, **values))
        dialog.format_secondary_text(detail)
        dialog.add_button(tr('close'), Gtk.ResponseType.CLOSE)
        dialog.connect('response', lambda d, _response: d.destroy())
        dialog.show()
        return False

    GLib.idle_add(show)


def _settings():
    return settings.load(get_config_dir())


def _cached_settings():
    """_settings() for every key typed: read again only if the file changed."""
    global _cache
    path = os.path.join(get_config_dir(), settings.FILE)
    seen = path, signature(path)
    if not _cache or _cache[0] != seen:
        _cache = seen, _settings()
    return _cache[1]


def _save_setting(key, value):
    try:
        if key == 'language':
            i18n.save(get_config_dir(), value)
        else:
            settings.save(get_config_dir(), **{key: value})
    except OSError as ex:
        show_error(None, tr('save_failed'), str(ex))
        return
    log.write('setting', key=key, value=value)
    if key == 'language':
        _rebuild_sidebars()
    elif key == 'refresh_interval':
        _watch_sessions()
    elif key == 'single_folder':
        _apply_single_folder(value)
    elif key in ('show_recent', 'recent_count'):
        refresh_all()
    elif key == 'side':
        GLib.idle_add(_move_sidebars)
    elif key in ('sftp', 'follow', 'editor', 'edit_with'):
        pass  # read when connecting
    elif key == 'font_size':
        fonts.apply(Gdk.Screen.get_default(), value)


def _apply_single_folder(enabled):
    if enabled:
        try:
            folders.keep_one_open(data_file())
        except (OSError, ValueError) as ex:
            show_error(None, tr('save_failed'), str(ex))
    refresh_all()


def _watch_sessions():
    """Keep one timer that rereads the sessions file when it changes."""
    global _watcher
    if not _watcher:
        _watcher = FileWatcher(data_file(), refresh_all,
                               folders.path_for(data_file()),
                               os.path.join(os.path.dirname(data_file()),
                                            recent.FILE))
    _watcher.set_interval(_settings()['refresh_interval'])


def _stop_watching():
    global _watcher
    if _watcher:
        _watcher.stop()
    _watcher = None


def _check_updates_once():
    """Once per Terminator process, if the user wants it."""
    global _update_checked
    if _update_checked or not _settings()['check_updates']:
        return
    _update_checked = True

    def check():
        if _enabled:
            update_ui.check(reload=lambda: GLib.idle_add(_reload))
        return False

    GLib.timeout_add_seconds(UPDATE_DELAY, check)


def _is_enabled():
    return 'SSHSidebar' in plugin.PluginRegistry().instances


def _adopt(window, child):
    """Make the child believe its parent is the window itself."""
    child.get_parent = lambda: window


def _release(child):
    child.__dict__.pop('get_parent', None)


def _new_paned(window):
    _load_css(window)
    paned = Gtk.Paned(orientation=Gtk.Orientation.HORIZONTAL)
    paned.get_style_context().add_class('ssh-paned')
    paned.ssh_right = _settings()['side'] == 'right'
    _pack_sidebar(paned, _build_sidebar(window))
    _keep_width(paned)
    paned.show()
    return paned


def _attach(window):
    """Attach the sidebar to a window that may already have a child."""
    if _paned(window):
        return
    child = Gtk.Bin.get_child(window)
    paned = _new_paned(window)
    if not _settings()['open_on_start']:
        _sidebar(paned).set_visible(False)
    if child:
        focus = window.get_focus()
        _original['remove_gtk'](window, child)
        _pack_content(paned, child)
        _adopt(window, child)
    _original['add_gtk'](window, paned)
    window._ssh_paned = paned
    window._ssh_keys = window.connect('key-press-event', _on_key)
    if child and focus:
        focus.grab_focus()


def _detach(window):
    """Remove the sidebar and give the child back to the window."""
    paned = _paned(window)
    if not paned:
        return
    child = _content(paned)
    focus = window.get_focus()
    if child:
        paned.remove(child)
        _release(child)
    _original['remove_gtk'](window, paned)
    if getattr(window, '_ssh_keys', None):
        window.disconnect(window._ssh_keys)
        window._ssh_keys = None
    window._ssh_paned = None
    window._ssh_panel = window._ssh_files = window._ssh_stack = None
    if child:
        _original['add_gtk'](window, child)
        if focus:
            focus.grab_focus()
    paned.destroy()


def _window_get_child(window):
    paned = _paned(window)
    return _content(paned) if paned else Gtk.Bin.get_child(window)


def _window_add(window, widget, metadata=None):
    if _enabled:
        _attach(window)
    paned = _paned(window)
    if not paned:
        return _original['add'](window, widget, metadata)

    # The original Window.add calls Gtk.Window.add(self, widget) and then connects
    # the signals. Only that call is redirected into the Paned.
    def add_to_paned(_window, child):
        _pack_content(paned, child)
        _adopt(window, child)

    had_own = 'add' in Gtk.Window.__dict__
    previous = Gtk.Window.add
    Gtk.Window.add = add_to_paned
    try:
        return _original['add'](window, widget, metadata)
    finally:
        if had_own:
            Gtk.Window.add = previous
        else:
            del Gtk.Window.add


def _window_remove(window, widget):
    paned = _paned(window)
    if not paned or _content(paned) is not widget:
        return _original['remove'](window, widget)
    paned.remove(widget)
    _release(widget)
    window.disconnect_child(widget)
    return True


def _patch_window():
    if _original:
        return
    _original.update(add=Window.add, remove=Window.remove,
                     add_gtk=Gtk.Window.add, remove_gtk=Gtk.Window.remove)
    Window.add = _window_add
    Window.remove = _window_remove
    Window.get_child = _window_get_child


def _attach_open_windows():
    if _enabled:
        for window in Terminator().windows:
            # Windows still empty get the sidebar on their first Window.add
            if Gtk.Bin.get_child(window):
                try:
                    _attach(window)
                except Exception as ex:
                    err('SSHSidebar: could not attach the sidebar: %s' % ex)
    return False


def _detach_if_disabled():
    # unload() is also called on reloads; only remove if the plugin was not
    # instantiated again.
    global _enabled
    if 'SSHSidebar' not in plugin.PluginRegistry().instances:
        _enabled = False
        _stop_watching()
        for window in Terminator().windows:
            _detach(window)
        if _pending():  # nothing is stopped, which has to be known
            dialog = Gtk.MessageDialog(message_type=Gtk.MessageType.WARNING,
                                       text=tr('disabled_pending'))
            dialog.add_button(tr('close'), Gtk.ResponseType.CLOSE)
            dialog.connect('response', lambda d, _response: d.destroy())
            dialog.show()
    return False


def _unpatch_window():
    if _original:
        Window.add = _original['add']
        Window.remove = _original['remove']
        del Window.get_child  # the inherited Gtk.Bin.get_child applies again
        _original.clear()


def _pending():
    """Transfers and edited files of any window that are not done."""
    found = []
    for window in Terminator().windows:
        found += [text for text in files_jobs.pending(window)
                  if text not in found]
    return found


def _confirm_uninstall(window):
    dialog = Gtk.MessageDialog(transient_for=window, modal=True,
                               message_type=Gtk.MessageType.WARNING,
                               text=tr('uninstall_question'))
    details = [tr('uninstall_detail', folder=install.plugins_folder())]
    details += _pending()
    dialog.format_secondary_text('\n\n'.join(details))
    dialog.add_buttons(tr('cancel'), Gtk.ResponseType.CANCEL,
                       tr('uninstall_confirm'), Gtk.ResponseType.OK)
    dialog.set_default_response(Gtk.ResponseType.CANCEL)
    response = dialog.run()
    dialog.destroy()
    return response == Gtk.ResponseType.OK


def _disable_plugin():
    """Turn the plugin off now and in Terminator's configuration."""
    config = Config()
    config['enabled_plugins'] = [
        name for name in config['enabled_plugins'] if name != 'SSHSidebar']
    config.save()
    registry = plugin.PluginRegistry()
    if 'SSHSidebar' in registry.instances:
        registry.disable('SSHSidebar')  # removes the sidebar when idle
    registry.available_plugins.pop('SSHSidebar', None)


def _uninstall(window):
    if not _confirm_uninstall(window):
        return False
    try:
        uninstall.remove(install.plugins_folder())
    except (OSError, install.UpdateError) as ex:
        show_error(window, tr('uninstall_failed'), str(ex))
        return False
    try:
        _disable_plugin()
    except Exception as ex:  # the files are gone; say what is left to do
        err('SSHSidebar: could not disable the plugin: %s' % ex)
    prefs_page.uninstall()
    done = Gtk.MessageDialog(message_type=Gtk.MessageType.INFO,
                             text=tr('uninstall_done'))
    done.add_button(tr('close'), Gtk.ResponseType.CLOSE)
    done.connect('response', lambda d, _response: d.destroy())
    done.show()
    return False


def _reload():
    """Re-read the plugin and recreate the sidebar, keeping the terminals open."""
    global _enabled, _css
    # Load the new code on the side: if it fails, the current one stays

    def lib_modules():
        return [n for n in sys.modules
                if n.split('.')[0] == 'ssh_sidebar_lib']

    previous = {name: sys.modules.pop(name) for name in lib_modules()}
    importlib.invalidate_caches()
    spec = importlib.util.spec_from_file_location('ssh_sidebar', MAIN_FILE)
    main = importlib.util.module_from_spec(spec)
    try:
        spec.loader.exec_module(main)  # imports the new library
        module = sys.modules['ssh_sidebar_lib.ui.sidebar']
    except Exception as ex:
        for name in lib_modules():
            del sys.modules[name]
        sys.modules.update(previous)
        err('SSHSidebar: reload failed: %s' % ex)
        log.error('reload_failed', ex)
        dialog = Gtk.MessageDialog(message_type=Gtk.MessageType.ERROR,
                                   text=tr('reload_failed'))
        dialog.format_secondary_text('%s: %s' % (type(ex).__name__, ex))
        dialog.add_button(tr('close'), Gtk.ResponseType.CLOSE)
        dialog.connect('response', lambda d, _response: d.destroy())
        dialog.show()
        return False

    layout = []
    for window in Terminator().windows:
        paned = _paned(window)
        if paned:
            layout.append((window, _sidebar(paned).get_visible()))
            _detach(window)
    _enabled = False
    _stop_watching()
    _unpatch_window()
    prefs_page.uninstall()
    if _css:
        Gtk.StyleContext.remove_provider_for_screen(
            layout[0][0].get_screen() if layout else
            Terminator().windows[0].get_screen(), _css)
        _css = None

    sys.modules['ssh_sidebar'] = main
    module._update_checked = True  # a reload is not a start
    registry = plugin.PluginRegistry()
    registry.available_plugins['SSHSidebar'] = module.SSHSidebar
    registry.instances['SSHSidebar'] = module.SSHSidebar()
    module._attach_open_windows()
    for window, visible in layout:
        module._set_visible(window, visible)
    return False


class SSHSidebar(plugin.MenuItem):
    """Shows an SSH sessions sidebar in the main window."""
    capabilities = ['terminal_menu']

    def __init__(self):
        global _enabled
        plugin.MenuItem.__init__(self)
        _patch_window()
        log.setup(get_config_dir())
        log.watch_errors()
        log.write('start', version=VERSION, terminator=APP_VERSION,
                  python='%d.%d.%d' % sys.version_info[:3],
                  session=os.environ.get('XDG_SESSION_TYPE', '-'))
        upgrade_config()  # before anything reads the settings
        prefs_page.install(_is_enabled, _save_setting, _settings)
        i18n.load(get_config_dir())
        _enabled = True
        install.make_executable(install.plugins_folder())
        _watch_sessions()
        trash.purge(data_file())
        _check_updates_once()
        GLib.idle_add(_attach_open_windows)

    def callback(self, menuitems, menu, terminal):
        window = terminal.get_toplevel()
        paned = _paned(window)
        item = Gtk.CheckMenuItem.new_with_label(tr('menu_toggle'))
        item.set_active(bool(paned and _sidebar(paned).get_visible()))
        item.connect('toggled',
                     lambda check: _set_visible(window, check.get_active()))
        menuitems.append(item)

    def unload(self):
        GLib.idle_add(_detach_if_disabled)
