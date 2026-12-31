#!/usr/bin/env bash
# Installs or updates the Terminator SSH sidebar plugin for the current user:
#
#   curl -fsSL https://raw.githubusercontent.com/andrewlinuxadmin/terminator-plugin-ssh-sidebar/refs/heads/main/install.sh | bash
set -euo pipefail

REPOSITORY=andrewlinuxadmin/terminator-plugin-ssh-sidebar

fail() {
    echo "error: $*" >&2
    exit 1
}

# Everything runs from a function, so a truncated download executes nothing
main() {
    local url=${SSH_SIDEBAR_ARCHIVE:-https://github.com/$REPOSITORY/archive/refs/heads/main.tar.gz}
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

    temporary=$(mktemp -d)
    trap 'rm -rf "$temporary"' EXIT
    echo "Downloading $url"
    curl -fsSL "$url" -o "$temporary/plugin.tar.gz" || fail "download failed"
    mkdir "$temporary/source"
    tar -xzf "$temporary/plugin.tar.gz" -C "$temporary/source" \
        --strip-components=1 || fail "invalid archive"
    source=$temporary/source
    [ -f "$source/ssh_sidebar.py" ] && [ -f "$source/ssh_sidebar_lib/sidebar.py" ] ||
        fail "the archive does not contain the plugin"

    mkdir -p "$plugins"
    if [ -d "$plugins/ssh_sidebar_lib" ]; then
        rm -rf "$backup"
        mkdir -p "$backup"
        if [ -f "$plugins/ssh_sidebar.py" ]; then
            cp -p "$plugins/ssh_sidebar.py" "$backup/"
        fi
        mv "$plugins/ssh_sidebar_lib" "$backup/"
        echo "Previous version kept in $backup"
    fi
    cp -R "$source/ssh_sidebar_lib" "$plugins/"
    cp "$source/ssh_sidebar.py" "$plugins/"
    chmod +x "$plugins/ssh_sidebar_lib/askpass.py" "$plugins/ssh_sidebar_lib/ssh-sidebar-cli.py"

    echo "Installed in $plugins"
    command -v terminator >/dev/null || echo "Note: Terminator was not found."
    echo "Restart Terminator and, on a first install, enable SSHSidebar in"
    echo "Preferences > Plugins."
}

main "$@"
