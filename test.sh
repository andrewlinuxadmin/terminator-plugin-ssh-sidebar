#!/usr/bin/env bash
# Run the tests against a Terminator release kept apart from the system one.
# The arguments are those of ssh_sidebar_lib/tests/with_terminator.py:
#
#   ./test.sh              latest release
#   ./test.sh 2.1.4        that release
#   ./test.sh --x11        force X11 under Wayland (X.org is detected)
#   ./test.sh --list       number the tests
#   ./test.sh --test 41    only that test
#   ./test.sh --terminator-latest     only say which is the newest release
#   ./test.sh --help       the other options
exec "$(dirname -- "$(readlink -f -- "${BASH_SOURCE[0]}")")/ssh_sidebar_lib/tests/with_terminator.py" "$@"
