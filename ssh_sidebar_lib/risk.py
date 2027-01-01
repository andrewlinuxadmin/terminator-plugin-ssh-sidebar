"""What in a session a file from someone else must not set unnoticed (no Gtk).

A list of the known harmless settings, not of the dangerous ones: ssh has many
names for the same thing and gains options. What is not known to be harmless is
shown to the user.

The functions take a session, or any part of one (folder settings).
"""

import re
import shlex

# -o options that neither run programs, nor write files, nor open this computer
SAFE = frozenset('''addkeystoagent addressfamily batchmode bindaddress
    bindinterface casignaturealgorithms
    certificatefile challengeresponseauthentication checkhostip
    ciphers clearallforwardings compression connectionattempts connecttimeout
    enableescapecommandline escapechar exitonforwardfailure fingerprinthash
    gssapiauthentication hashknownhosts hostbasedauthentication
    hostkeyalgorithms identitiesonly identityfile ipqos
    kbdinteractiveauthentication kexalgorithms loglevel macs
    numberofpasswordprompts passwordauthentication port
    preferredauthentications pubkeyacceptedalgorithms pubkeyacceptedkeytypes
    pubkeyauthentication rekeylimit requesttty requiredrsasize
    serveralivecountmax serveraliveinterval sessiontype setenv
    tcpkeepalive
    updatehostkeys user visualhostkey'''.split())
# What lets the server, or others, reach into this computer
EXPOSING = frozenset('''forwardagent forwardx11 forwardx11trusted
    remoteforward tunnel gssapidelegatecredentials gatewayports
    sendenv'''.split())
# ssh flags
_WITH_VALUE = 'BbcDEeFIiJLlmOoPpQRSWw'
_SAFE_FLAGS = '46aCfkNnqsTtVvxy'
_SAFE_VALUES = 'BbceilmpQW'
_EXPOSING_FLAGS = 'AXYKgRw'
# The only form of an -o option that can be told apart with certainty
PLAIN = re.compile(r'([A-Za-z][A-Za-z0-9]*)(?:\s*=\s*|\s+)(?![=\s])(\S.*)')
# A jump host goes to a shell in old versions of ssh
BAD_JUMP = re.compile(r'^-|[\s;&|<>()`$"\'*?{}\\]')

# What a host, a user or a HostName may not have: ssh hands them to the shell
# of the ProxyCommand the user may have (%h, %r)
BAD_HOST = re.compile(r'^-|[\s;&|<>()`$"\'*?{}\\]')
# A final "$" is literal to a shell (Windows machine accounts: "svc$")
BAD_USER = re.compile(r'^-|[;&|<>()`"\'*?{}]|\$(?!$)')

_SAFE, _EXPOSES, _RUNS = 0, 1, 2


def option_name(text):
    """The name an "-o" option sets; None if it is not written plainly."""
    found = PLAIN.fullmatch(text.strip())
    return found.group(1).lower() if found else None


def bad_names(session):
    """Does it have a host, user or HostName that a shell would interpret?"""
    hosts = [session.get('host') or '']
    users = [session.get('user') or '']
    parts = _extra(session) or []
    users += [v or '' for f, v in parts if f == 'l']
    options = list(session.get('options') or [])
    options += [v for f, v in parts if f == 'o']
    for option in options:
        found = PLAIN.fullmatch(option.strip())
        if found and found.group(1).lower() == 'hostname':
            hosts.append(found.group(2))
        if found and found.group(1).lower() == 'user':
            users.append(found.group(2))
    return (any(BAD_HOST.search(h) for h in hosts)
            or any(BAD_USER.search(u) for u in users))


def _local_only(spec):
    """Does this -L or -D specification listen on this computer only?"""
    words = spec.split()
    first = words[0] if words else ''
    if '/' in spec:
        return False
    parts = re.sub(r'\[[^\]]*\]', lambda m: m.group().replace(':', ';'),
                   first).split(':')
    bound = len(parts) in (2, 4)  # "bind:port" or "bind:port:host:hostport"
    return not bound or parts[0] in ('localhost', '127.0.0.1', '[;;1]')


def _local_socket(spec):
    """Does this -L listen on a socket file here? ssh creates it, and may
    delete what is in its place."""
    words = spec.split()
    first = words[0].split(':')[0] if words else ''
    return '/' in first


def _option_level(text):
    # ssh understands quotes and a leading "=": what is not plain is refused
    found = PLAIN.fullmatch(text.strip())
    if not found:
        return _RUNS
    name, value = found.group(1).lower(), found.group(2).strip()
    if name in SAFE:
        return _SAFE
    if name in EXPOSING:
        return _SAFE if value.lower() == 'no' else _EXPOSES
    if name == 'stricthostkeychecking':
        return _SAFE if value.lower() in ('yes', 'ask', 'accept-new') else _RUNS
    if name in ('canonicalizehostname', 'verifyhostkeydns'):
        return _SAFE if value.lower() == 'no' else _RUNS
    if name == 'localforward' and _local_socket(value):
        return _RUNS
    if name in ('localforward', 'dynamicforward'):
        return _SAFE if _local_only(value) else _EXPOSES
    if name == 'proxyjump':
        return _RUNS if BAD_JUMP.search(value) else _SAFE
    return _RUNS


def _level(flag, value):
    """What one part of the extra arguments does."""
    if flag is None:
        return _RUNS  # a stray word: ssh would take it as the destination
    if value is None:
        if flag in _EXPOSING_FLAGS:
            return _EXPOSES
        return _SAFE if flag in _SAFE_FLAGS else _RUNS
    if not value:
        return _RUNS  # ssh would take the next argument as the value
    if flag == 'o':
        return _option_level(value)
    if flag in _EXPOSING_FLAGS:
        return _EXPOSES
    if flag == 'L' and _local_socket(value):
        return _RUNS
    if flag in 'LD':
        return _SAFE if _local_only(value) else _EXPOSES
    if flag == 'J':
        return _RUNS if BAD_JUMP.search(value) else _SAFE
    return _SAFE if flag in _SAFE_VALUES else _RUNS


def parse(text):
    """[(flag, value)] of the extra arguments, read as ssh reads them.

    value is None for a flag that takes none; flag is None for a word that is
    not a flag. ValueError if the quotes do not close.
    """
    tokens = shlex.split(text)
    parts, index = [], 0
    while index < len(tokens):
        token = tokens[index]
        index += 1
        if len(token) < 2 or token[0] != '-' or token[1] == '-':
            parts.append((None, token))
            continue
        # Flags may be grouped: -4oProxyCommand=x
        for position, flag in enumerate(token[1:], 1):
            if flag not in _WITH_VALUE:
                parts.append((flag, None))
                continue
            value = token[position + 1:]
            if not value and index < len(tokens):
                value = tokens[index]
                index += 1
            parts.append((flag, value))
            break
    return parts


def _join(parts):
    tokens = []
    for flag, value in parts:
        if flag is not None:
            tokens.append('-' + flag)
        if value is not None:
            tokens.append(value)
    return shlex.join(tokens)


def _extra(session):
    """parse() of its extra arguments; None if they cannot be read."""
    try:
        return parse(session.get('extra_args') or '')
    except ValueError:
        return None


def flags(text):
    """[(flag, value)] of the flags that take a value, in the extra arguments."""
    return [(flag, value) for flag, value in _extra({'extra_args': text}) or []
            if flag is not None and value is not None]


def stray(text):
    """The words that are not flags: ssh would take one as the destination."""
    return [value for flag, value in _extra({'extra_args': text}) or []
            if flag is None]


def _show(flag, value):
    return value if flag is None else ' '.join(
        filter(None, ('-' + flag, value)))


def _of_level(session, level):
    listed = ['-o ' + o for o in session.get('options') or []
              if _option_level(o) == level]
    parts = _extra(session)
    if parts is None:
        return listed + ([session['extra_args']] if level == _RUNS else [])
    return listed + [_show(*p) for p in parts if _level(*p) == level]


def _without(session, level):
    """The session without what has that level in options and extras."""
    result = dict(session)
    if result.get('options'):
        result['options'] = [o for o in result['options']
                             if _option_level(o) != level]
    parts = _extra(session)
    if parts is None:
        if level == _RUNS:
            result['extra_args'] = ''
    else:
        kept = [p for p in parts if _level(*p) != level]
        if kept != parts:
            result['extra_args'] = _join(kept)
    return result


def found(session):
    """The parts that may run programs or are not known to be harmless."""
    listed = _of_level(session, _RUNS)
    listed += ['-L ' + s for s in (session.get('local_forwards') or '').split()
               if _local_socket(s)]
    if BAD_JUMP.search(session.get('jump') or ''):
        listed.append('-J ' + session['jump'])
    return listed


def removed(session):
    """The session without them."""
    if not found(session):
        return session
    result = _without(session, _RUNS)
    if result.get('local_forwards'):
        result['local_forwards'] = ' '.join(
            s for s in result['local_forwards'].split()
            if not _local_socket(s))
    if BAD_JUMP.search(result.get('jump') or ''):
        result['jump'] = ''
    return result


def exposed(session):
    """The parts that let the other side reach this computer."""
    parts = ['-' + session['x11']] if session.get('x11') else []
    parts += ['-A'] if session.get('agent') else []
    for key, flag in (('remote_forwards', '-R '), ('local_forwards', '-L '),
                      ('dynamic_forwards', '-D ')):
        specs = (session.get(key) or '').split()
        parts += [flag + s for s in specs
                  if key == 'remote_forwards' or not _local_only(s)]
    return parts + _of_level(session, _EXPOSES)


def unexposed(session):
    """The session without them."""
    if not exposed(session):
        return session
    result = _without(session, _EXPOSES)
    for key, value in (('x11', ''), ('agent', False), ('remote_forwards', '')):
        if key in result:
            result[key] = value
    for key in ('local_forwards', 'dynamic_forwards'):
        if result.get(key):
            result[key] = ' '.join(s for s in result[key].split()
                                   if _local_only(s))
    return result
