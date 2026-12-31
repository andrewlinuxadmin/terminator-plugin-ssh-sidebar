"""Plugin loaded by test_integration.py inside a real Terminator.

It runs one scenario, writes what it saw to a JSON file and quits.
"""

import json
import os
import traceback

from gi.repository import GLib, Gtk, Vte

from terminatorlib import plugin
from terminatorlib.terminator import Terminator

AVAILABLE = ['ZDriver']
RESULT = os.environ.get('DRIVER_RESULT', '')
SCENARIO = os.environ.get('DRIVER_SCENARIO', '')
STEP_MS = 900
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


def connect(mode):
    def run():
        panel = window()._ssh_panel
        before = list(terminals())
        row = panel.list.get_children()[0]
        panel.list.select_row(row)
        panel._connect(row, mode)
        report['target_' + mode] = [
            t for t in terminals() if t not in before] or None

    def check():
        new = report.pop('target_' + mode)
        hits = [t for t in terminals()
                if 'Connection refused' in screen(t)]
        report['connect_' + mode] = {
            'terminals': len(terminals()),
            'new_terminal_ran_ssh': bool(new) and new[0] in hits,
            'terminals_that_ran_ssh': len(hits),
        }
    return [run, None, None, check]


def tab_labels():
    book = window().get_child()
    report['tab_labels'] = [
        book.get_tab_label(book.get_nth_page(i)).get_label()
        for i in range(book.get_n_pages())]


def reload():
    import ssh_sidebar
    report['old_panel'] = window()._ssh_panel
    GLib.idle_add(ssh_sidebar._reload)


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
        path = os.path.join(os.path.dirname(__file__), 'ssh_sidebar.py')
        with open(path) as handle:
            source = handle.read()
        with open(path, 'w') as handle:
            handle.write(source.replace(old, new, 1))
    return run


def close_dialogs():
    for top in Gtk.Window.list_toplevels():
        if isinstance(top, Gtk.MessageDialog) and top.get_visible():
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
        lambda: window().unzoom(), note('unzoom'),
        lambda: window().tab_new(terminals()[0]), note('tab'),
        registry('disable'), None, note('disabled'),
        registry('enable'), None, note('enabled'),
        close_last, note('closed_tab'),
    ]


def scenario_connect():
    return [*connect('here'), *connect('tab'), tab_labels,
            *connect('right'), *connect('below')]


def scenario_reload():
    return [
        lambda: window().split_axis(terminals()[0], False), note('before'),
        edit_plugin("tr('title')", "'RELOADED'"),
        reload, None, reloaded('reloaded'),
        edit_plugin('SIDEBAR_WIDTH = 220', 'SIDEBAR_WIDTH = ('),
        reload, None, close_dialogs, reloaded('broken'),
    ]


def hide_and_widen():
    paned = window()._ssh_paned
    paned.set_position(300)
    paned.get_child1().set_visible(False)


def layout_of_sidebar():
    paned = window()._ssh_paned
    report['hidden_reload'] = dict(state(), position=paned.get_position())


def scenario_hidden_reload():
    return [hide_and_widen, reload, None,
            lambda: report.pop('old_panel'), layout_of_sidebar]


def scenario_startup():
    return [note('start')]


def finish():
    report.pop('old_panel', None)
    with open(RESULT, 'w') as handle:
        json.dump(report, handle)
    Gtk.main_quit()


def run(steps, index=0):
    try:
        if index >= len(steps):
            finish()
            return False
        if steps[index]:
            steps[index]()
    except Exception:
        report['error'] = traceback.format_exc()
        finish()
        return False
    GLib.timeout_add(STEP_MS, run, steps, index + 1)
    return False


class ZDriver(plugin.Plugin):
    capabilities = ['test']

    def __init__(self):
        global started
        plugin.Plugin.__init__(self)
        if not started and SCENARIO:
            started = True
            GLib.timeout_add(1500, run, globals()['scenario_' + SCENARIO]())
