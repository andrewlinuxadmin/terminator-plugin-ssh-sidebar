"""What the internal editor does with text, without any widget.

A file goes back as it was found: same encoding, byte order mark and line
ending. Mixed line endings are left in the text as they are.
"""

import codecs
import collections
import difflib
import re

# encoding: Python's; bom: bytes written first; newline: 'lf', 'crlf', 'cr' or
# 'mixed' (the text then holds them as they are)
Format = collections.namedtuple('Format', 'encoding bom newline')

ENCODINGS = ('utf-8', 'utf-16-le', 'utf-16-be', 'latin-1', 'cp1252')
NEWLINES = {'lf': '\n', 'crlf': '\r\n', 'cr': '\r'}
MAX_LINE = 20000     # longer lines freeze a Gtk text view
MAX_DIFF = 20000     # lines; comparing more takes too long
MAX_LINES = 500000   # more make the editor crawl
# What changes the order the text is read in, or does not show at all
HIDDEN = re.compile('[\u061c\u115f\u1160\u180e\u200b-\u200f\u202a-\u202e'
                    '\u2060-\u2064\u2066-\u2069\u2800\u3164\ufeff\uffa0]')
_BOMS = ((codecs.BOM_UTF8, 'utf-8'), (codecs.BOM_UTF16_LE, 'utf-16-le'),
         (codecs.BOM_UTF16_BE, 'utf-16-be'))
# The line comment by the ending of the name; "#" when in doubt
COMMENTS = {
    '//': ('c', 'h', 'cpp', 'hpp', 'cc', 'java', 'js', 'ts', 'go', 'rs',
           'php', 'swift', 'kt', 'scss'),
    '--': ('sql', 'lua', 'hs'),
    ';': ('ini', 'asm', 'el', 'lisp'),
    '%': ('tex',),
}


class Binary(ValueError):
    """Not a text file."""


def decode(data, encoding=None):
    """(text, Format). encoding: read it as this one, whatever it looks like.

    UnicodeError if it cannot be read as that one.
    """
    bom = b''
    for mark, found in _BOMS:
        if data.startswith(mark) and encoding in (None, found):
            bom, encoding, data = mark, found, data[len(mark):]
            break
    if b'\0' in data and not (encoding or '').startswith('utf-16'):
        raise Binary('binary file')
    if encoding is None:
        try:
            data.decode('utf-8')
            encoding = 'utf-8'
        except UnicodeError:
            encoding = 'latin-1'  # every byte is a character: nothing is lost
    text = data.decode(encoding)
    if '\0' in text:  # Gtk would cut the text there, and a save the file
        raise Binary('binary file')
    crlf = text.count('\r\n')
    kinds = {'crlf': crlf, 'lf': text.count('\n') - crlf,
             'cr': text.count('\r') - crlf}
    used = [name for name, count in kinds.items() if count]
    newline = used[0] if len(used) == 1 else ('mixed' if used else 'lf')
    if newline in ('crlf', 'cr'):
        text = text.replace(NEWLINES[newline], '\n')
    return text, Format(encoding, bom, newline)


def encode(text, form):
    """UnicodeError if the encoding lacks a character of the text."""
    if form.newline in ('crlf', 'cr'):
        text = text.replace('\n', NEWLINES[form.newline])
    return form.bom + text.encode(form.encoding)


def hidden(text):
    """The codes of the characters that may disguise the text, or ''."""
    return ', '.join('U+%04X' % ord(c) for c in sorted(set(HIDDEN.findall(text))))


def longest_line(text):
    return max(map(len, text.split('\n')))


def uses_tabs(text):
    """How the file is indented, or None if it is not."""
    tabs = len(re.findall(r'^\t', text, re.M))
    spaces = len(re.findall(r'^  ', text, re.M))
    return None if tabs == spaces == 0 else tabs > spaces


def trim(text):
    # Line by line: an expression takes forever on a long run of spaces
    return '\n'.join(
        line[:-1].rstrip(' \t') + '\r' if line.endswith('\r')
        else line.rstrip(' \t') for line in text.split('\n'))


def diff(old, new, old_name, new_name):
    """Unified diff, or None if the texts are too long to compare."""
    first, second = old.split('\n'), new.split('\n')
    if max(len(first), len(second)) > MAX_DIFF:
        return None
    return '\n'.join(difflib.unified_diff(first, second, old_name, new_name,
                                          lineterm=''))


def comment_mark(name):
    ending = name.rsplit('.', 1)[-1].lower()
    return next((mark for mark, endings in COMMENTS.items()
                 if ending in endings), '#')


def toggle_comment(lines, mark):
    filled = [line for line in lines if line.strip()]
    if filled and all(line.lstrip().startswith(mark) for line in filled):
        return [re.sub(r'^(\s*)%s ?' % re.escape(mark), r'\1', line)
                for line in lines]
    depth = min((len(x) - len(x.lstrip()) for x in filled), default=0)
    return [line[:depth] + mark + ' ' + line[depth:] if line.strip() else line
            for line in lines]


def indent(lines, unit):
    return [unit + line if line else line for line in lines]


def unindent(lines, width):
    return [re.sub(r'^(\t| {1,%d})' % width, '', line) for line in lines]
