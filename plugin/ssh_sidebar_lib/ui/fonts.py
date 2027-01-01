"""Font size of the sidebar."""

from gi.repository import Gtk

NAME_SCALE = 0.9  # of session and folder names, as in the sidebar's stylesheet


def css(size):
    """The stylesheet for a size in points; empty keeps the system's."""
    if not size:
        return b''
    # <small> texts stay proportionally smaller
    # Names stay smaller than titles: the screen's later provider would
    # otherwise hide the rule of the sidebar's stylesheet
    return (b'.ssh-sidebar, .ssh-sidebar label, .ssh-sidebar entry '
            b'{ font-size: %dpt; } '
            b'.ssh-sidebar label.ssh-name { font-size: %.1fpt; }'
            % (size, size * NAME_SCALE))


def apply(screen, size):
    # Kept on the screen so that a reload of the plugin reuses it
    provider = getattr(screen, '_ssh_font', None)
    if provider is None:
        provider = screen._ssh_font = Gtk.CssProvider()
        Gtk.StyleContext.add_provider_for_screen(
            screen, provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
    provider.load_from_data(css(size))
