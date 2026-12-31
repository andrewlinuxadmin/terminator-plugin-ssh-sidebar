"""Font size of the sidebar."""

from gi.repository import Gtk


def css(size):
    """The stylesheet for a size in points; empty keeps the system's."""
    if not size:
        return b''
    # <small> texts stay proportionally smaller
    return (b'.ssh-sidebar, .ssh-sidebar label, .ssh-sidebar entry '
            b'{ font-size: %dpt; }' % size)


def apply(screen, size):
    # Kept on the screen so that a reload of the plugin reuses it
    provider = getattr(screen, '_ssh_font', None)
    if provider is None:
        provider = screen._ssh_font = Gtk.CssProvider()
        Gtk.StyleContext.add_provider_for_screen(
            screen, provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
    provider.load_from_data(css(size))
