"""The text widget of the internal editor.

GtkSourceView if it is there (4, else 3.0); else a Gtk.TextView with line
numbers, undo and auto indent of our own. Without it there is no highlighting,
current line, bracket matching or visible whitespace.
"""

import gi

from gi.repository import Gtk, Pango

GtkSource = None
for _version in ('4', '3.0'):
    try:
        gi.require_version('GtkSource', _version)
        from gi.repository import GtkSource
        break
    except (ValueError, ImportError):
        GtkSource = None

HIGHLIGHT_LIMIT = 1024 * 1024  # characters
DARK = ('oblivion', 'cobalt', 'Adwaita-dark', 'solarized-dark')
LIGHT = ('classic', 'Adwaita', 'tango', 'solarized-light')


def is_dark(widget):
    """Is the theme's text light?"""
    color = widget.get_style_context().get_color(Gtk.StateFlags.NORMAL)
    return color.red * 0.3 + color.green * 0.6 + color.blue * 0.1 > 0.5


class History:
    """Undo and redo for a plain Gtk.TextBuffer."""

    def __init__(self, buffer):
        self.buffer = buffer
        self.done, self.undone = [], []
        self.group = None
        self.replaying = False
        buffer.connect('begin-user-action', self._begin)
        buffer.connect('end-user-action', self._end)
        buffer.connect('insert-text', self._inserted)
        buffer.connect('delete-range', self._deleted)

    def _begin(self, _buffer):
        self.group = []

    def _end(self, _buffer):
        if self.group and not self.replaying:
            self.done.append(self.group)
            del self.undone[:]
        self.group = None

    def _add(self, change):
        if self.replaying or self.group is None:
            return  # what is loaded is not undone
        self.group.append(change)

    def _inserted(self, _buffer, at, text, _length):
        self._add((True, at.get_offset(), text))

    def _deleted(self, buffer, start, end):
        self._add((False, start.get_offset(),
                   buffer.get_text(start, end, True)))

    def _replay(self, source, target, undo):
        if not source:
            return
        group = source.pop()
        self.replaying = True
        for inserted, offset, text in (reversed(group) if undo else group):
            at = self.buffer.get_iter_at_offset(offset)
            if inserted != undo:
                self.buffer.insert(at, text)
            else:
                self.buffer.delete(
                    at, self.buffer.get_iter_at_offset(offset + len(text)))
            self.buffer.place_cursor(self.buffer.get_iter_at_offset(
                offset + (len(text) if inserted != undo else 0)))
        self.replaying = False
        target.append(group)

    def undo(self):
        self._replay(self.done, self.undone, True)

    def redo(self):
        self._replay(self.undone, self.done, False)


def _gutter(view):
    """Line numbers left of a plain Gtk.TextView."""
    def draw(widget, context):
        window = widget.get_window(Gtk.TextWindowType.LEFT)
        if not window or not Gtk.cairo_should_draw_window(context, window):
            return False
        buffer = widget.get_buffer()
        layout = widget.create_pango_layout(str(buffer.get_line_count()))
        width = layout.get_pixel_size()[0] + 10
        widget.set_border_window_size(Gtk.TextWindowType.LEFT, width)
        style = widget.get_style_context()
        context.save()
        Gtk.cairo_transform_to_window(context, widget, window)
        style.save()
        style.add_class('dim-label')
        shown = widget.get_visible_rect()
        at = widget.get_line_at_y(shown.y)[0]
        while True:
            y, _height = widget.get_line_yrange(at)
            if y > shown.y + shown.height:
                break
            layout.set_text(str(at.get_line() + 1), -1)
            top = widget.buffer_to_window_coords(
                Gtk.TextWindowType.LEFT, 0, y)[1]
            Gtk.render_layout(style, context,
                              width - 5 - layout.get_pixel_size()[0], top,
                              layout)
            if not at.forward_line():
                break
        style.restore()
        context.restore()
        return False

    view.set_border_window_size(Gtk.TextWindowType.LEFT, 30)
    view.connect_after('draw', draw)


def holds(text):
    """Does a text buffer give back exactly this text?"""
    buffer = Gtk.TextBuffer()
    buffer.set_text(text)
    return buffer.get_text(*buffer.get_bounds(), True) == text


class View:
    def __init__(self, text, name, source=True):
        self.source = GtkSource if source else None
        if self.source:
            self._source(text, name)
        else:
            self.widget = Gtk.TextView()
            self.buffer = self.widget.get_buffer()
            self.buffer.set_text(text)
            self.history = History(self.buffer)
            _gutter(self.widget)
        self.widget.set_monospace(True)
        self.widget.set_left_margin(4)
        self.buffer.place_cursor(self.buffer.get_start_iter())
        self.buffer.set_modified(False)
        self.tab_width, self.spaces = 4, True

    def _source(self, text, name):
        Source = self.source
        self.buffer = Source.Buffer()
        self.widget = Source.View.new_with_buffer(self.buffer)
        if len(text) <= HIGHLIGHT_LIMIT:
            manager = Source.LanguageManager.get_default()
            self.buffer.set_language(manager.guess_language(name, None))
        else:
            self.buffer.set_highlight_syntax(False)
        schemes = Source.StyleSchemeManager.get_default()
        for scheme in (DARK if is_dark(self.widget) else LIGHT):
            found = schemes.get_scheme(scheme)
            if found:
                self.buffer.set_style_scheme(found)
                break
        self.buffer.begin_not_undoable_action()
        self.buffer.set_text(text)
        self.buffer.end_not_undoable_action()
        self.history = self.buffer  # undo() and redo()
        self.widget.set_show_line_numbers(True)
        self.widget.set_highlight_current_line(True)
        self.widget.set_auto_indent(True)
        self.buffer.set_highlight_matching_brackets(True)

    def text(self):
        return self.buffer.get_text(*self.buffer.get_bounds(), True)

    def indentation(self, width, spaces):
        self.tab_width, self.spaces = width, spaces
        if self.source:
            self.widget.set_tab_width(width)
            self.widget.set_indent_width(-1)
            self.widget.set_insert_spaces_instead_of_tabs(spaces)
        else:
            layout = self.widget.create_pango_layout(' ' * width)
            tabs = Pango.TabArray.new(1, True)
            tabs.set_tab(0, Pango.TabAlign.LEFT, layout.get_pixel_size()[0])
            self.widget.set_tabs(tabs)

    def whitespace(self, shown):
        """False if this widget cannot show it."""
        if not self.source:
            return False
        Source = self.source
        if hasattr(self.widget, 'get_space_drawer'):
            drawer = self.widget.get_space_drawer()
            drawer.set_types_for_locations(
                Source.SpaceLocationFlags.ALL, Source.SpaceTypeFlags.SPACE
                | Source.SpaceTypeFlags.TAB | Source.SpaceTypeFlags.NBSP)
            drawer.set_enable_matrix(shown)
        else:
            self.widget.set_draw_spaces(
                Source.DrawSpacesFlags.ALL if shown else 0)
        return True
