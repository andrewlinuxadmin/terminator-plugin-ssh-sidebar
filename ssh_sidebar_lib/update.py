"""Look for a newer release on GitHub (no Gtk here).

Only asks which release is the latest; nothing is downloaded or installed.
"""

import json
import re
import urllib.error
import urllib.parse
import urllib.request

from ssh_sidebar_lib.version import REPOSITORY, VERSION

API = 'https://api.github.com/repos/%s/releases/latest' % REPOSITORY


def parse(tag):
    """'v1.2.3' -> (1, 2, 3); None if it is not a version number."""
    match = re.fullmatch(r'v?(\d{1,9}(?:\.\d{1,9}){0,3})', tag or '')
    if not match:
        return None
    numbers = [int(n) for n in match.group(1).split('.')]
    return tuple(numbers + [0] * (4 - len(numbers)))


def latest_tag(timeout=10):
    """Tag of the latest release, or None if there is no release yet."""
    request = urllib.request.Request(API, headers={
        'Accept': 'application/vnd.github+json',
        'User-Agent': 'terminator-ssh-sidebar'})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            data = json.loads(response.read(1 << 20))
    except urllib.error.HTTPError as ex:
        if ex.code == 404:
            return None
        raise
    tag = data.get('tag_name') if isinstance(data, dict) else None
    if not isinstance(tag, str) or not parse(tag):
        raise ValueError('unexpected answer from GitHub')
    return tag


def newer(tag, current=VERSION):
    return bool(tag) and parse(tag) > parse(current)


def release_url(tag):
    return 'https://github.com/%s/releases/tag/%s' % (
        REPOSITORY, urllib.parse.quote(tag, safe=''))
