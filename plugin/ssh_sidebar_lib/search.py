"""Find and replace of the internal editor (no Gtk here).

A regular expression can take practically forever, and Python cannot stop one,
so those run in a process of their own (this file) that is killed after a while.
"""

import json
import re
import subprocess
import sys

TIMEOUT = 2.0  # seconds
LIMIT = 10000  # matches listed


class TooSlow(Exception):
    pass


def _run(text, query, regex, case, word, replacement, limit, empty=False):
    """[(start, end, new text or None)]"""
    pattern = query if regex else re.escape(query)
    if word:
        pattern = r'(?<!\w)(?:%s)(?!\w)' % pattern
    found = []
    for match in re.finditer(pattern, text,
                             re.M if case else re.M | re.I):
        if match.start() == match.end() and not empty:
            continue  # nothing to show
        new = replacement
        if replacement is not None and regex:
            new = match.expand(replacement)
        found.append((match.start(), match.end(), new))
        if limit and len(found) >= limit:
            break
    return found


def find(text, query, regex=False, case=False, word=False, replacement=None,
         limit=LIMIT, timeout=TIMEOUT, empty=False):
    """Where the query is, and what would go there. Offsets are in characters.

    ValueError for an invalid regular expression or replacement; TooSlow.
    """
    if not query:
        return []
    if not regex:
        return _run(text, query, regex, case, word, replacement, limit)
    request = json.dumps([text, query, regex, case, word, replacement, limit,
                          empty])
    try:
        done = subprocess.run(
            [sys.executable, '-I', __file__], input=request, text=True,
            capture_output=True, timeout=timeout, check=True)
        answer = json.loads(done.stdout)
    except subprocess.TimeoutExpired:
        raise TooSlow() from None
    except (OSError, subprocess.SubprocessError) as ex:
        raise ValueError(str(ex)) from None
    if 'error' in answer:
        raise ValueError(answer['error'])
    return [tuple(match) for match in answer['found']]


if __name__ == '__main__':
    try:
        result = {'found': _run(*json.load(sys.stdin))}
    except (re.error, IndexError, KeyError, RecursionError,
            MemoryError) as ex:
        result = {'error': str(ex)}
    json.dump(result, sys.stdout)
