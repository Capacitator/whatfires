"""A small reader for shell commands, which finds downloads that are run at once.

It reads the text once from left to right, so a long or strange command cannot make it slow.
"""
from __future__ import annotations

import json
import re

_TOKEN = re.compile(r"""\\(?s:.)|'[^']*'?|"|[$<>]\(|`|[()\n;]|\|[|&]?|&&|&>>?|\d*(?:<<<|<<-?|[<>]&|>[>|]|<>|[<>])|&|[^\S\n]+|[^\\'"$<>`()|&;\s\d]+|\d+|[$\\]""")
_QUOTED = re.compile(r"""\\(?s:.)|"|\$\(|`|[^\\"$`]+|[$\\]""")

_INTERPRETER = re.compile(r"(?P<shell>(?:ba|z|da|k|a)?sh)|(?P<program>python[\d.]*|node|perl|ruby)|iex|invoke-expression|powershell|pwsh", re.I)
_DOWNLOADS = ("curl", "wget")
_SETS = re.compile(r"\w+\+?=")
_KEYWORDS = {"then", "do", "else", "elif", "if", "while", "until", "!", "time"}
# programs that start another one, and how many words of their own come before it
_WRAPPERS = {"sudo": 0, "env": 0, "exec": 0, "nohup": 0, "command": 0, "nice": 0, "stdbuf": 0, "doas": 0, "busybox": 0,
             "timeout": 1, "gosu": 1, "su-exec": 1, "chroot": 1}
_TAKES_VALUE = {"sudo": ("-u", "-g", "-h", "-p"), "doas": ("-u",), "env": ("-u", "-C"), "exec": ("-a",), "nice": ("-n",), "timeout": ("-s", "-k"),
                "stdbuf": ("-i", "-o", "-e"), "python": ("-W", "-X"), "node": ("-r", "--require", "--import"), "perl": ("-I",), "ruby": ("-I", "-r", "-C"),
                "shell": ("-o", "+o", "-O", "+O", "--rcfile", "--init-file")}
# a program on the command line that runs what it reads
RUNS_TEXT = re.compile(r"exec|eval|system|spawn|popen|child_process|subprocess|compile|__import__|importlib|getattr|\bFunction\b|\bvm\b|\bpty\b|[`]|\bqx\b|%x", re.I)


class _Word:
    __slots__ = ("text", "download", "kind")

    def __init__(self, kind=""):
        self.text, self.download, self.kind = [], False, kind  # kind: "" or the redirection in front of it


class _Frame:
    """What is between a pair of brackets, or the whole text."""
    __slots__ = ("close", "quoted", "word", "words", "pipeline", "pipelines", "redirect")

    def __init__(self, close):
        self.close, self.quoted, self.word, self.words, self.pipeline, self.pipelines, self.redirect = close, False, None, [], [], [], ""

    def add(self, text, inner=None):
        """More of the current word. `inner`: the brackets that this part of it was made from."""
        if self.word is None:
            self.word, self.redirect = _Word(self.redirect), ""
        if inner is not None and not self.word.text:
            self.word.download = _prints_download(inner.pipelines)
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

    In the text of a word, "\\0" stands for what a command in it prints, and "\\1" for a file with that, as in <(curl x)."""
    text = text.replace("\0", "").replace("\1", "")
    frames, done, pos = [_Frame("")], [], 0

    def close():
        inner = frames.pop()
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
                frames.append(_Frame(")"))
        elif tok == "\n" and f.pipeline and not f.words and f.word is None:
            pass  # a pipe at the end of a line goes on in the next one
        elif tok in ("\n", ";", "&", "&&", "||", ")"):
            f.end_pipeline()
        elif tok in ("|", "|&"):
            f.end_command()
        elif tok[-1] in "<>" or tok[-2:] in ("<&", ">&", "<-") or tok in (">|", "&>>"):
            f.end_word()
            f.redirect = tok.lstrip("0123456789")
        elif tok.isspace():
            f.end_word()
        elif tok[0] == "#" and f.word is None:
            end = text.find("\n", pos)
            pos = len(text) if end < 0 else end
        elif tok == "{" and f.word is None and not f.words and text[pos:pos + 1].isspace():
            frames.append(_Frame("}"))
        elif tok == "}" and f.word is None and not f.words and f.close == "}":
            inner = close()
            frames[-1].add("(", inner)
            frames[-1].end_word()
        else:
            f.add(tok)
    while len(frames) > 1:
        inner = close()
        frames[-1].add("(" if inner.close in (")", "}") else "\0", inner)
    close()
    return done


def _skip_options(words, i, takes_value):
    while i < len(words) and words[i].text[:1] in "-+" and len(words[i].text) > 1:
        i += 2 if words[i].text in takes_value else 1
    return i


def _program(command):
    """(name, arguments, redirections) of a command, without what stands in front of it: A=1, then, sudo -u root."""
    words, redirections, i = [w for w in command if not w.kind], [w for w in command if w.kind], 0
    while i < len(words):
        name = words[i].text.rsplit("/", 1)[-1]
        if name in _KEYWORDS or _SETS.match(words[i].text):
            i += 1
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


def _runs(name, args, redirections, piped, depth):
    """Does this command run a download? `piped`: it gets one from the command before it."""
    if name in ("eval", "source", "."):
        return any(_is_download(w) for w in args[:1]) or name == "eval" and depth < 3 and runs_download(" ".join(w.text for w in args), depth + 1)
    kind = _INTERPRETER.fullmatch(name)
    if not kind:
        return False
    piped = any(_is_download(w) for w in redirections if w.kind in ("<", "<<<")) or piped and not any(w.kind[:1] == "<" for w in redirections)
    group = kind.lastgroup
    options = _TAKES_VALUE.get(group if group == "shell" else re.sub(r"[\d.]+$", "", name), ())
    i, reads_input = 0, False
    while i < len(args):
        arg = args[i].text
        if group == "shell" and re.fullmatch(r"-[a-z]*c[a-z]*", arg, re.I):
            code = args[i + 1] if i + 1 < len(args) else None
            return code is not None and (_is_download(code) or depth < 3 and runs_download(code.text, depth + 1))
        if group == "program" and (re.match(r"--(?:eval|print)\b", arg) or re.match(
                r"-[a-zA-Z]*[cm]" if name.startswith("python") else r"-[a-zA-Z0-9]*[eEp]", arg)) and arg not in options and not (
                name in ("perl", "ruby") and arg[:2] in ("-I", "-M", "-r", "-C")):
            rest = args[i + 1:]
            return any(_is_download(w) for w in rest[:1]) or piped and bool(RUNS_TEXT.search(" ".join([arg, *(w.text for w in rest)])))
        if group == "shell" and re.fullmatch(r"-[a-z]*s[a-z]*", arg):
            reads_input = True
        if arg in options or group == "shell" and re.fullmatch(r"-[a-z]*o", arg):
            i += 2
            continue
        if arg in ("-", "/dev/stdin", "/dev/fd/0"):
            return piped
        if arg[:1] not in ("-", "+") or _is_download(args[i]):
            return _is_download(args[i]) and arg[0] == "\1" or piped and (reads_input or group is None)
        i += 1
    return piped


def runs_download(text: str, depth: int = 0) -> bool:
    """Does this shell command download something and run it at once? `curl x | sh`, `sh -c "$(curl x)"`, `bash <(curl x)`.

    Not when the download is only data for a program on the command line: `curl x | python3 -c "..."`."""
    if not any(name in text for name in _DOWNLOADS):
        return False
    for pipeline in _pipelines(text):
        piped = False
        for command in pipeline:
            name, args, redirections = _program(command)
            if _runs(name, args, redirections, piped, depth):
                return True
            piped = piped or _starts_download(command)
    return False


def exec_form_runs_download(argv) -> bool:
    """The same for a command that is a list: ["bash", "-o", "pipefail", "-c", "curl x | sh"]."""
    if not isinstance(argv, list) or not argv or not all(isinstance(x, str) for x in argv):
        return False
    words = []
    for x in argv:
        word = _Word()
        word.text = x.replace("\0", "").replace("\1", "")
        words.append(word)
    return any(name in x for x in argv for name in _DOWNLOADS) and _runs(*_program(words), False, 0)


def command_runs_download(command: str) -> bool:
    """The command of a RUN instruction, in one of its two forms."""
    if command.startswith("["):
        try:
            return exec_form_runs_download(json.loads(command))
        except (ValueError, RecursionError):
            pass
    return runs_download(command)
