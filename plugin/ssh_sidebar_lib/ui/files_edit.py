"""Editing a file of the server with an editor of this computer.

The file is copied to a private folder under /tmp and opened (never run,
whatever its name). Each time it is saved it goes back to the server it came
from; the user is only asked if the file there changed meanwhile.
"""

import hashlib
import os
import re
import shlex
import shutil
import stat
import subprocess
import tempfile
import time

import gi

from gi.repository import Gio, GLib, Gtk

from terminatorlib.util import get_config_dir

from ssh_sidebar_lib import (
    fileops, link, log, names, pipes, settings, shellfs, textfile)
from ssh_sidebar_lib.ui import editor, files_dialogs, files_jobs, notify
from ssh_sidebar_lib.ui.dialog import show_error
from ssh_sidebar_lib.i18n import tr

try:
    gi.require_version('GioUnix', '2.0')
    from gi.repository import GioUnix
    DesktopAppInfo = GioUnix.DesktopAppInfo
except (ValueError, ImportError):  # older GLib
    DesktopAppInfo = Gio.DesktopAppInfo

# In the preference "editor": an installed program, by its desktop entry
DESKTOP = 'desktop:'
MAX_SIZE = 10 * 1024 * 1024
SEND, FETCH = 1, 2
KEPT_DAYS = 7  # of copies left with unsent changes
PREFIX = 'ssh-sidebar-edit-'
PART_BYTES, PARTS = 64, 8  # of the folders of a copy


class Refused(OSError):
    pass


def _read_remote(channel, path):
    """The contents, never more than MAX_SIZE whatever the server says."""
    data = bytearray()

    def write(chunk):
        data.extend(chunk)
        if len(data) > MAX_SIZE:
            raise Refused(tr('files_edit_large'))

    channel.read(path, write)
    return bytes(data)


def _read_local(path):
    descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(descriptor, 'rb') as handle:
        data = handle.read(MAX_SIZE + 1)
    if len(data) > MAX_SIZE:
        raise Refused(tr('files_edit_large'))
    return data


def _text(data):
    """For the differences only."""
    try:
        return textfile.decode(data or b'')[0]
    except (textfile.Binary, UnicodeError):
        return ''


def _digest(data):
    return hashlib.sha256(data).digest()


def _part(text):
    """A folder name made from text of the server."""
    text = ''.join(c if c.isprintable() and c not in '/\\' else '_'
                   for c in text)
    text = text.encode()[:PART_BYTES].decode('utf-8', 'ignore').strip()
    return '_' if text in ('', '.', '..') else text


def copy_folder(top, server, path):
    """Folders under "top" that say where a copy came from, for an editor
    that shows more than the name. Each is private."""
    parts = [p for p in path.split('/')[:-1] if p]
    if len(parts) > PARTS:
        parts = parts[:2] + ['...'] + parts[3 - PARTS:]
    folder = top
    for part in [server or 'server'] + parts:
        folder = os.path.join(folder, _part(part))
        os.mkdir(folder, 0o700)
    return folder


def _newest(folder):
    """When anything in a folder of copies last changed."""
    found = os.lstat(folder).st_mtime
    for where, folders, files in os.walk(folder):
        for name in folders + files:
            found = max(found, os.lstat(os.path.join(where, name)).st_mtime)
    return found


def _words(command):
    """The program and its arguments. The whole text may be a path with
    spaces; ValueError for a quote that is not closed."""
    whole = os.path.expanduser(command.strip())
    if os.path.isabs(whole) and os.path.isfile(whole):
        return [whole]
    words = shlex.split(command)
    if not words:
        raise ValueError('nothing to run')
    return [os.path.expanduser(words[0])] + words[1:]


# The file may only be a whole argument, or the value of an option: anywhere
# else, as in sh -c "vim %f", its name from the server could be run as code
PLACEHOLDER = re.compile(r'(--?[A-Za-z0-9][\w-]*=)?%f')


def _misplaced(args):
    """Is there a %f where the name of the file could be run?"""
    for before, arg in zip([None] + args, args):
        if '%f' in arg and (before is None or before == '-c'
                            or not PLACEHOLDER.fullmatch(arg)):
            return True
    return False


def editor_command(command, path):
    """The arguments of the command of the preferences, without any shell."""
    args = _words(command)
    if _misplaced(args):
        raise Refused(tr('editor_bad_placeholder'))
    if any('%f' in a for a in args):
        return [a.replace('%f', path) for a in args]
    return args + [path]


def app_of(value):
    """The installed program a "desktop:" value names, or None."""
    try:
        return DesktopAppInfo.new(value[len(DESKTOP):])
    except TypeError:  # PyGObject, for an entry that is not there
        return None


def installed_editors():
    """(value, name, icon) of the programs that open plain text."""
    found = {}
    for app in Gio.AppInfo.get_all_for_type('text/plain'):
        if app.get_id() and app.should_show():
            found[DESKTOP + app.get_id()] = (app.get_display_name(),
                                             app.get_icon())
    return sorted(((value, name, icon)
                   for value, (name, icon) in found.items()),
                  key=lambda each: (each[1].casefold(), each[0]))


def problem_of(value):
    """Why the preference cannot be run, in words; '' if it can."""
    value = value.strip()
    if not value:
        return ''
    if value.startswith(DESKTOP):
        return '' if app_of(value) else tr(
            'editor_missing_app', name=value[len(DESKTOP):])
    try:
        args = _words(value)
    except ValueError:
        return tr('editor_bad_command')
    if _misplaced(args):
        return tr('editor_bad_placeholder')
    program = args[0]
    if os.sep not in program:
        return '' if shutil.which(program) else tr(
            'editor_not_found', path=program)
    # A relative path would depend on where Terminator was started
    if not os.path.isabs(program) or not os.path.exists(program):
        return tr('editor_not_found', path=program)
    if not os.path.isfile(program) or not os.access(program, os.X_OK):
        return tr('editor_not_executable', path=program)
    return ''


def open_editor(path, command='', ended=None):
    """The editor of the preferences, else the one of plain text, whatever the
    file claims to be. ended(status) is called if the command fails."""
    command = command.strip()
    problem = problem_of(command)
    if problem:
        raise Refused(problem)
    if command.startswith(DESKTOP):
        # Gio fills in the placeholders of the entry, without any shell
        app_of(command).launch([Gio.File.new_for_path(path)], None)
        return
    if command:
        process = subprocess.Popen(
            editor_command(command, path), stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            start_new_session=True)

        def exited(pid, status):
            process.returncode = status  # reaped here, not by Popen
            if status and ended:
                ended(status)

        GLib.child_watch_add(GLib.PRIORITY_DEFAULT, process.pid, exited)
        return
    app = Gio.AppInfo.get_default_for_type('text/plain', False)
    if app is None:
        raise Refused(tr('files_edit_no_editor'))
    app.launch([Gio.File.new_for_path(path)], None)


def clean_old(days=KEPT_DAYS):
    """Remove copies left by earlier runs, a week after their last change."""
    try:
        with os.scandir(tempfile.gettempdir()) as found:
            for entry in found:
                if not entry.name.startswith(PREFIX):
                    continue
                info = entry.stat(follow_symlinks=False)
                if stat.S_ISDIR(info.st_mode) and info.st_uid == os.getuid() \
                        and _newest(entry.path) < time.time() - days * 86400:
                    shutil.rmtree(entry.path, ignore_errors=True)
    except OSError as ex:
        log.error('files_edit_clean', ex)


class Edits:
    """The files being edited, of one window."""

    def __init__(self, window):
        self.window = window
        self.files = []
        self.timer = None
        self.asking = False
        self.on_sent = None  # called with the remote path after an upload
        self.seen = None  # seen(connection): is the sidebar being looked at?
        window.connect('destroy', lambda _window: self.close())
        clean_old()

    def edit(self, connection, path, failed):
        """Fetch the file and open it; failed(error) if that did not work."""
        identity = link.identity(connection)
        for found in self.files:
            if found['path'] == path and (
                    found['link'] == connection or identity
                    and link.identity(found['link']) == identity):
                found['link'] = connection  # the older one may have ended
                try:
                    self._launch(found['local'])
                except Exception as ex:
                    failed(ex)
                return
        name = path.rsplit('/', 1)[-1]
        if not names.safe(name):
            failed(Refused(tr('files_unsafe_name')))
            return

        def read(channel):
            target = channel.target(path)
            entry = channel.stat(target)
            return (_read_remote(channel, target),
                    entry.mode if entry else 0, target)

        def fetched(value, error):
            if error is None:
                try:
                    self._open(connection, path, name, *value)
                except Exception as ex:
                    error = ex
            if error is not None and not pipes.cancelled(error):
                failed(error)

        files_jobs.of(self.window).quick(connection, read, fetched)

    def _open(self, connection, path, name, data, mode, target):
        if b'\0' in data:
            raise Refused(tr('files_edit_binary'))
        folder = tempfile.mkdtemp(prefix=PREFIX)  # mode 0700
        try:
            local = os.path.join(copy_folder(
                folder, connection.get('address'), path), name)
        except OSError:  # too long for this system: the name is enough
            local = os.path.join(folder, name)
        descriptor = os.open(local, os.O_WRONLY | os.O_CREAT | os.O_EXCL,
                             0o600)
        with os.fdopen(descriptor, 'wb') as handle:
            handle.write(data)
        found = {'link': connection, 'path': path, 'local': local,
                 'target': target,
                 'mode': mode & 0o777,
                 'folder': folder, 'sent': _digest(data),
                 'server': _digest(data), 'seen': _digest(data),
                 'stamp': self._stamp(local)}
        self.files.append(found)
        if not self.timer:
            self.timer = GLib.timeout_add(1000, self.check)
        self._launch(local)

    def _launch(self, local):
        def ended(status):
            show_error(self.window, tr('files_failed'), tr(
                'files_edit_failed_editor', status=status, path=local))

        command = settings.load(get_config_dir())['editor']
        open_editor(local, command, ended)

    def unsent(self):
        """Is there a saved change that the server does not have?"""
        for found in self.files:
            try:
                if _digest(_read_local(found['local'])) != found['sent']:
                    return True
            except OSError:
                return True
        return False

    @staticmethod
    def _stamp(path):
        try:
            found = os.lstat(path)
        except OSError:
            return None
        return found.st_mtime_ns, found.st_size, found.st_ino

    def check(self):
        """Look for saved changes. Called by a timer."""
        if self.asking:
            return True
        for found in list(self.files):
            stamp = self._stamp(found['local'])
            if stamp is None or stamp == found['stamp']:
                continue  # an editor may replace the file: wait for it
            # Half written files are not sent: wait until it rests for a look
            if stamp != found.get('pending'):
                found['pending'] = stamp
                continue
            found['stamp'] = stamp
            try:
                data = _read_local(found['local'])
            except Refused:  # grown beyond what is sent
                show_error(self.window, tr('files_failed'), tr(
                    'files_edit_too_big', path=found['local']))
                continue
            except OSError as ex:
                log.error('files_edit', ex)
                continue
            if _digest(data) == found['seen']:
                continue
            found['seen'] = _digest(data)
            if found['seen'] == found['server']:
                found['sent'] = found['seen']
                continue
            self.asking = True  # until it is answered and sent
            try:
                self.send(found, data)
            except BaseException:
                self.asking = False
                raise
            break
        return True

    def send(self, found, data):
        """Send a saved change; ask first if the server's file changed."""
        shown = names.shown(found['path'])
        found['link'] = files_jobs.live(found['link'])
        jobs = files_jobs.of(self.window)

        def current(channel):
            target = channel.target(found['path'])
            if channel.stat(target, follow=False) is None:
                return target, None
            return target, _read_remote(channel, target)

        def upload(channel, job, uncopied):
            position = [0]
            job.total_bytes, job.total_files = len(data), 1
            job.file(names.shown(found['path'].rsplit('/', 1)[-1]))

            def read(count):
                chunk = data[position[0]:position[0] + count]
                position[0] += len(chunk)
                return chunk

            channel.replace(found['target'], read, job.add, found['mode'],
                            uncopied)

        def failed(error):
            self.asking = False
            found['seen'] = None  # saving the same again tries again
            if not pipes.cancelled(error):
                log.error('files_edit', error)
            show_error(self.window, tr('files_failed'), tr(
                'files_edit_kept', error=names.shown(str(error)),
                path=found['local']))

        def start(uncopied=False):
            job = fileops.Job()
            jobs.quick(found['link'],
                       lambda channel: upload(channel, job, uncopied), sent,
                       save=True)

        def sent(_value, error):
            if isinstance(error, shellfs.NoBackup) and error.ask:
                if files_dialogs.write_uncopied(self.window, shown):
                    start(True)
                else:
                    self.asking = False
                    found['seen'] = None
                return
            if error is not None:
                failed(error)
                return
            self.asking = False
            found['server'] = found['sent'] = _digest(data)
            log.write('files', op='edit_send', result='ok')
            if not (self.seen and self.seen(found['link'])):
                server = found['link'].get('address') or ''
                notify.send(tr('ed_saved'), ': '.join(filter(None, (
                    names.shown(server), shown))))
            if self.on_sent:
                through = found['target'] != found['path']
                self.on_sent(found['path'] + (
                    ' → ' + found['target'] if through else ''))

        def compared(value, error):
            if error is not None:
                failed(error)
                return
            target, there = value
            if target != found['target']:  # never followed elsewhere unasked
                if files_dialogs.ask(
                        self.window, tr('files_edit_changed'), tr(
                            'ed_link_moved',
                            old=names.shown(found['target']),
                            new=names.shown(target)),
                        ((tr('replace'), SEND),)) != SEND:
                    self.asking = False
                    found['seen'] = None
                    return
                found['target'] = target
            if there == data:  # it has exactly this text already
                sent(None, None)
                return
            if there is None or _digest(there) != found['server']:
                detail = tr('files_edit_changed_detail', path=shown)
                if there is not None and b'\0' in there:
                    detail += '\n\n' + tr('files_edit_binary')
                server = found['link'].get('address')
                if server:
                    detail += '\n\n' + tr('files_on_server',
                                           server=names.shown(server))
                answer = editor.show_diff(
                    self.window, tr('files_edit_changed'), detail,
                    editor.differences(_text(there), _text(data),
                                       tr('diff_server'), tr('diff_yours')),
                    ((tr('files_edit_get'), FETCH),) * (there is not None)
                    + ((tr('replace'), SEND),), SEND)
                if answer != SEND:
                    self.asking = False
                    found['seen'] = None
                    if answer == FETCH:
                        self._open_server_copy(found, there)
                    return
            start()

        jobs.quick(found['link'], current, compared, save=True)

    def _open_server_copy(self, found, data):
        """The server's version beside the copy being edited, which stays."""
        folder, name = os.path.split(found['local'])
        path = os.path.join(folder, 'server-' + name[-200:])
        try:
            if os.path.lexists(path):
                os.unlink(path)
            descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL,
                                 0o600)
            with os.fdopen(descriptor, 'wb') as handle:
                handle.write(data)
            self._launch(path)
        except Exception as ex:
            log.error('files_edit', ex)
            show_error(self.window, tr('files_failed'), str(ex))

    def close(self):
        """Remove the copies that the server has; changed ones are left."""
        if self.timer:
            GLib.source_remove(self.timer)
            self.timer = None
        for found in self.files:
            try:
                unchanged = _digest(_read_local(found['local'])) \
                    == found['sent']
            except OSError:
                unchanged = False
            if unchanged:
                shutil.rmtree(found['folder'], ignore_errors=True)
        del self.files[:]


def of(window):
    if not getattr(window, '_ssh_edits', None):
        window._ssh_edits = Edits(window)
    return window._ssh_edits
