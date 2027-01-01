#!/usr/bin/env bash
# Installs or updates the Terminator SSH sidebar plugin for the current user,
# from the latest release:
#
#   curl -fsSL https://raw.githubusercontent.com/andrewlinuxadmin/terminator-plugin-ssh-sidebar/refs/heads/main/install.sh | bash
set -euo pipefail

REPOSITORY=andrewlinuxadmin/terminator-plugin-ssh-sidebar

fail() {
    echo "error: $*" >&2
    exit 1
}

# Everything runs from a function, so a truncated download executes nothing
latest_release() {
    local api=${SSH_SIDEBAR_API:-https://api.github.com/repos/$REPOSITORY/releases/latest}
    # Only a version number is accepted: it becomes part of the address
    curl -fsSL --proto =https,file "$api" | python3 -c '
import json, re, sys
tag = json.load(sys.stdin).get("tag_name", "")
if not re.fullmatch(r"v?[0-9]+(\.[0-9]+)*", tag):
    sys.exit("no usable release found")
print(tag)'
}

main() {
    local url=${SSH_SIDEBAR_ARCHIVE:-} tag
    local config=${XDG_CONFIG_HOME:-$HOME/.config}/terminator
    local plugins=$config/plugins backup=$config/ssh_sidebar_backup
    local command name source

    for command in curl tar python3; do
        command -v "$command" >/dev/null || fail "$command is required"
    done
    if [ -e "$plugins/.git" ]; then
        fail "$plugins is a git checkout; use git pull"
    fi
    for name in ssh_sidebar.py ssh_sidebar_lib; do
        if [ -L "$plugins/$name" ]; then
            fail "$plugins/$name is a link; update its target instead"
        fi
    done

    if [ -z "$url" ]; then
        tag=$(latest_release) || fail "could not find the latest release"
        url=https://github.com/$REPOSITORY/archive/refs/tags/$tag.tar.gz
    fi

    temporary=$(mktemp -d)
    trap 'rm -rf "$temporary"' EXIT
    echo "Downloading $url"
    curl -fsSL --proto =https,file "$url" -o "$temporary/plugin.tar.gz" || fail "download failed"
    mkdir "$temporary/source"
    tar -xzf "$temporary/plugin.tar.gz" -C "$temporary/source" \
        --strip-components=1 || fail "invalid archive"
    source=$temporary/source/plugin
    [ -f "$source/ssh_sidebar.py" ] && [ -f "$source/ssh_sidebar_lib/ui/sidebar.py" ] ||
        fail "the archive does not contain the plugin"

    mkdir -p "$plugins"
    # Copied aside first: a failure (full disk) leaves what is installed alone
    staging=$plugins/.ssh_sidebar_new
    rm -rf "$staging"
    mkdir -p "$staging" || fail "cannot write to $plugins"
    cp -R "$source/ssh_sidebar_lib" "$source/ssh_sidebar.py" "$staging/" ||
        { rm -rf "$staging"; fail "could not copy the plugin"; }
    chmod +x "$staging/ssh_sidebar_lib/askpass.py" "$staging/ssh_sidebar_lib/ssh-sidebar-cli.py" \
        "$staging/ssh_sidebar_lib/report.sh"
    saved=
    if [ -d "$plugins/ssh_sidebar_lib" ]; then
        saved=1
        rm -rf "$backup"
        mkdir -p "$backup"
        if [ -f "$plugins/ssh_sidebar.py" ]; then
            cp -p "$plugins/ssh_sidebar.py" "$backup/"
        fi
        mv "$plugins/ssh_sidebar_lib" "$backup/"
        echo "Previous version kept in $backup"
    fi
    mv "$staging/ssh_sidebar_lib" "$plugins/" &&
        mv "$staging/ssh_sidebar.py" "$plugins/" || {
        rm -rf "$plugins/ssh_sidebar_lib"
        [ -n "$saved" ] && cp -Rp "$backup/ssh_sidebar_lib" "$plugins/"
        rm -rf "$staging"
        [ -n "$saved" ] &&
            fail "could not install; the previous version was put back"
        fail "could not install"
    }
    rmdir "$staging"

    echo "Installed in $plugins"
    command -v terminator >/dev/null || echo "Note: Terminator was not found."
    echo "Restart Terminator and, on a first install, enable SSHSidebar in"
    echo "Preferences > Plugins."
}

main "$@"
