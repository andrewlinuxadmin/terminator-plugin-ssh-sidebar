"""The About window."""

from gi.repository import Gtk

from ssh_sidebar_lib.ui import icons
from ssh_sidebar_lib.i18n import tr
from ssh_sidebar_lib.version import REPOSITORY, VERSION

AUTHOR = 'Andrew Carlos'
URL = 'https://github.com/' + REPOSITORY


def show(window=None):
    dialog = Gtk.AboutDialog(
        transient_for=window, program_name='Terminator SSH Sidebar',
        version=VERSION,
        comments=tr('about_comments') + '\n' + tr('about_ai'),
        copyright='Copyright 2026 ' + AUTHOR, authors=[AUTHOR],
        website=URL, website_label=URL,
        license_type=Gtk.License.GPL_3_0,  # version 3 or later
        logo=icons.logo())
    dialog.connect('response', lambda d, _response: d.destroy())
    dialog.show()
    return dialog
