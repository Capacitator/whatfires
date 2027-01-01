"""A small reader for shell commands, which finds downloads that are run at once.

It reads the text once from left to right, so a long or strange command cannot make it slow.
"""
from __future__ import annotations

import json
import re
from bisect import bisect_left

_TOKEN = re.compile(r"""\\(?s:.)|'[^']*'?|"|[$<>]\(|`|[()\n;]|\|[|&]?|&&|&>>?|\d*(?:<<<|<<-?|[<>]&|>[>|]|<>|[<>])|&|[^\S\n]+|[^\\'"$<>`()|&;\s\d]+|\d+|[$\\]""")
_QUOTED = re.compile(r"""\\(?s:.)|"|\$\(|`|[^\\"$`]+|[$\\]""")

_INTERPRETER = re.compile(r"(?P<shell>(?:ba|z|da|k|a)?sh)|(?P<program>python[\d.]*|node|perl|ruby|php[\d.]*)|(?P<windows>powershell|pwsh)(?:\.exe)?|iex|invoke-expression", re.I)
_DOWNLOADS = ("curl", "wget", "iwr", "irm", "invoke-webrequest", "invoke-restmethod")
# iex ((New-Object System.Net.WebClient).DownloadString('https://...'))
_POWERSHELL = re.compile(r"\b(?:iex|invoke-expression)\b[^|;\n]{0,300}?\b(?:downloadstring|iwr|irm|invoke-webrequest|invoke-restmethod)\b|"
                         r"\bdownloadstring\b[^|;\n]{0,300}\|\s{0,20}(?:iex|invoke-expression)\b", re.I)
_SETS = re.compile(r"\w+\+?=")
_KEYWORDS = {"then", "do", "else", "elif", "if", "while", "until", "!", "time"}
# programs that start another one, and how many words of their own come before it
_WRAPPERS = {"sudo": 0, "env": 0, "exec": 0, "nohup": 0, "command": 0, "nice": 0, "stdbuf": 0, "doas": 0, "busybox": 0,
             "timeout": 1, "gosu": 1, "su-exec": 1, "chroot": 1}
_TAKES_VALUE = {"sudo": ("-u", "-g", "-h", "-p", "--user", "--group"), "doas": ("-u",), "env": ("-u", "-C"), "exec": ("-a",), "nice": ("-n",),
                "timeout": ("-s", "-k"), "stdbuf": ("-i", "-o", "-e"),
                "python": ("-W", "-X"), "node": ("-r", "--require", "--import"), "perl": ("-I",), "ruby": ("-I", "-r", "-C"), "php": ("-d", "-c", "-z"),
                "shell": ("-o", "+o", "-O", "+O", "--rcfile", "--init-file")}

# What a program on the command line has in it when it can run the text that it reads, and not only look at it.
# (?-i: because "function" and "Function" are not the same in JavaScript.
_RUNS_ANY = (r"(?-i:(?<![\w.$])(?:exec|eval|execfile)\b|\b(?:global|globalThis|window|builtins)\.\W?\w{0,9}|\$\(\s{0,9}cat\b|\$\(<|`\s{0,9}cat\b|"
             r"(?:\brequire|\bimport|\bload|\bdo|\bsource|\binclude|\brequire_once|\brun_path)\b\s{0,9}\(?\s{0,9}\\?['\"]?(?:/dev|/proc|php:)|")
RUNS_INPUT = {
    "python": _RUNS_ANY + r"(?<![\w.])compile\s{0,9}\(|__\w|\bimportlib\b|\brunpy\b|\bgetattr\b|\binteract\b|\bos\.(?:system|popen|exec|spawn|posix)|\bfrom\s+os\b|\bsubprocess\b|\bpty\b)",
    "node": _RUNS_ANY + r"(?<!\w)Function\s{0,9}\(|\bconstructor\b|child_process|\bvm\b['\"]|\brunIn\w|\b_compile\b|\.eval\b|\brepl\b)",
    "other": _RUNS_ANY + r"`|%x|\bqx\b|\bsystem\s{0,9}[('\"$@]|\bspawn\b|\bpopen\b|\bpassthru\b|\bshell_exec\b|\bproc_open\b|\bassert\b|\binstance_eval\b|\bsend\b|/e[a-z]{0,5}\s{0,9}['\"]?$)",
}
_RUNS_INPUT = {name: re.compile(rx) for name, rx in RUNS_INPUT.items()}


def _name_of(program):
    return re.sub(r"[\d.]+$", "", program)


class _Word:
    __slots__ = ("text", "download", "kind", "inner", "body")

    def __init__(self, kind=""):
        self.text, self.download, self.kind = [], False, kind  # kind: "" or the redirection in front of it
        self.inner, self.body = (), ""  # the pipelines of the brackets that it begins with, the lines of a heredoc


class _Frame:
    """What is between a pair of brackets, or the whole text."""
    __slots__ = ("close", "quoted", "word", "words", "pipeline", "pipelines", "redirect", "math")

    def __init__(self, close, math=False):
        self.math = math  # $((1<<2)) is no heredoc
        self.close, self.quoted, self.word, self.words, self.pipeline, self.pipelines, self.redirect = close, False, None, [], [], [], ""

    def add(self, text, inner=None):
        """More of the current word. `inner`: the brackets that this part of it was made from."""
        if self.word is None:
            self.word, self.redirect = _Word(self.redirect), ""
        if inner is not None and not self.word.text:
            self.word.download, self.word.inner = _prints_download(inner.pipelines), inner.pipelines
        if text:
            self.word.text.append(text)

    def end_word(self):
        if self.word is not None:
            self.word.text = "".join(self.word.text)
            self.words.append(self.word)
            self.word = None

    def end_command(self):
        self.end_word()
        self.redirect = ""
        if self.words:
            self.pipeline.append(self.words)
            self.words = []

    def end_pipeline(self):
        self.end_command()
        if self.pipeline:
            self.pipelines.append(self.pipeline)
            self.pipeline = []


def _pipelines(text):
    """All pipelines in a text: lists of commands, which are lists of words. Those inside brackets come before the one around them.

    In the text of a word, "\0" stands for what a command in it prints, and "\1" for a file with that, as in <(curl x)."""
    text = text.replace("\0", "").replace("\1", "")
    frames, done, heredocs, pos = [_Frame("")], [], [], 0
    in_backticks, lines = 0, None

    def close():
        nonlocal in_backticks
        inner = frames.pop()
        in_backticks -= inner.close == "`"
        inner.quoted = False
        inner.end_pipeline()
        done.extend(inner.pipelines)
        return inner

    while pos < len(text):
        f = frames[-1]
        m = (_QUOTED if f.quoted else _TOKEN).match(text, pos)
        tok, pos = m.group(), m.end()
        if tok in ("$(", "<(", ">(") or tok == "`" and f.close != "`":
            frames.append(_Frame("`" if tok == "`" else ")" + tok[0]))
            in_backticks += tok == "`"
        elif tok == "`" or tok == ")" and f.close[:1] == ")":
            mark = {")<": "\1", ")>": ""}.get(f.close, "\0")
            inner = close()
            if inner.close == ")":  # ( a; b ) is a command of its own
                frames[-1].add("(", inner)
                frames[-1].end_word()
            else:
                frames[-1].add(mark, inner)
        elif tok == '"':
            f.quoted = not f.quoted
            f.add("")
        elif tok[0] == "\\":
            if tok not in ("\\\n", "\\"):
                f.add(tok[1:] if not f.quoted or tok[1] in '"\\$`' else tok)
        elif f.quoted:
            f.add(tok)
        elif tok[0] == "'":
            f.add(tok[1:-1] if len(tok) > 1 and tok[-1] == "'" else tok[1:])
        elif tok == "(":
            if f.word is None:
                frames.append(_Frame(")", f.math or text[max(0, pos - 2):pos] == "(("))
        elif tok == "\n":
            if not (f.pipeline and not f.words and f.word is None):  # a pipe at the end of a line goes on in the next one
                f.end_pipeline()
            for word in heredocs:  # their lines are text and no commands
                if lines is None:
                    lines, at = {}, 0
                    for line in text.split("\n"):
                        lines.setdefault(line, []).append(at)
                        lines.setdefault(("-", line.lstrip("\t")), []).append(at)
                        at += len(line) + 1
                name = word.text if isinstance(word.text, str) else "".join(word.text)
                ends = lines.get(("-", name) if word.kind == "<<-" else name, ())
                n = bisect_left(ends, pos)
                if n < len(ends):  # without an end, do not hide what follows
                    word.body, pos = text[pos:ends[n]], ends[n] + len(text[ends[n]:].split("\n", 1)[0] if word.kind == "<<-" else name)
            heredocs.clear()
        elif tok in (";", "&", "&&", "||", ")"):
            f.end_pipeline()
        elif tok in ("|", "|&"):
            f.end_command()
        elif tok[-1] in "<>" or tok[-2:] in ("<&", ">&", "<-") or tok in (">|", "&>>"):
            f.end_word()
            f.redirect = "" if f.math else tok.lstrip("0123456789")
        elif tok.isspace():
            f.end_word()
        elif tok[0] == "#" and f.word is None:
            end = text.find("\n", pos)
            pos = len(text) if end < 0 else end
            if in_backticks:  # `# a note between the packages`
                end = text.find("`", m.start(), pos)
                pos = pos if end < 0 else end
        elif tok == "{" and f.word is None and not f.words and text[pos:pos + 1].isspace():
            frames.append(_Frame("}"))
        elif tok == "}" and f.word is None and not f.words and f.close == "}":
            inner = close()
            frames[-1].add("(", inner)
            frames[-1].end_word()
        else:
            f.add(tok)
            if f.word.kind in ("<<", "<<-") and (not heredocs or heredocs[-1] is not f.word):
                heredocs.append(f.word)
            continue
        # a delimiter in quotes: <<'EOF'
        if f.word is not None and f.word.kind in ("<<", "<<-") and (not heredocs or heredocs[-1] is not f.word):
            heredocs.append(f.word)
    while len(frames) > 1:
        inner = close()
        frames[-1].add("(" if inner.close in (")", "}") else "\0", inner)
    close()
    return done


def _skip_options(words, i, takes_value):
    while i < len(words) and words[i].text[:1] in "-+" and len(words[i].text) > 1:
        opt = words[i].text
        # -u app, and -Hu app
        i += 2 if opt in takes_value or opt[1:].isalpha() and "-" + opt[-1] in takes_value else 1
    return i


def _program(command):
    """(name, arguments, redirections) of a command, without what stands in front of it: A=1, then, sudo -u root."""
    words, redirections, i = [w for w in command if not w.kind], [w for w in command if w.kind], 0
    while i < len(words):
        name = words[i].text.rsplit("/", 1)[-1]
        if name in _KEYWORDS or _SETS.match(words[i].text):
            i += 1
        elif name == "command" and i + 1 < len(words) and words[i + 1].text in ("-v", "-V"):
            return name, words[i + 1:], redirections  # only asks where a program is
        elif name in _WRAPPERS:
            i = _skip_options(words, i + 1, _TAKES_VALUE.get(name, ())) + _WRAPPERS[name]
        else:
            return name.lower(), words[i + 1:], redirections
    return "", [], redirections


def _prints_download(pipelines):
    """Is what these commands print a download, or made from one?"""
    return any(_starts_download(command) for pipeline in pipelines for command in pipeline)


def _starts_download(command):
    return command[0].text == "(" and command[0].download or _program(command)[0] in _DOWNLOADS


def _is_download(word):
    return word.text[:1] in ("\0", "\1") and word.download


def _prints_input(word):
    """"$(cat)": the text that comes in, used as a program."""
    return word.text[:1] == "\0" and any(_program(pipeline[0])[0] == "cat" and not [a for a in _program(pipeline[0])[1] if a.text not in ("-", "/dev/stdin")]
                                         for pipeline in word.inner)


def _is_code(word, piped, depth):
    """Is this word, which a shell runs as a command, a download or a command that runs one?"""
    return _is_download(word) or piped and _prints_input(word) or depth < 3 and runs_download(word.text, depth + 1)


def _runs(name, args, redirections, piped, depth):
    """Does this command run a download? `piped`: it gets one from the command before it."""
    if name in ("eval", "source", "."):
        return any(_is_download(w) or piped and _prints_input(w) for w in args[:1]) or \
            name == "eval" and depth < 3 and runs_download(" ".join(w.text for w in args), depth + 1)
    if name in ("su", "runuser"):
        code = next((args[i + 1] for i, w in enumerate(args[:-1]) if w.text == "--command" or re.fullmatch(r"-[a-z]*c", w.text)), None)
        return _is_code(code, piped, depth) if code else piped and not any(w.text[:1] not in "-" for w in args[1:])
    kind = _INTERPRETER.fullmatch(name)
    if not kind:
        return False
    piped = any(_is_download(w) for w in redirections if w.kind in ("<", "<<<")) or piped and not any(w.kind[:1] == "<" for w in redirections)
    group = kind.lastgroup

    def reads_input():
        return piped or group == "shell" and depth < 3 and any(w.body and runs_download(w.body, depth + 1) for w in redirections)

    if group == "windows":
        i = next((i for i, w in enumerate(args) if re.fullmatch(r"[-/]c(?:o(?:m(?:m(?:a(?:nd?)?)?)?)?)?", w.text, re.I)), None)
        if i is None:
            return piped and (not args or args[-1].text == "-")
        return depth < 3 and runs_download(" ".join(w.text for w in args[i + 1:]), depth + 1)
    program = _name_of(name)
    options = _TAKES_VALUE.get(group if group == "shell" else program, ())
    has_code = {"python": r"-[a-zA-Z]*[cm]", "php": r"-[a-zA-Z]*[rBRE]"}.get(program, r"-[a-zA-Z0-9]*[eEp]")
    i, from_input = 0, False
    while i < len(args):
        arg = args[i].text
        if group == "shell" and re.fullmatch(r"-[a-zA-Z]+", arg) and "c" in arg:
            return i + 1 < len(args) and _is_code(args[i + 1], piped, depth)
        if group == "program" and arg not in options and (re.match(r"--(?:eval|print|run)\b", arg) or re.match(has_code, arg)) and not (
                program in ("perl", "ruby") and arg[:2] in ("-I", "-M", "-r", "-C")):
            code = args[i + 1:]
            return any(_is_download(w) for w in code[:1]) or piped and (
                program in ("python", "node") and any(re.match(r"-\w*i|--interactive", w.text) for w in args[:i + 1]) or
                any(_prints_input(w) for w in code[:1]) or
                bool(_RUNS_INPUT.get(program, _RUNS_INPUT["other"]).search(" ".join([arg, *(w.text for w in code)]))))
        if group == "shell" and arg == "-n":
            return False  # only checks the syntax
        if group == "shell" and re.fullmatch(r"-[a-z]+", arg) and "s" in arg:
            from_input = True
        if arg == "--" and program == "php":
            return piped
        if arg in options or group == "shell" and re.fullmatch(r"-[a-z]*o", arg):
            i += 2
            continue
        if arg in ("-", "/dev/stdin", "/dev/fd/0"):
            return reads_input()
        if arg[:1] not in ("-", "+") or _is_download(args[i]):
            return _is_download(args[i]) and arg[0] == "\1" or (from_input or group is None) and reads_input()
        i += 1
    return reads_input()


def _run_in(pipelines, piped, depth):
    for pipeline in pipelines:
        first = piped  # `curl x | (cd /tmp && sh)`: each command in the brackets can read it
        for command in pipeline:
            name, args, redirections = _program(command)
            if name == "(" and first and depth < 3 and _run_in(command[0].inner, True, depth + 1) or _runs(name, args, redirections, first, depth):
                return True
            first = first or _starts_download(command)
    return False


def runs_download(text: str, depth: int = 0) -> bool:
    """Does this shell command download something and run it at once? `curl x | sh`, `sh -c "$(curl x)"`, `bash <(curl x)`.

    Not when the download is only data for a program on the command line: `curl x | python3 -c "..."`."""
    low = text.lower()
    if not any(name in low for name in _DOWNLOADS) and "downloadstring" not in low:
        return False
    pipelines = _pipelines(text)
    if _run_in(pipelines, False, depth):
        return True
    return _POWERSHELL.search(text) is not None and any(
        _program(command)[0] in ("iex", "invoke-expression") for pipeline in pipelines for command in pipeline)


def exec_form_runs_download(argv) -> bool:
    """The same for a command that is a list: ["bash", "-o", "pipefail", "-c", "curl x | sh"]."""
    if not isinstance(argv, list) or not argv or not all(isinstance(x, str) for x in argv):
        return False
    words = []
    for x in argv:
        word = _Word()
        word.text = x.replace("\0", "").replace("\1", "")
        words.append(word)
    return _runs(*_program(words), False, 0)


def command_runs_download(command: str) -> bool:
    """The command of a RUN instruction, in one of its two forms."""
    if command.startswith("["):
        try:
            return exec_form_runs_download(json.loads(command))
        except (ValueError, RecursionError):
            pass
    return runs_download(command)
