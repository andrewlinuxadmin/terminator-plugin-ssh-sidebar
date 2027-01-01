"""Shell completion for ssh-sidebar-cli.py (no Gtk here).

The scripts are small: they ask "ssh-sidebar-cli.py __complete -- WORDS" for the
candidates, so that all shells offer the same and the names are current.
Each answer line is "value<TAB>description"; __files__ means file names.
"""

import argparse
import os
import shlex

SHELLS = ('bash', 'zsh', 'fish', 'nushell', 'powershell')
FILES = '__files__'
SSH_OPTIONS = (
    'AddKeysToAgent', 'AddressFamily', 'BindAddress', 'CertificateFile',
    'Ciphers', 'Compression', 'ConnectTimeout', 'ConnectionAttempts',
    'ControlMaster', 'ControlPath', 'ControlPersist', 'ForwardAgent',
    'ForwardX11', 'GSSAPIAuthentication', 'HostKeyAlgorithms', 'HostKeyAlias',
    'IdentitiesOnly', 'IdentityAgent', 'KexAlgorithms', 'LogLevel', 'MACs',
    'PasswordAuthentication', 'PreferredAuthentications', 'ProxyCommand',
    'ProxyJump', 'PubkeyAcceptedAlgorithms', 'PubkeyAuthentication',
    'RequestTTY', 'SendEnv', 'ServerAliveCountMax', 'ServerAliveInterval',
    'SetEnv', 'StrictHostKeyChecking', 'TCPKeepAlive', 'UserKnownHostsFile')


def _unquote(word):
    """What the shell would understand from a word still being typed."""
    for end in ('', '"', "'"):
        try:
            return ''.join(shlex.split(word + end))
        except ValueError:
            pass
    return word


def _takes_value(action):
    return action.nargs != 0


def _positionals(parser):
    return [a for a in parser._actions if not a.option_strings]


def _sessions(path):
    from ssh_sidebar_lib import store
    try:
        return [(s['name'], store.address(s)) for s in sorted(
            store.load(path), key=lambda s: s['name'].lower())]
    except OSError:
        return []


def _folders(path):
    from ssh_sidebar_lib import folders, store
    try:
        return [(f['name'], 'folder')
                for f in folders.load(path, store.load(path))]
    except OSError:
        return []


def _profiles(path):
    """The profile names of Terminator's configuration, read without Gtk."""
    found, inside = [], False
    try:
        with open(os.path.join(os.path.dirname(path), 'config'),
                  encoding='utf-8', errors='replace') as handle:
            for line in handle:
                text = line.strip()
                if text.startswith('[') and not text.startswith('[['):
                    inside = text == '[profiles]'
                elif inside and text.startswith('[[') \
                        and not text.startswith('[[['):
                    found.append((text.strip('[]'), 'profile'))
    except OSError:
        pass
    return found


def _trashed(path):
    from ssh_sidebar_lib import store, trash
    return [(e['session']['name'], store.address(e['session']))
            for e in trash.load(path)]


def _hosts():
    from ssh_sidebar_lib import sshconfig
    try:
        names = sshconfig.aliases(os.path.expanduser(sshconfig.DEFAULT))[0]
    except OSError:
        return []
    return [(name, 'from ~/.ssh/config') for name in names]


def _values(action, command, path):
    """Candidates for the value of an option or positional argument."""
    if isinstance(action, argparse._SubParsersAction):
        helps = {c.dest: c.help for c in action._choices_actions}
        return [(name, helps.get(name, '')) for name in action.choices]
    if action.choices:
        return [(choice, '') for choice in action.choices]
    dest = action.dest
    if dest in ('file', 'identity', 'input', 'output'):
        return FILES
    if dest == 'profile':
        return _profiles(path)
    if dest == 'folder':
        return _folders(path)
    if dest == 'trashed':
        return _trashed(path)
    if dest == 'options':
        return [(key + '=', 'ssh option') for key in SSH_OPTIONS]
    if dest in ('destination', 'jump'):
        return _hosts()
    if dest == 'session' or (dest == 'name' and command in (
            'show', 'connect', 'remove', 'duplicate')):
        return _sessions(path)
    return []


def candidates(words, parser, path):
    """For the last of the words; those before it give the context."""
    words = list(words) or ['']
    *before, current = [_unquote(w) for w in words]
    if current == '=':  # bash splits --option=value
        current, before = '', before + ['=']
    command, given, pending = None, 0, None
    for word in before:
        if word == '=':
            continue
        if pending is not None:
            if pending.dest == 'file':
                path = os.path.expanduser(word)
            pending = None
            continue
        options = {o: a for a in parser._actions for o in a.option_strings}
        if word.startswith('-') and len(word) > 1:
            name, equals, _value = word.partition('=')
            action = options.get(name)
            if action and _takes_value(action) and not equals:
                pending = action
            continue
        positionals = _positionals(parser)
        sub = positionals[given] if given < len(positionals) else None
        if isinstance(sub, argparse._SubParsersAction) and word in sub.choices:
            command = command or word
            parser, given = sub.choices[word], 0
        else:
            given += 1

    def option_list():
        return [(a.option_strings[-1], a.help or '')
                for a in parser._actions if a.option_strings]

    prefix = ''
    if pending is not None:
        found = _values(pending, command, path)
    elif current.startswith('--') and '=' in current:
        name, _, current = current.partition('=')
        action = next((a for a in parser._actions
                       if name in a.option_strings), None)
        prefix = name + '='
        found = _values(action, command, path) if action else []
    elif current.startswith('-'):
        found = option_list()
    else:
        positionals = _positionals(parser)
        found = (_values(positionals[given], command, path)
                 if given < len(positionals) else [])
        if not found and not current:  # nothing to suggest but the options
            found = option_list()
    if found == FILES:
        return FILES
    start = current.casefold()
    return [(prefix + value, text) for value, text in found
            if value.casefold().startswith(start)]


def answer(words, parser, path):
    found = candidates(words, parser, path)
    if found == FILES:
        print(FILES)
        return
    for value, text in found:
        # One line each, whatever a name in the file contains
        clean = [''.join(c if c.isprintable() else ' ' for c in part)
                 for part in (value, text or '')]
        print('\t'.join(clean))


BASH = r'''# bash completion of the SSH sidebar command line
_ssh_sidebar_complete() {
    local out value i cur prefix words=()
    COMPREPLY=()
    # bash splits at ":"; put the names together again
    for ((i = 1; i <= COMP_CWORD; i++)); do
        cur=${COMP_WORDS[i]}
        if ((${#words[@]})) && [[ $cur == : || ${COMP_WORDS[i-1]} == : ]]; then
            words[${#words[@]}-1]+=$cur
        else
            words+=("$cur")
        fi
    done
    cur=${words[${#words[@]}-1]}
    # Inside quotes the value goes as it is: readline closes them
    local quoted=
    if [[ $cur == [\"\']* ]]; then
        quoted=${cur:0:1}
        cur=${cur:1}
        words[${#words[@]}-1]=$cur
    fi
    prefix=
    [[ $cur == *:* && $COMP_WORDBREAKS == *:* ]] && prefix=${cur%"${cur##*:}"}
    out=$(@SCRIPT@ __complete -- "${words[@]}" 2>/dev/null) || return
    if [[ $out == __files__ ]]; then
        compopt -o default
        return
    fi
    while IFS=$'\t' read -r value _; do
        [[ -n $value ]] || continue
        [[ $value == *= ]] && compopt -o nospace
        if [[ $quoted ]]; then
            value=${value#"$prefix"}
            # A name must never run: "$(...)" acts inside double quotes
            if [[ $quoted == '"' ]]; then
                [[ $value == *!* ]] && continue  # history expansion
                local special='\$`"'
                local i escaped=
                for ((i = 0; i < ${#value}; i++)); do
                    [[ $special == *"${value:i:1}"* ]] && escaped+='\'
                    escaped+=${value:i:1}
                done
                value=$escaped
            else
                value=${value//\'/\'\\\'\'}
            fi
            COMPREPLY+=("$value")
        else
            value=$(printf '%q' "$value")
            COMPREPLY+=("${value#"$(printf '%q' "$prefix")"}")
        fi
    done <<< "$out"
}
# The paths too: bash does not always find the name inside a path typed with ~
complete -F _ssh_sidebar_complete ssh-sidebar-cli.py ssh-sidebar-cli @PATHS@
'''

ZSH = r'''#compdef ssh-sidebar-cli.py ssh-sidebar-cli
# zsh completion of the SSH sidebar command line
_ssh_sidebar() {
    local out line value text
    local -a described
    out=$(@SCRIPT@ __complete -- "${(@)words[2,CURRENT]}" 2>/dev/null) || return
    if [[ $out == __files__ ]]; then
        _files
        return
    fi
    for line in ${(f)out}; do
        value=${line%%$'\t'*}
        text=${line#*$'\t'}
        described+=("${value//:/\\:}:$text")
    done
    _describe 'ssh-sidebar' described
}
if [[ $funcstack[1] == _ssh_sidebar ]]; then
    _ssh_sidebar "$@"
else
    compdef _ssh_sidebar ssh-sidebar-cli.py ssh-sidebar-cli
fi
'''

FISH = r'''# fish completion of the SSH sidebar command line
function __ssh_sidebar_complete
    set -l words (commandline -opc)
    set -l current (commandline -ct)
    set -l out (@SCRIPT@ __complete -- $words[2..-1] "$current" 2>/dev/null)
    if test "$out" = __files__
        __fish_complete_path "$current"
    else
        printf '%s\n' $out
    end
end
for name in ssh-sidebar-cli.py ssh-sidebar-cli
    complete -c $name -f -a '(__ssh_sidebar_complete)'
end
'''

NUSHELL = r'''# nushell completion of the SSH sidebar command line
def "nu-complete ssh-sidebar-cli" [context: string] {
    let words = ($context | split row --regex '\s+' | skip 1)
    let out = (^@SCRIPT@ __complete -- ...$words | lines)
    if $out == ["__files__"] { return null }
    $out | each {|line|
        let parts = ($line | split row "\t")
        let value = ($parts | get 0)
        {
            value: (if ($value =~ '^[\w./:=@-]+$') { $value } else { $value | to nuon })
            description: ($parts | get --optional 1 | default "")
        }
    }
}

export extern "ssh-sidebar-cli.py" [...args: string@"nu-complete ssh-sidebar-cli"]
'''

POWERSHELL = r'''# PowerShell completion of the SSH sidebar command line
Register-ArgumentCompleter -Native -CommandName ssh-sidebar-cli.py, ssh-sidebar-cli -ScriptBlock {
    param($wordToComplete, $commandAst, $cursorPosition)
    $words = @($commandAst.CommandElements | Select-Object -Skip 1 | ForEach-Object { $_.ToString() })
    if ($wordToComplete -eq '') { $words += '' }
    & @SCRIPT@ __complete -- @words 2>$null | ForEach-Object {
        $value, $text = $_ -split "`t", 2
        if ($value -eq '__files__') { return }
        if (-not $text) { $text = $value }
        # PowerShell takes typographic quotes as quotes too
        $typed = if ($value -notmatch '^[\w./:=@-]+$') { "'" + [System.Management.Automation.Language.CodeGeneration]::EscapeSingleQuotedStringContent($value) + "'" } else { $value }
        [System.Management.Automation.CompletionResult]::new($typed, $value, 'ParameterValue', $text)
    }
}
'''


def script(shell, cli, home=None):
    """The completion script, calling the command line at the given path.

    For the Unix shells a path inside home is written relative to $HOME, so
    that a script saved for the whole system works for every user.
    """
    text = {'bash': BASH, 'zsh': ZSH, 'fish': FISH, 'nushell': NUSHELL,
            'powershell': POWERSHELL}[shell]
    if shell == 'nushell':
        return text.replace('@SCRIPT@', "r#'%s'#" % cli)
    if shell == 'powershell':
        return text.replace('@SCRIPT@', "'%s'" % cli.replace("'", "''"))
    paths = shlex.quote(cli)
    prefix = ''
    if home and home != '/' and cli.startswith(home + os.sep):
        prefix, cli = '"$HOME"', cli[len(home):]
        # the full path, and the one typed with ~ (quoted: kept as written)
        paths = '%s%s %s' % (prefix, shlex.quote(cli), shlex.quote('~' + cli))
    if shell == 'fish':
        quoted = "'%s'" % cli.replace('\\', '\\\\').replace("'", "\\'")
    else:
        quoted = shlex.quote(cli)
    return text.replace('@SCRIPT@', prefix + quoted).replace('@PATHS@', paths)
