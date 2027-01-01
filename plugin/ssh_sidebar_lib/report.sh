#!/usr/bin/env bash
# Collects what is needed to report a problem with the SSH sidebar into one
# text file. Nothing is sent anywhere: read the file, then attach it to
# https://github.com/andrewlinuxadmin/terminator-plugin-ssh-sidebar/issues
#
#   bash report.sh [output file]
#
# It has no session names, hosts, users or passwords, only counts.
set -uo pipefail

LIB=$(dirname -- "$(readlink -f -- "${BASH_SOURCE[0]}")")
PLUGINS=$(dirname -- "$LIB")
CONFIG=${XDG_CONFIG_HOME:-$HOME/.config}/terminator

section() { printf '\n== %s ==\n' "$1"; }

version_of() { # name, command...
    local name=$1
    shift
    if command -v "$1" >/dev/null; then
        printf '%s: %s\n' "$name" "$(timeout 10 "$@" 2>&1 | head -n 1)"
    else
        printf '%s: not found\n' "$name"
    fi
}

system() {
    section System
    (. /etc/os-release 2>/dev/null && echo "Distribution: ${PRETTY_NAME:-?}")
    echo "Kernel: $(uname -rm)"
    echo "Session: ${XDG_SESSION_TYPE:-?} ${XDG_CURRENT_DESKTOP:-?}"
    echo "Locale: ${LC_ALL:-${LC_MESSAGES:-${LANG:-?}}}"
    echo "XDG_CONFIG_HOME: ${XDG_CONFIG_HOME:-not set}"
    version_of Terminator terminator --version
    version_of Python python3 --version
    version_of OpenSSH ssh -V
    printf 'GtkSourceView (editor): '
    timeout 10 python3 -c '
import gi
for version in ("4", "3.0"):
    try:
        gi.require_version("GtkSource", version)
        print(version)
        break
    except ValueError:
        pass
else:
    print("not available")
' 2>/dev/null || echo 'unknown'
    version_of Bash bash --version
    printf 'Gtk and VTE: '
    timeout 10 python3 -c '
import gi
gi.require_version("Gtk", "3.0")
gi.require_version("Vte", "2.91")
from gi.repository import Gtk, Vte
print("%d.%d.%d, %d.%d.%d" % (
    Gtk.get_major_version(), Gtk.get_minor_version(), Gtk.get_micro_version(),
    Vte.get_major_version(), Vte.get_minor_version(), Vte.get_micro_version()))
' 2>/dev/null || echo 'not available'
    printf 'Keyring service: '
    timeout 10 busctl --user status org.freedesktop.secrets 2>/dev/null |
        sed -n 's/^Comm=//p' | grep . || echo 'not running or unknown'
}

plugin() {
    section Plugin
    echo "Version: $(sed -n "s/^VERSION = '\(.*\)'/\1/p" "$LIB/version.py")"
    echo "Installed in: $LIB"
    [ -L "$LIB" ] && echo "The library is a link"
    [ -e "$PLUGINS/.git" ] && echo "The plugins folder is a git checkout"
    if grep -q '^ *enabled_plugins.*SSHSidebar' "$CONFIG/config" 2>/dev/null
    then
        echo "Enabled in Terminator: yes"
    else
        echo "Enabled in Terminator: no"
    fi
    [ -f "$PLUGINS/ssh_sidebar.py" ] && echo "ssh_sidebar.py: present" ||
        echo "ssh_sidebar.py: MISSING"
    timeout 30 python3 -B - "$LIB" <<'PY'
import os, sys
broken, count = [], 0
for root, _folders, files in os.walk(sys.argv[1]):
    for name in files:
        if name.endswith('.py'):
            count += 1
            try:
                with open(os.path.join(root, name), 'rb') as handle:
                    compile(handle.read(), name, 'exec')
            except (OSError, SyntaxError, ValueError):
                broken.append(name)
print('Python files: %d, broken: %s' % (count, ', '.join(broken) or 'none'))
PY
}

data() {
    section 'Configuration files'
    timeout 30 python3 -B - "$CONFIG" <<'PY'
import json, os, sys
folder = sys.argv[1]
names = ('ssh_servers.json', 'ssh_folders.json', 'ssh_trash.json',
         'ssh_recent.json', 'ssh_sidebar.json', 'ssh_sidebar_format.json')
for name in names:
    path = os.path.join(folder, name)
    if not os.path.exists(path):
        print('%s: absent' % name)
        continue
    info = os.stat(path)
    text = '%s: %d bytes, mode %o' % (name, info.st_size, info.st_mode & 0o777)
    if os.path.islink(path):
        text += ', link'
    try:
        with open(path, encoding='utf-8') as handle:
            data = json.load(handle)
    except Exception as ex:
        print('%s, NOT READABLE (%s)' % (text, type(ex).__name__))
        continue
    if name == 'ssh_servers.json':
        items = data.get('sessions', []) if isinstance(data, dict) else data
        items = [i for i in items if isinstance(i, dict)] \
            if isinstance(items, list) else []
        text += ', %d sessions' % len(items)
        for label, key in (('in folders', 'folder'), ('with password', 'has_password'),
                           ('with passphrase', 'has_passphrase'),
                           ('with jump host', 'jump'), ('with -o options', 'options'),
                           ('with other arguments', 'extra_args')):
            text += ', %d %s' % (sum(bool(i.get(key)) for i in items), label)
        text += ', %d with files panel off' % sum(
            i.get('sftp') == 'off' for i in items)
        text += ', %d following cd' % sum(
            i.get('follow') == 'on' for i in items)
    elif isinstance(data, list):
        text += ', %d entries' % len(data)
    print(text)
    if name == 'ssh_sidebar.json' and isinstance(data, dict):
        for key in sorted(data):
            if isinstance(data[key], (bool, int)) or key in (
                    'language', 'side', 'shortcut_toggle', 'shortcut_search'):
                print('    %s = %r' % (key, data[key]))
            elif key == 'edit_with' and data[key] in ('internal', 'external'):
                print('    edit_with = %r' % data[key])
            elif key == 'editor' and data[key]:  # never the path or command
                print('    external editor: %s' % (
                    'installed program'
                    if str(data[key]).startswith('desktop:')
                    else 'path or command'))
    if name == 'ssh_sidebar_format.json':
        print('    %s' % json.dumps(data)[:200])
broken = [n for n in os.listdir(folder) if '.broken-' in n] \
    if os.path.isdir(folder) else []
print('Copies of damaged files: %d' % len(broken))
PY
}

debug_log() {
    section 'Debug log (last 400 lines)'
    local log=$CONFIG/ssh_sidebar_debug.log
    if [ -f "$log" ]; then
        local old=()
        [ -f "$log.old" ] && old=("$log.old")
        cat "${old[@]}" "$log" | tail -n 400
    else
        echo 'empty: turn on "Debug mode" in Preferences > Plugins,'
        echo 'repeat what fails and run this script again'
    fi
}

# A last guard: whatever a program printed, no address or name gets through
redact() {
    timeout 30 python3 -B -c '
import json, os, re, socket, sys, getpass
folder, home = sys.argv[1], os.path.expanduser("~")
words = {getpass.getuser(), socket.gethostname()}
def collect(value, key=""):
    if isinstance(value, dict):
        for k, v in value.items():
            collect(v, k)
    elif isinstance(value, list):
        for v in value:
            collect(v, key)
    elif isinstance(value, str) and key in (
            "name", "host", "user", "folder", "jump", "identity"):
        words.add(value)
        words.update(re.split(r"[@/:,]", value))
for name in ("ssh_servers.json", "ssh_folders.json", "ssh_trash.json"):
    try:
        with open(os.path.join(folder, name), encoding="utf-8") as handle:
            collect(json.load(handle))
    except Exception:
        pass
text = sys.stdin.read().replace(home, "~")
for word in sorted(words, key=len, reverse=True):
    if len(word) > 2:
        text = re.sub(r"(?<![\w.-])%s(?![\w-])" % re.escape(word),
                      "<hidden>", text, flags=re.I)
text = re.sub(r"\b[\w.+-]+@[\w-]+(\.[\w-]+)+\b", "<hidden>", text)
text = re.sub(r"\b(\d{1,3}\.){3}\d{1,3}\b", "<hidden>", text)
sys.stdout.write(text)
' "$CONFIG"
}

main() {
    command -v python3 >/dev/null || { echo 'python3 is required' >&2; exit 1; }
    local out=${1:-$HOME/ssh-sidebar-report-$(date +%Y%m%d-%H%M%S).txt}
    umask 077
    # Random names beside the report: a fixed one could be a link put there
    local tmp done_
    tmp=$(mktemp "$(dirname -- "$out")/.ssh-sidebar-report.XXXXXX") \
        && done_=$(mktemp "$(dirname -- "$out")/.ssh-sidebar-report.XXXXXX") \
        || { echo "cannot write $out" >&2; exit 1; }
    {
        echo "SSH sidebar problem report, $(date -u +%Y-%m-%dT%H:%MZ)"
        echo 'Describe here what you did, what you expected and what happened:'
        echo
        system 2>&1
        plugin 2>&1
        data 2>&1
        # Only these two may carry text written by other programs
        debug_log 2>&1 | redact
    } >"$tmp"
    sed "s|$HOME|~|g" "$tmp" >"$done_" && mv -f -- "$done_" "$out" \
        || { echo "cannot write $out" >&2; rm -f "$tmp" "$done_"; exit 1; }
    rm -f "$tmp"
    echo "Report written to $out"
    echo 'Read it before attaching it to an issue. Nothing was sent.'
}

main "$@"
