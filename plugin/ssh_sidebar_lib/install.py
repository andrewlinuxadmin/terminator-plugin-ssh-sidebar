"""Replace the installed plugin with a release from GitHub (no Gtk here).

When the installed plugin carries release_signers, only an archive signed by
one of those keys is accepted.

Only ssh_sidebar_lib/ and, if it changed, ssh_sidebar.py are installed. Nothing is
touched unless the whole download checks out, and the previous version is kept
in <config>/ssh_sidebar_backup.
"""

import filecmp
import io
import os
import re
import shutil
import subprocess
import tarfile
import tempfile
import urllib.error
import urllib.request

from ssh_sidebar_lib import update
from ssh_sidebar_lib.version import REPOSITORY, VERSION

ARCHIVE = 'https://github.com/%s/archive/refs/tags/%%s.tar.gz' % REPOSITORY
# Made and uploaded by tools/release.sh, with its .sig
SIGNED = ('https://github.com/%s/releases/download/%%s/ssh-sidebar-%%s.tar.gz'
          % REPOSITORY)
SIGNERS = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                       'release_signers')
# Who signs and for what, so that a signature made for something else is no good
IDENTITY, NAMESPACE = 'release', 'ssh-sidebar'
MAIN = 'ssh_sidebar.py'
LIB = 'ssh_sidebar_lib'
SOURCE = 'plugin'  # the folder of the repository that is installed
REQUIRED = (MAIN, LIB + '/__init__.py', LIB + '/version.py',
            LIB + '/ui/panel.py', LIB + '/ui/sidebar.py',
            *(LIB + '/' + name + '.py' for name in (
                'capture', 'fileops', 'link', 'names', 'pipes', 'private',
                'progress', 'remote', 'sftp', 'shellfs', 'ui/files_dialogs',
                'ui/files_edit', 'ui/files_jobs', 'ui/files_panel', 'ui/editor',
                'ui/editor_view', 'textfile', 'search', 'recovery')),
            LIB + '/translations/en.json',
            LIB + '/ui/icons/logo.svg')
EXECUTABLE = (LIB + '/askpass.py', LIB + '/ssh-sidebar-cli.py',
              LIB + '/report.sh')
MAX_BYTES = 10 * 1024 * 1024
BACKUP = 'ssh_sidebar_backup'


class UpdateError(Exception):
    pass


def plugins_folder():
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _get(url, timeout):
    request = urllib.request.Request(
        url, headers={'User-Agent': 'terminator-ssh-sidebar'})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        data = response.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise UpdateError('the download is too large')
    return data


def verify(data, signature, signers):
    """Refuse data whose signature is not of one of the signers."""
    with tempfile.NamedTemporaryFile() as handle:
        handle.write(signature)
        handle.flush()
        try:
            done = subprocess.run(
                ['ssh-keygen', '-Y', 'verify', '-f', signers, '-I', IDENTITY,
                 '-n', NAMESPACE, '-s', handle.name],
                input=data, capture_output=True, timeout=30)
        except (OSError, subprocess.SubprocessError) as ex:
            raise UpdateError('cannot check the signature: %s' % ex) from ex
    if done.returncode:
        raise UpdateError('the release signature does not match')


def download(tag, timeout=30):
    if not update.parse(tag):
        raise UpdateError('invalid version: %r' % tag)
    if not os.path.exists(SIGNERS):
        return _get(ARCHIVE % tag, timeout)
    url = SIGNED % (tag, tag)
    try:
        data, signature = _get(url, timeout), _get(url + '.sig', timeout)
    except urllib.error.HTTPError as ex:
        if ex.code == 404:
            raise UpdateError('this release is not signed') from ex
        raise
    verify(data, signature, SIGNERS)
    return data


def extract(data, folder):
    """Write the plugin's files found in the .tar.gz below folder."""
    total = 0
    with tarfile.open(fileobj=io.BytesIO(data), mode='r:gz') as archive:
        for member in archive:
            # GitHub puts everything inside a <repository>-<version>/ folder
            top, _, name = member.name.partition('/')[2].partition('/')
            parts = name.split('/')
            if top != SOURCE or (name != MAIN and parts[0] != LIB):
                continue
            if member.isdir():
                continue
            if not member.isfile() or any(p in ('', '.', '..') for p in parts):
                raise UpdateError('unexpected entry: ' + member.name)
            total += member.size
            if total > MAX_BYTES:
                raise UpdateError('the download is too large')
            path = os.path.join(folder, *parts)
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, 'wb') as handle:
                handle.write(archive.extractfile(member).read())
            os.chmod(path, 0o755 if name in EXECUTABLE else 0o644)


def make_executable(plugins):
    """Set the execute bit of the scripts meant to be run.

    An updater of an older version does not know scripts added or renamed
    later, and would leave them without it.
    """
    for name in EXECUTABLE:
        path = os.path.join(plugins, name)
        try:
            if not os.access(path, os.X_OK):
                os.chmod(path, 0o755)
        except OSError:
            pass  # missing or read-only: nothing to do


def check(folder, current=VERSION, tag=None):
    """Refuse an incomplete, broken or older download."""
    for name in REQUIRED:
        if not os.path.isfile(os.path.join(folder, name)):
            raise UpdateError('missing file: ' + name)
    for root, _folders, files in os.walk(folder):
        for name in files:
            if name.endswith('.py'):
                path = os.path.join(root, name)
                with open(path, 'rb') as handle:
                    compile(handle.read(), path, 'exec')
    with open(os.path.join(folder, LIB, 'version.py'),
              encoding='utf-8') as handle:
        found = re.search(r"^VERSION = '([\d.]+)'", handle.read(), re.M)
    if not found or not update.newer(found.group(1), current):
        raise UpdateError('the download is not a newer version')
    if tag and found.group(1) != tag.lstrip('v'):
        raise UpdateError('the download is not version ' + tag)


def _same_file(first, second):
    try:
        return filecmp.cmp(first, second, shallow=False)
    except OSError:
        return False


def replace(new, plugins):
    """Swap the installed files for the ones in new, undoing on failure.

    The main file rarely changes, so most updates only replace the library.
    """
    names = [LIB]
    if not _same_file(os.path.join(new, MAIN), os.path.join(plugins, MAIN)):
        names.append(MAIN)
    for name in names:
        if os.path.islink(os.path.join(plugins, name)):
            raise UpdateError(name + ' is a link; update its target instead')
    if os.path.exists(os.path.join(plugins, '.git')):
        raise UpdateError('this is a git checkout; use git pull')
    backup = os.path.join(os.path.dirname(plugins), BACKUP)
    shutil.rmtree(backup, ignore_errors=True)
    os.makedirs(backup)
    moved = []
    try:
        for name in names:
            target = os.path.join(plugins, name)
            os.rename(target, os.path.join(backup, name))
            moved.append(name)
            os.rename(os.path.join(new, name), target)
    except OSError:
        for name in moved:
            target = os.path.join(plugins, name)
            if os.path.isdir(target):
                shutil.rmtree(target)
            os.replace(os.path.join(backup, name), target)
        raise


def install(tag, plugins=None, current=VERSION):
    plugins = plugins or plugins_folder()
    data = download(tag)
    # Staged next to the plugins so that the swap is made of renames
    with tempfile.TemporaryDirectory(
            dir=os.path.dirname(plugins), prefix='.ssh_sidebar-') as staging:
        extract(data, staging)
        check(staging, current, tag)
        replace(staging, plugins)
