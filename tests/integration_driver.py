"""Plugin loaded by test_integration.py inside a real Terminator.

It runs one scenario, writes what it saw to a JSON file and quits.
"""

import io
import json
import os
import subprocess
import sys
import tarfile
import traceback

from gi.repository import GLib, Gtk, Vte

from terminatorlib import plugin
from terminatorlib.terminator import Terminator

AVAILABLE = ['ZDriver']
RESULT = os.environ.get('DRIVER_RESULT', '')
SCENARIO = os.environ.get('DRIVER_SCENARIO', '')
STEP_MS = 300
POLL_MS = 50
AGAIN = object()  # a step that is not ready yet
report = {}
started = False


def window():
    return Terminator().windows[0]


def terminals():
    return Terminator().terminals


def state():
    top = window()
    paned = getattr(top, '_ssh_paned', None)
    child = top.get_child()
    return {
        'sidebar': bool(paned),
        'visible': bool(paned and paned.get_child1().get_visible()),
        'child': type(child).__name__,
        'parent_is_window': child.get_parent() is top,
        'widgets_in_window': len(Gtk.Container.get_children(top)),
        'terminals': len(terminals()),
        'pids': [t.pid for t in terminals()],
    }


def note(name):
    return lambda: report.__setitem__(name, state())


def screen(terminal):
    row = terminal.vte.get_cursor_position()[1]
    text = terminal.vte.get_text_range_format(
        Vte.Format.TEXT, 0, 0, row + 1, 0)[0]
    return (text or '').replace('\n', '')


def first_session(panel):
    """Not the "Recent" heading that appears after the first connection."""
    return next(r for r in panel.list.get_children() if r.session_id)


def until(condition, seconds=15):
    """A step that waits; the next one tells what is wrong if it never is."""
    end = []

    def step():
        if not end:
            end.append(GLib.get_monotonic_time() + seconds * 1000000)
        if not condition() and GLib.get_monotonic_time() < end[0]:
            return AGAIN
    return step


def has_sidebar():
    return bool(Terminator().windows
                and getattr(window(), '_ssh_paned', None))


def reload_done():
    return window()._ssh_panel is not report['old_panel']


def ran_ssh():
    return [t for t in terminals() if 'Connection refused' in screen(t)]


def connect(mode):
    def run():
        panel = window()._ssh_panel
        before = list(terminals())
        row = first_session(panel)
        panel.list.select_row(row)
        panel._connect(row, mode)
        report['target_' + mode] = [
            t for t in terminals() if t not in before] or None

    def check():
        new = report.pop('target_' + mode)
        hits = ran_ssh()
        report['connect_' + mode] = {
            'terminals': len(terminals()),
            'new_terminal_ran_ssh': bool(new) and new[0] in hits,
            'terminals_that_ran_ssh': len(hits),
        }

    def arrived():
        new = report['target_' + mode]
        return new[0] in ran_ssh() if new else bool(ran_ssh())
    return [run, until(arrived), check]


def connect_to_server():
    """As connect("tab"), where the connection is accepted: nothing to check."""
    start = connect('tab')[0]

    def run():
        start()
        del report['target_tab']  # terminals: not for the report
    return run


def refused(terminal):
    return screen(terminal).count('Connection refused')


def make_group():
    terminator = Terminator()
    terminator.create_group('lab')
    for terminal in terminals()[:2]:
        terminal.set_group(None, 'lab')
    report['before_group'] = [refused(t) for t in terminals()]


def send_to_group():
    panel = window()._ssh_panel
    row = first_session(panel)
    menu = panel._group_menu(row)
    menu.get_children()[0].activate()


def after_group():
    before = report.pop('before_group')
    report['group'] = [refused(t) - n for t, n in zip(terminals(), before)]


def tab_labels():
    book = window().get_child()
    report['tab_labels'] = [
        book.get_tab_label(book.get_nth_page(i)).get_label()
        for i in range(book.get_n_pages())]


def reload():
    from ssh_sidebar_lib.ui import sidebar
    report['old_panel'] = window()._ssh_panel
    GLib.idle_add(sidebar._reload)


def reloaded(name):
    def check():
        report[name] = dict(
            state(),
            new_panel=window()._ssh_panel is not report.pop('old_panel'),
            title=[w.get_text() for w in walk(window()._ssh_paned.get_child1())
                   if isinstance(w, Gtk.Label)][0])
    return check


def walk(widget):
    yield widget
    if isinstance(widget, Gtk.Container):
        for child in widget.get_children():
            yield from walk(child)


def edit_plugin(old, new):
    def run():
        path = os.path.join(os.path.dirname(__file__), 'ssh_sidebar_lib',
                            'ui', 'sidebar.py')
        with open(path) as handle:
            source = handle.read()
        with open(path, 'w') as handle:
            handle.write(source.replace(old, new, 1))
    return run


def error_windows():
    return [top for top in Gtk.Window.list_toplevels()
            if isinstance(top, Gtk.MessageDialog) and top.get_visible()]


def close_dialogs():
    for top in error_windows():
        report['error_shown'] = top.get_property('text')
        top.destroy()


def registry(action):
    return lambda: getattr(plugin.PluginRegistry(), action)('SSHSidebar')


def close_last():
    terminals()[-1].close()


def scenario_layout():
    return [
        note('start'),
        lambda: window().split_axis(terminals()[0], False), note('split'),
        lambda: window().zoom(terminals()[1], False), note('zoom'),
        lambda: window().unzoom(terminals()[1]), note('unzoom'),
        lambda: window().tab_new(terminals()[0]), note('tab'),
        registry('disable'), until(lambda: not has_sidebar()),
        note('disabled'),
        registry('enable'), until(has_sidebar), note('enabled'),
        close_last, note('closed_tab'),
    ]


def scenario_connect():
    return [*connect('here'), *connect('tab'), tab_labels,
            *connect('right'), *connect('below'),
            make_group, send_to_group,
            until(lambda: sum(refused(t) for t in terminals())
                  >= sum(report['before_group']) + 2),
            None, after_group]


def scenario_reload():
    return [
        lambda: window().split_axis(terminals()[0], False), note('before'),
        edit_plugin("tr('title')", "'RELOADED'"),
        reload, until(reload_done), reloaded('reloaded'),
        edit_plugin('UPDATE_DELAY = 5', 'UPDATE_DELAY = ('),
        reload, until(error_windows), close_dialogs, reloaded('broken'),
    ]


def widen():
    window()._ssh_paned.set_position(300)


def width_saved():
    from ssh_sidebar_lib.ui import sidebar
    return sidebar._settings()['width'] == 300


def hide():
    window()._ssh_paned.get_child1().set_visible(False)


def layout_of_sidebar():
    paned = window()._ssh_paned
    report['hidden_reload'] = dict(state(), position=paned.get_position())


def scenario_hidden_reload():
    return [widen, until(width_saved), hide, reload, until(reload_done),
            lambda: report.pop('old_panel'), layout_of_sidebar]


def names(key):
    def run():
        report[key] = [walk_labels(row)[0] for row in
                       window()._ssh_panel.list.get_children()]
    return run


def walk_labels(widget):
    return [w.get_text() for w in walk(widget) if isinstance(w, Gtk.Label)]


def add_with_the_cli():
    script = os.path.join(os.path.dirname(__file__), 'ssh_sidebar_lib',
                          'ssh-sidebar-cli.py')
    subprocess.run([sys.executable, '-B', script, 'add', 'from cli', 'h'],
                   check=True)


def scenario_watch():
    return [names('before'), add_with_the_cli,
            until(lambda: len(window()._ssh_panel.list.get_children()) > 1),
            names('after')]


def update_to_a_fake_release():
    """What accepting an update does, with the download replaced."""
    from ssh_sidebar_lib import install
    from ssh_sidebar_lib.ui import update_ui
    from ssh_sidebar_lib.ui import sidebar
    plugins = os.path.dirname(__file__)
    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode='w:gz') as tar:
        for folder, _dirs, files in os.walk(plugins):
            for name in files:
                path = os.path.join(folder, name)
                relative = os.path.relpath(path, plugins)
                if relative.startswith('zz_') or name.endswith('.pyc'):
                    continue
                with open(path, encoding='utf-8') as handle:
                    text = handle.read()
                if relative == os.path.join('ssh_sidebar_lib', 'ui', 'sidebar.py'):
                    text = text.replace("tr('title')", "'UPDATED'", 1)
                if name == 'version.py':
                    text = "VERSION = '9.0.0'\nREPOSITORY = 'a/b'\n"
                data = text.encode()
                info = tarfile.TarInfo('repo-9.0.0/plugin/' + relative)
                info.size = len(data)
                tar.addfile(info, io.BytesIO(data))
    install.download = lambda tag: out.getvalue()
    report['old_panel'] = window()._ssh_panel
    update_ui.start_install(
        window(), 'v9.0.0', lambda: GLib.idle_add(sidebar._reload))


def installed():
    from ssh_sidebar_lib.version import VERSION
    report['version'] = VERSION


def scenario_update():
    return [
        lambda: window().split_axis(terminals()[0], False), note('before'),
        update_to_a_fake_release, until(reload_done), reloaded('updated'),
        installed,
    ]


def uninstall_after_confirming():
    from ssh_sidebar_lib.ui import sidebar
    Gtk.MessageDialog.run = lambda dialog: Gtk.ResponseType.OK
    report['pids'] = state()['pids']
    GLib.idle_add(sidebar._uninstall, window())


def after_uninstall():
    from terminatorlib.config import Config
    child = window().get_child()
    here = os.path.dirname(__file__)
    report['uninstalled'] = {
        'files': sorted(n for n in os.listdir(here) if n.startswith('ssh_')),
        'enabled': Config()['enabled_plugins'],
        'sidebar': bool(getattr(window(), '_ssh_paned', None)),
        'child': type(child).__name__,
        'parent_is_window': child.get_parent() is window(),
        'pids': [t.pid for t in terminals()],
    }


def scenario_uninstall():
    return [
        lambda: window().split_axis(terminals()[0], False),
        uninstall_after_confirming, until(lambda: not has_sidebar()),
        after_uninstall,
        lambda: terminals()[0].get_parent().split_axis(terminals()[0], True),
        note('split_after'),
    ]


def open_preferences():
    from gi.repository import Gtk
    from ssh_sidebar_lib.ui import transfer_ui
    transfer_ui.preferences(window())
    shown = [w for w in Gtk.Window.list_toplevels()
             if w.get_name() == 'prefswin' or (w.get_visible() and w
             is not window() and w.get_window_type() == Gtk.WindowType.TOPLEVEL)]
    report['preference_windows'] = len(shown)

    def walk(widget):
        yield widget
        if isinstance(widget, Gtk.Container):
            for child in widget.get_children():
                yield from walk(child)

    widgets = [w for top in shown for w in walk(top)]
    notebook = next(w for w in widgets if isinstance(w, Gtk.Notebook)
                    and any(isinstance(c, Gtk.TreeView) and c.get_mapped()
                            for c in walk(w)))
    tree = next(c for c in walk(notebook.get_nth_page(
        notebook.get_current_page())) if isinstance(c, Gtk.TreeView))
    model, row = tree.get_selection().get_selected()
    report['preferences'] = {
        'selected': model[row][0] if row else None,
        'our_options': any(
            isinstance(w, Gtk.CheckButton) and w.get_mapped()
            and w.get_label() == 'Open the sidebar when Terminator starts'
            for w in widgets)}
    for top in shown:
        top.destroy()


def scenario_preferences():
    return [None, open_preferences]


def scenario_startup():
    return [note('start')]


def files_panel():
    return window()._ssh_files


def show_files():
    window()._ssh_stack.set_visible_child_name('files')


def remember(name):
    return lambda: report.__setitem__(name, files_panel().folder)


def follow():
    files_panel().follow_button.set_active(True)


def type_cd():
    terminals()[-1].vte.feed_child(
        ("cd '%s'\n" % os.environ['DRIVER_FOLDER']).encode())


def split_the_connection():
    terminals()[-1].get_parent().split_axis(terminals()[-1], True)


def local_folder_of_the_split():
    report['split_folder'] = terminals()[-1].get_cwd()


def scenario_follow():
    there = os.environ['DRIVER_FOLDER']
    return [connect_to_server(), None, show_files,
            until(lambda: files_panel().folder), remember('start'),
            follow, type_cd, until(lambda: files_panel().folder == there),
            remember('followed'), split_the_connection, None, None,
            local_folder_of_the_split]


def finish():
    report.pop('old_panel', None)
    import terminatorlib
    report['library'] = terminatorlib.__file__
    with open(RESULT, 'w') as handle:
        json.dump(report, handle)
    Gtk.main_quit()


def later(milliseconds, steps, index):
    """Low priority: on a busy machine, after what Gtk still has to do."""
    GLib.timeout_add(milliseconds, run, steps, index,
                     priority=GLib.PRIORITY_LOW)


def run(steps, index=0):
    try:
        if index >= len(steps):
            finish()
            return False
        if steps[index] and steps[index]() is AGAIN:
            later(POLL_MS, steps, index)
            return False
    except Exception:
        report['error'] = traceback.format_exc()
        finish()
        return False
    later(STEP_MS, steps, index + 1)
    return False


class ZDriver(plugin.Plugin):
    capabilities = ['test']

    def __init__(self):
        global started
        plugin.Plugin.__init__(self)
        if not started and SCENARIO:
            started = True
            later(1500, [until(has_sidebar),
                         *globals()['scenario_' + SCENARIO]()], 0)
