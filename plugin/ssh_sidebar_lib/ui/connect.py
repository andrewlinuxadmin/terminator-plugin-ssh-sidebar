"""Open sessions in terminals."""

import os
import shlex

from gi.repository import GLib, Gtk

from terminatorlib.config import Config
from terminatorlib.terminator import Terminator
from terminatorlib.util import err, get_config_dir

from ssh_sidebar_lib import log
from ssh_sidebar_lib import busy, command, folders, link, recent
from ssh_sidebar_lib.ui.dialog import show_error
from ssh_sidebar_lib.i18n import tr


def data_file():
    return os.path.join(get_config_dir(), 'ssh_servers.json')


# Set by the panel: redraws the lists that show the last used sessions
on_connected = None

# Go to the end of the line and erase it: what was typed and not yet run must
# not run together with the connection
CLEAR = '\x05\x15'


def _record(session):
    recent.add(data_file(), session['id'])
    if on_connected:
        on_connected()


KEPT_LINKS = 5  # of each terminal: an inner connection may end first


def _prepare(session, new=False):
    """(what to note on the terminal, the line to type) for a connection."""
    noted = link.for_session(session, os.path.dirname(data_file()))
    channel = noted if noted and not noted.get('off') else None
    line = command.shell_line(session, data_file(), channel, new)
    return noted, line + '\n'


def links_of(terminal):
    """What was noted about its connections, the newest last."""
    found = getattr(terminal, '_ssh_links', None)
    return list(found) if isinstance(found, list) else []


def _note(terminal, noted):
    """Where the files panel finds the connections of this terminal."""
    links = links_of(terminal)
    if noted:
        links.append(noted)
    terminal._ssh_links = links[-KEPT_LINKS:]


def _runs_own_command(terminal):
    """Does the profile start something that is not a shell?"""
    config = getattr(terminal, 'config', None)
    try:
        if not config['use_custom_command']:
            return False
        words = shlex.split(config['custom_command'])
    except (KeyError, TypeError, ValueError):
        return False
    return bool(words) and os.path.basename(words[0]) not in busy.SHELLS


def _log_connect(mode, session, **values):
    """What kind of connection, never which."""
    log.write(
        'connect', mode=mode, password=session['has_password'],
        passphrase=session['has_passphrase'], jump=bool(session['jump']),
        x11=session['x11'] or '-', agent=session['agent'],
        tunnels=sum(bool(session[k]) for k in (
            'local_forwards', 'remote_forwards', 'dynamic_forwards')),
        options=','.join(o.partition('=')[0] for o in session['options']
                         if o.partition('=')[0].isalnum()) or '-',
        **values)


def confirm_unreliable(window, sessions):
    """False to give up connecting without what the folders may give."""
    if not any(s['folder'] for s in sessions) \
            or not folders.unreliable(data_file()):
        return True
    dialog = Gtk.MessageDialog(transient_for=window, modal=True,
                               message_type=Gtk.MessageType.WARNING,
                               text=tr('unreliable_question'))
    dialog.format_secondary_text(tr('unreliable_detail'))
    dialog.add_buttons(tr('cancel'), Gtk.ResponseType.CANCEL,
                       tr('connect_anyway'), Gtk.ResponseType.OK)
    dialog.set_default_response(Gtk.ResponseType.CANCEL)
    response = dialog.run()
    dialog.destroy()
    return response == Gtk.ResponseType.OK


def current_terminal(window):
    visible = list(window.get_visible_terminals())
    last = Terminator().last_focused_term
    return last if last in visible else visible[0]


def _type_when_ready(terminal, line):
    """Type the line once the new shell shows its prompt."""
    state = {}

    def send(*_args):
        if 'done' not in state:
            state['done'] = True
            terminal.vte.disconnect(state['signal'])
            GLib.source_remove(state['timer'])
            GLib.timeout_add(150, type_line)

    def type_line():
        if _runs_own_command(terminal):
            show_error(terminal.get_toplevel(), tr('custom_command_title'),
                       tr('custom_command_detail',
                          profile=terminal.get_profile()))
            return False
        terminal.vte.feed_child(line.encode())
        return False

    state['signal'] = terminal.vte.connect('contents-changed', send)
    state['timer'] = GLib.timeout_add(2000, send)


def _dress(terminal, session, source):
    """The session's name on the title bar, and its Terminator profile.

    A terminal split from one that got a session's profile does not keep it.
    """
    titlebar = getattr(terminal, 'titlebar', None)
    if titlebar:
        titlebar.set_custom_string(session['name'])
    profile = session['profile']
    if profile and profile in Config().list_profiles():
        before = getattr(source, '_ssh_before', None) or source.get_profile()
        terminal.force_set_profile(None, profile)
        terminal._ssh_before = before
    elif getattr(source, '_ssh_before', None):
        terminal.force_set_profile(None, source._ssh_before)


def _name_tab(window, name):
    notebook = window.get_child()
    if isinstance(notebook, Gtk.Notebook):
        page = notebook.get_nth_page(notebook.get_current_page())
        notebook.get_tab_label(page).set_custom_label(name)


def groups():
    """{group name: its terminals}, for the groups that have any."""
    found = {}
    for terminal in Terminator().terminals:
        if terminal.group:
            found.setdefault(terminal.group, []).append(terminal)
    return dict(sorted(found.items(), key=lambda item: item[0].lower()))


IDLE, ALL, NEW_TAB = 1, 2, 3


def _ask_busy(window, detail, buttons):
    dialog = Gtk.MessageDialog(transient_for=window, modal=True,
                               message_type=Gtk.MessageType.WARNING,
                               text=tr('busy_question'))
    dialog.format_secondary_text(detail)
    dialog.add_button(tr('cancel'), Gtk.ResponseType.CANCEL)
    for label, response in buttons:
        dialog.add_button(label, response)
    dialog.set_default_response(Gtk.ResponseType.CANCEL)
    response = dialog.run()
    dialog.destroy()
    return response


def connect_group(window, session, name):
    """Open the session in every terminal of the group."""
    if not confirm_unreliable(window, [session]):
        return
    effective = folders.effective(data_file(), session)
    command.shell_line(effective, data_file())  # ValueError before any typing
    terminals = groups().get(name, [])
    running = {t: busy.program(t) for t in terminals}
    programs = sorted({p for p in running.values() if p})
    if programs:
        answer = _ask_busy(window, tr(
            'busy_group', count=sum(bool(p) for p in running.values()),
            programs=', '.join(programs)),
            ((tr('busy_send_all'), ALL), (tr('busy_send_idle'), IDLE)))
        if answer == IDLE:
            terminals = [t for t in terminals if not running[t]]
        elif answer != ALL:
            return
    _log_connect('group', effective, terminals=len(terminals))
    # feed_child reaches only its own terminal, whatever is being broadcast
    for terminal in terminals:  # each one has its own connection
        noted, line = _prepare(effective)
        if not running[terminal]:
            _note(terminal, noted)
        terminal.vte.feed_child((CLEAR + line).encode())
    if terminals:
        _record(session)


def connect(window, session, mode, confirmed=False, terminal=None):
    """mode: 'tab', 'right' (side by side), 'below' or 'here'.

    Returns the terminal that was opened, if one was.
    """
    if not confirmed and not confirm_unreliable(window, [session]):
        return
    saved = session
    session = folders.effective(data_file(), session)
    noted, line = _prepare(session, new=mode != 'here')
    terminal = terminal or current_terminal(window)
    _log_connect(mode, session, busy=bool(busy.program(terminal)))
    if mode == 'here':
        program = busy.program(terminal)
        if program:  # the line would be typed into that program
            answer = _ask_busy(
                window, tr('busy_here', program=program),
                ((tr('busy_send_anyway'), ALL), (tr('menu_tab'), NEW_TAB)))
            if answer == NEW_TAB:
                connect(window, saved, 'tab', confirmed=True,
                        terminal=terminal)
            if answer != ALL:
                return
        else:  # typed into a program, it is not a connection of this terminal
            _note(terminal, noted)
        terminal.vte.feed_child((CLEAR + line).encode())
        terminal.grab_focus()
        _record(saved)
        return
    before = set(Terminator().terminals)
    if mode == 'tab':
        window.tab_new(terminal)
    else:
        terminal.get_parent().split_axis(terminal, mode == 'below')
    created = [t for t in Terminator().terminals if t not in before]
    if not created:
        err('SSHSidebar: could not open a new terminal')
        log.write('connect_failed', reason='no_new_terminal')
        return
    if mode == 'tab':
        _name_tab(window, session['name'])
    _dress(created[0], session, terminal)
    _note(created[0], noted)
    _type_when_ready(created[0], line)
    created[0].grab_focus()
    _record(saved)
    return created[0]


MANY = 8  # above this, ask before opening them all


def connect_many(window, sessions):
    """A new tab, split once for each further session."""
    for session in sessions:  # ValueError before any terminal is opened
        command.shell_line(folders.effective(data_file(), session),
                           data_file())
    if not confirm_unreliable(window, sessions):
        return
    first = connect(window, sessions[0], 'tab', confirmed=True)
    queue = [(first, False)] if first else []
    for session in sessions[1:]:
        if not queue:
            return
        target, below = queue.pop(0)
        before = set(Terminator().terminals)
        target.get_parent().split_axis(target, below)
        created = [t for t in Terminator().terminals if t not in before]
        if not created:
            err('SSHSidebar: could not split for more sessions')
            return
        saved = session
        session = folders.effective(data_file(), session)
        noted, line = _prepare(session, new=True)
        _dress(created[0], session, target)
        _note(created[0], noted)
        _type_when_ready(created[0], line)
        _record(saved)
        queue += [(target, not below), (created[0], not below)]
