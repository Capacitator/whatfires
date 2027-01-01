"""Small text helpers: JSONC parsing, line lookup, and command/content analysis."""
from __future__ import annotations

import base64
import io
import json
import re
import tokenize
from bisect import bisect_left
from functools import lru_cache

from .shell import RUNS_INPUT

MAX_READ = 1_000_000  # bytes; bigger files are not read whole
_COMMENT = re.compile("//[^\n\r\u2028\u2029]*")  # VS Code ends a line at each of these four


def strip_jsonc(src: str) -> str:
    """Remove // and /* */ comments and trailing commas (VS Code style JSON)."""
    out, i, n = [], 0, len(src)
    in_str = False
    while i < n:
        c = src[i]
        if in_str:
            out.append(c)
            if c == "\\" and i + 1 < n:
                out.append(src[i + 1])
                i += 1
            elif c == '"':
                in_str = False
        elif c == '"':
            in_str = True
            out.append(c)
        elif c == "/" and src[i : i + 2] == "//":
            i = _COMMENT.match(src, i).end()
            continue
        elif c == "/" and src[i : i + 2] == "/*":
            j = src.find("*/", i + 2)
            i = n if j < 0 else j + 2
            continue
        else:
            out.append(" " if c.isspace() and c not in "\r\n" else c)  # VS Code allows more kinds of space than JSON does
        i += 1
    return re.sub(r",(\s*[}\]])", r"\1", "".join(out))


def load_jsonc(text: str):
    """Parse JSON or JSONC. Returns None when it cannot be parsed."""
    try:
        data = json.loads(strip_jsonc(text.lstrip("﻿")))
    except (ValueError, RecursionError):
        return None
    return data


@lru_cache(maxsize=2)
def _line_ends(text: str) -> list:
    return [m.start() for m in re.finditer("\n", text)]


def line_at(text: str, pos: int) -> int:
    return bisect_left(_line_ends(text), pos) + 1


def find_line(text: str, needle: str) -> int:
    """1-based line number of the first line containing needle, 0 if absent."""
    # not a loop over the lines: a hostile file can ask for this 100,000 times
    at = text.find(needle) if needle and "\n" not in needle else -1
    return line_at(text, at) if at >= 0 else 0


def find_command(text: str, cmd: str) -> int:
    """Line of a command, which can be written with escapes in JSON: "say \\"hi\\"" or "\\u0026"."""
    cmd = cmd.lstrip()
    start = cmd[:200]
    line = find_line(text, start.split("\n")[0]) or find_line(text, cmd[:40].split("\n")[0])
    if not line and start:  # each character in one of the two ways that JSON can write it; never two that look alike
        rx = "".join(rf"(?:{re.escape(json.dumps(c, ensure_ascii=False)[1:-1])}|\\u(?i:{ord(c):04x}))" for c in start)
        m = re.search(rx, text)
        line = line_at(text, m.start()) if m else 0
    return line


def find_key(text: str, key: str, after: str = "") -> int:
    """Line of a JSON key, looked for after another key."""
    first = re.search(rf'"{re.escape(after)}"\s*:', text) if after else None
    m = re.compile(rf'"{re.escape(key)}"\s*:').search(text, first.end() if first else 0)
    return line_at(text, m.start()) if m else 0


def clip(s: str, width: int = 140) -> str:
    s = " ".join(str(s).split())
    return s if len(s) <= width else s[: width - 1] + "…"


# --- command analysis -----------------------------------------------------

DOWNLOADS_SOMETHING = "downloads something from the network"
_DELETES_HOME = "recursively deletes your home or root folder"
_SHELLS = r"(?:ba|z|da|k)?sh|python[\d.]*|node|perl|ruby|iex|invoke-expression|powershell|pwsh"
_THROWAWAY = (
    "pastebin.com", "paste.ee", "bit.ly", "tinyurl.com", "is.gd", "ngrok",
    "trycloudflare.com", "workers.dev", "glitch.me", "vercel.app", "herokuapp.com",
    "onrender.com", "discord.com/api/webhooks", "discordapp.com/api/webhooks",
    "api.telegram.org/bot", "mockapi.io", "npoint.io", "jsonkeeper.com",
)

# what can stand between "|" and the interpreter: sudo -E, env A=1, /bin/
_VIA = r"(?:(?:sudo|env|exec|nohup)\s+(?:-u\s+root\s+|-[\w-]+\s+|\w+=[^\s|;&]*\s+)*)*(?:/[\w./-]*/)?"
_SUBST = r"['\"]?(?:\$\(|`)\s*(?:curl|wget)\b"

# A program on the command line that only looks at what comes in: | python3 -m json.tool, | node -pe "JSON.parse(...)"
def _only_reads(program, option):
    runs = RUNS_INPUT[program]
    options = r"(?:\s+-(?!\w*i|-interactive)[\w-]+){0,3}?" if program != "other" else r"(?:\s+-[\w-]+){0,3}?"
    return (rf"(?!{options}\s+(?:-m\s+json\.tool\b|{option}\s{{0,9}}(?:'(?:(?!{runs})[^'\n]){{0,2000}}'|"
            rf"\\?\"(?!\s{{0,9}}(?:\$\(|`))(?:(?!{runs})(?:[^\"\\\n]|\\.)){{0,2000}}\")))")


_PIPED_INTO = (r"(?:(?:ba|z|da|k)?sh\b|iex\b|invoke-expression\b|powershell\b|pwsh\b|"
               rf"python[\d.]*(?![\d.])\b{_only_reads('python', r'-c')}|node\b{_only_reads('node', r'-{1,2}(?:pe?|e|eval|print)')}|"
               rf"(?:perl|ruby)\b{_only_reads('other', r'-' + chr(92) + 'w{0,3}e')}|php[\d.]*(?![\d.])\b{_only_reads('other', r'-r')})")

_FETCH = ("curl", "wget", "iwr", "invoke-webrequest", "irm", "fetch")

# (words, regex, severity, reason). Evaluated on each line of a command or a whole script file, if the text has one of the
# words. Two regexes: the second one must match somewhere after the first match of the first one. As one regex with
# "[^\n]*" between them, a long line full of "curl |" would take the square of its length. For the same reason no regex
# here may run on over the place where its next match can start: 25 KB of "sh -sh -sh" took 4 seconds.
COMMAND_RULES = [
    (_FETCH, (rf"\b(?:{'|'.join(_FETCH)})\b", rf"\|\s*{_VIA}{_PIPED_INTO}"),
     "high", "downloads from the network and pipes it straight into an interpreter"),
    (_FETCH, (rf"\b(?:{'|'.join(_FETCH)})\b", rf"\|\s*{_VIA}(?:{_SHELLS}|php[\d.]*)\b"), "medium", DOWNLOADS_SOMETHING),
    (("fetch", "axios", "urllib", "urlopen", "requests", "httpx"),
     r"(?<![.\w])(?:exec|eval)\s{0,9}\(\s{0,9}(?:await\s{1,9}|\(\s{0,9}|compile\s{0,9}\(\s{0,9}){0,5}(?:fetch|axios|urllib|urlopen|requests|httpx)\b",
     "high", "downloads from the network and runs it"),
    (("fetch", "axios"), (r"(?<![.\w])fetch\s{0,9}\(|\baxios\b", r"\.then\s{0,9}\(\s{0,9}(?:eval\b|\(?\s{0,9}\w{1,50}\s{0,9}\)?\s{0,9}=>\s{0,9}\(?\s{0,9}"
                          r"(?:eval\s{0,9}\(|new\s+Function|(?:require\s{0,9}\(['\"](?:node:)?vm['\"]\)|\bvm)\s{0,9}\.\s{0,9}run(?:In(?:New|This)?Context)\b))"),
     "high", "downloads from the network and runs it"),
    (("curl", "wget"), rf"(?:(?<![\w-])(?:ba|z|da|k)?sh|python[\d.]*|node|perl|ruby|\beval)\s+(?:-\w+\s+)*{_SUBST}|"
     r"(?:\b(?:ba|z|da|k)?sh|bash|zsh|source|\.)\s+<\(\s*(?:curl|wget)\b",
     "high", "downloads from the network and runs it through a shell substitution"),
    # -e, -ec, -enc ... -encodedcommand, also with "/" or a long dash, and after the short ones something that can be the
    # command. Not -Encoding, and not the -e of a program later on the line.
    (("powershell", "pwsh"), r"(?:powershell|pwsh)(?:(?!powershell|pwsh)[^|;&])*?\s[-/\u2013\u2014\u2015](?:enc(?:o(?:d(?:e(?:d\w*)?)?)?)?(?![\w-])|"
     r"e[cn]?\s+['\"]?(?!\w+=\w)(?=[a-z0-9+/=]{4}|[$(%]))",
     "high", "runs an encoded PowerShell command"),
    (("crontab", "launch", "schtasks", "systemctl", "currentversion"),
     r"\b(?:crontab|launchctl|schtasks|systemctl\s+enable)\b|LaunchAgents|LaunchDaemons|CurrentVersion\\Run",
     "high", "installs something that survives a reboot (persistence)"),
    (("rm",), r"\brm\s+(?:-[a-z-]+\s+){0,4}?-(?:(?=[a-z]*r)[a-z]+|-recursive)\s+(?:-[a-z-]+\s+){0,4}['\"]?(?:~|\$HOME\b|\$\{HOME\}|/)"
     r"(?:/\*|['\"]?/?\*?['\"]?(?=\s|$|[;&|),\]`]))",
     "high", _DELETES_HOME),
    (("",), r"(?:\.ssh[/\\]+(?:id_(?!\w+\.pub)|config|authorized)|(?:[/\\\"'`{,=@]|\b(?:cat|cp|scp|tar|base64|zip)\s+(?:[\w-]+\s+){0,3})id_(?:rsa|ed25519)\b(?!\.pub)|\.aws[/\\]+credentials|\.netrc|Keychains|Login Data|"
     # the last two are how the MetaMask wallet is stored: Chrome names extensions by id
     r"cookies\.sqlite|wallet\.dat|Application Support/Exodus|Local Extension Settings|nkbihfbeogaeaoehlefnkodbefgppgknn|\*metamask|metamask\*|\.config/gcloud/(?:credentials|application_default))",
     "high", "reads credential, browser or crypto-wallet locations"),
    ((".ssh",), (r"\.ssh\b", r"(?<![\w.-])id_(?:rsa|ed25519)\b(?!\.pub)"),
     "high", "reads credential, browser or crypto-wallet locations"),
    (_FETCH[:-1], (rf"\b(?:{'|'.join(_FETCH[:-1])})\b", r"https?://"),
     "medium", DOWNLOADS_SOMETHING),
    (("base64",), (r"base64\s+(?:-d|--decode|-D)\b", rf"\|\s*{_VIA}(?:{_SHELLS})\b"),
     "high", "decodes hidden data and runs it"),
    (("eval", "exec", "function"), r"\b(?:eval|exec|new\s+Function)\s*\(\s*(?:compile\s*\(\s*)?(?:(?:base64|zlib|marshal|codecs)\.|atob\s*\(|"
     r"Buffer\.from\s*\([^()]*(?:base64|hex)|__import__\s*\(\s*['\"](?:base64|zlib|marshal|codecs))",
     "high", "decodes hidden data and runs it"),
    (("base64", "b64", "atob"),
     r"base64\s+(?:-d|--decode|-D)\b|\batob\(|Buffer\.from\((?:(?!Buffer\.from\()[^)])*base64|b64decode|FromBase64String",
     "medium", "decodes base64 data (often used to hide a payload)"),
    (("eval", "function", "exec", "invoke-expression", "iex"),
     r"(?<![\w.])eval\s*\(|\bnew\s+Function\s*\(|\bexec\s*\(\s*(?:base64|zlib|marshal|compile)|Invoke-Expression|\biex\s",
     "medium", "evaluates a string as code"),
    (("http",), r"https?://(?!(?:127|10|0)\.|192\.168\.|172\.(?:1[6-9]|2\d|3[01])\.|169\.254\.)\d{1,3}(?:\.\d{1,3}){3}",
     "medium", "talks to a raw IP address instead of a domain name"),
    (("sudo",), r"\b(?-i:sudo)\b", "medium", "asks for root (sudo)"),
    (("chmod",), r"\bchmod\s+\+?[0-7]*x", "medium", "makes a file executable, often to run it next"),
    (("nohup", "disown", "setsid", "&"), r"\b(?:nohup|disown|setsid)\b|(?<!&)&\s*$", "medium", "starts a process in the background"),
]
COMMAND_RULES = [(words, [re.compile(rx, re.I) for rx in ((rxs,) if isinstance(rxs, str) else rxs)], sev, why)
                 for words, rxs, sev, why in COMMAND_RULES]

_URL = re.compile(r"https?://[^\s'\"<>)]+", re.I)


# Lines of a shell script that run nothing: a comment, or an echo of one plain string. Unless something in the script can run
# text: a pipe into anything but a few harmless programs, eval, `source`, `sh -c "$x"`, a file that it writes, an echo that is
# not the usual one, or a script that reads itself.
_SHELL_SCRIPT = (
    re.compile(r"\s*(?:#|(?:echo(?:\s+-[neE]+)*|printf)\s+(?:\"(?:[^\"\\`$]|\\.|\$\{?\w)*\"|'[^']*')\s*(?:>&2)?\s*;?\s*$)"),
    re.compile(rf"\|\s*{_VIA}(?:{_SHELLS}|tee|xargs|\.|source)(?!\w)|\b(?:eval|exec|source)\b|(?:^|[\s;&(])\.\s|<\(|"
               rf"\b(?:{_SHELLS})\b[^\n]{{0,200}}(?:\s-\w*c\w*\s+(?:--\s+)?['\"]?[$`]|\s['\"]?(?:\$\(|`))|\btrap\s+['\"]?[$`]|"
               r"\bsed\s+(?:-\w+\s+)*['\"]?[\d$]*e\b|\bsort\b[^\n;|]{0,200}\s-\w*o|"
               r"\s-\w*c\s+['\"]?[$`]|<<<|>>?\s*(?!&|/dev/)\S|\b(?:echo|printf)\s*\(\s*\)|\bfunction\s+(?:echo|printf)\b|\balias\b|"
               r"\b(?:sed|[ef]?grep|awk|tail|head|cat|cut|tr|perl|python[\d.]*|read)\b[^\n;|]{0,300}(?:\$\{?0|BASH_SOURCE)|<\s*['\"]?\$\{?(?:0|BASH_SOURCE)", re.M))
_CASE_LABEL = re.compile(r"^[ \t]*\(?[\w\"'*.?+-]+(?:[ \t]*\|[ \t]*[\w\"'*.?+-]+)*\)", re.M)
_OTHER_PIPE = re.compile(r"(?<!\|)\|(?!\|)&?\s*(?!(?:sed|[ef]?grep|head|tail|sort|uniq|wc|cut|tr|awk|jq|cat|less|more|column|tac|nl|fold)\b|while\s+(?:IFS=\S*\s+)?read\b)\S")
_WHILE_READ = re.compile(r"\|\s*while\s")  # fine, unless something runs what was read: `do $line`
_RUNS_VARIABLE = re.compile(r"(?:^|[;&|({]|\b(?:do|then|else|sudo|env|time|nohup)\b)[ \t]*['\"]?\$[\w{]", re.M)


def without_comments(text: str, path: str) -> str:
    """The text of a script without the lines that run nothing, in case they cannot matter."""
    ext = path[path.rfind("."):].lower()
    if ext == ".py":
        return _python_without_comments(text, path)
    if ext == ".rb":
        if re.search(r"__FILE__|__dir__|\bDATA\b|\$0|PROGRAM_NAME|<<|\r(?!\n)|^=begin", text, re.M):
            return text
        return re.sub(r"^[ \t]*#(?![!{]).*", "", text, flags=re.M)
    if ext not in (".sh", ".bash", ".zsh"):
        return text
    rx, runs_text = _SHELL_SCRIPT
    lines = text.split("\n")
    # a line that goes on, or that another one goes on into, is not a line of its own
    kept = [ln for i, ln in enumerate(lines) if not rx.match(ln) or ln.rstrip("\r").endswith("\\")
            or i and lines[i - 1].rstrip("\r").endswith("\\") or not i and ln.startswith("#!")]
    rest = "\n".join(kept)
    runs = runs_text.search(rest) or _OTHER_PIPE.search(_CASE_LABEL.sub("", rest)) or path.rsplit("/", 1)[-1] in rest or (
        _WHILE_READ.search(rest) and _RUNS_VARIABLE.search(rest))
    return text if runs else rest


def _python_without_comments(text, path):
    """Python itself says what a comment is. Not when the script can read them, or when they are not what they look like."""
    head = "\n".join(text.split("\n", 2)[:2])
    coding = re.search(r"coding[:=][ \t]*([-\w.]+)", head)
    if re.search(r"__file__|getsource|argv\[0\]|\r(?!\n)", text) or coding and coding.group(1).lower() not in ("utf-8", "utf8", "ascii", "latin-1"):
        return text
    lines = text.split("\n")
    try:
        for tok in tokenize.generate_tokens(io.StringIO(text).readline):
            if tok.type == tokenize.COMMENT and not tok.string.startswith("#!") and not tok.line[:tok.start[1]].strip():
                lines[tok.start[0] - 1] = ""
    except (tokenize.TokenError, SyntaxError, IndexError):  # not for this version of Python
        return text
    rest = "\n".join(lines)
    return text if path.rsplit("/", 1)[-1] in rest else rest


_CONTINUED = re.compile(r"^(?:[^\n]*\\\r?\n)+[^\n]*", re.M)


def _in_order(rxs, line):
    pos = 0
    for rx in rxs:
        m = rx.search(line, pos)
        if not m:
            return False
        pos = m.end()
    return True


# "rm -rf /" that is only looked for, as in a hook that keeps an AI agent from running it
_LOOKS_FOR = re.compile(r"\bgrep\b(?:\"[^\"$`]*\"|'[^']*'|[^;&|$`(<\"'])*|(?:[=!]=|=~)\s*(?:\"[^\"$`]*\"|'[^']*'|\S+)")
_CALLS = re.compile(r"(?i:exec|spawn|system|popen|run|call|check_output|shell|eval)\w{0,20}\s{0,5}[(`]|\$`|%x|^\s*[`!]")


_KEPT_FOR_LATER = re.compile(r"\s*(?:(?:const|let|var|export)\s+)*[\w.$]+\s*(?::\s*\w+\s*)?=\s*\w?[\"'`]")
_STARTS_PROGRAMS = re.compile(r"subprocess|child_process|\bos\b.{0,200}\bsystem\b|\b(?:exec|spawn|popen|system|shell_exec)\w*\(|`", re.I)


@lru_cache(maxsize=4)
def _starts_programs(text):
    return bool(_STARTS_PROGRAMS.search(text))


def _only_named(line: str, path: str, text: str) -> bool:
    if path.lower().endswith((".js", ".cjs", ".mjs", ".ts", ".py", ".rb", ".php")):
        return not _CALLS.search(line) and not (_KEPT_FOR_LATER.match(line) and _starts_programs(text))
    return path.lower().endswith((".sh", ".bash", ".zsh")) and not re.search(r"\brm\b", _LOOKS_FOR.sub("", line))


def analyze_text(text: str, path: str = "") -> list:
    """Return [(severity, reason)] for a command line, or for the script at `path`. Deduplicated."""
    out = _analyze(text, path)
    if out:
        rest = without_comments(text, path)
        out = out if rest is text or rest == text else _analyze(rest, path)
    return out


def _analyze(text, path):
    out, low = [], text.lower()
    lines = text.split("\n")
    if "\\\n" in text or "\\\r\n" in text:  # a command can go on after a backslash; keep the separate lines too
        lines += [re.sub(r"\\\r?\n", " ", m.group()) for m in _CONTINUED.finditer(text)]
    lines = [ln for ln in dict.fromkeys(lines) if ln.strip()]
    for words, rxs, sev, why in COMMAND_RULES:
        if any(w in low for w in words) and any(_in_order(rxs, ln) for ln in lines):
            if why is _DELETES_HOME and all(_only_named(ln, path, text) for ln in lines if _in_order(rxs, ln)):
                sev, why = "medium", "names a command that would delete your home or root folder"
            if (sev, why) not in out:
                out.append((sev, why))
    if any(why.startswith("downloads from") for _, why in out):  # says it all
        out = [r for r in out if r[1] != DOWNLOADS_SOMETHING]
    if _URL.search(text) and any(h in low for h in _THROWAWAY):
        out.append(("medium", "uses a throw-away hosting, paste or webhook domain"))
    return out


# How programs download. Ordinary in most source files, so only asked about scripts that run on open or on install.
_DOWNLOADS = re.compile(r"\bhttps?\.(?:get|request)\s{0,9}\(|(?<![.\w])(?:(?:globalThis|window)\.)?fetch\s{0,9}\(|\baxios\b|\bnode-fetch\b|\burlopen\s{0,9}\(|"
                        r"\burlretrieve\s{0,9}\(|\brequests\.(?:get|post|request|Session)\b|\bhttpx\.|\bhttp\.client\b|\bNet::HTTP\b|\bfile_get_contents\s{0,9}\(\s{0,9}['\"]https?:")


def downloads(text: str) -> bool:
    return bool(_DOWNLOADS.search(text))


_STRINGS_AND_COMMENTS = re.compile(r"'(?:[^'\\\n]|\\.)*'?|\"(?:[^\"\\\n]|\\.)*\"?|`(?:[^`\\]|\\.)*(?:`|\Z)|(//[^\n]*|/\*(?:.*?\*/|.*))", re.S)
_DOCSTRING = re.compile(r"^[ \t]*[rRbBuU]{0,2}(?:\"\"\".*?(?:\"\"\"|\Z)|\'\'\'.*?(?:\'\'\'|\Z))", re.M | re.S)
_GOES_ON = re.compile(r"([(\[,+])[ \t]*\r?\n[ \t]*")
_DOES = re.compile(r"\bFunction\b|\.then\b|\batob\b|\bread\w{0,20}\s{0,9}\(|\bopen\s{0,9}\(|\bcreateReadStream\b|\bcopy\w{0,20}\s{0,9}\(")
_READS_FILES = re.compile(r"\b(?:readFile|createReadStream|copyFile|read_text|read_bytes|open\s{0,9}\(|file_get_contents)")


def what_a_module_does(text: str, path: str) -> list:
    """The high reasons of a file that another script loads. Most of such files are ordinary source code, so a command in a
    comment, in a hint or in a setting does not count: only one on a line that starts programs, runs text or reads files."""
    ext = path[path.rfind("."):].lower()
    hidden = [w for _, sev, w in long_hidden_lines(text, blobs=False) if sev == "high"]
    if ext in (".sh", ".bash", ".zsh"):
        return [w for sev, w in analyze_text(text, path) if sev == "high"] + hidden
    if ext == ".py":
        text = _DOCSTRING.sub("", _python_without_comments(text, path))
    elif ext in (".js", ".cjs", ".mjs", ".ts"):
        text = _STRINGS_AND_COMMENTS.sub(lambda m: "" if m[1] else m[0], text)
    every = [w for sev, w in _analyze(text, path) if sev == "high"] if text else []
    if not every:
        return hidden
    starts = _starts_programs(text)
    lines = [ln for ln in _GOES_ON.sub(r"\1 ", text).split("\n") if _CALLS.search(ln) or _DOES.search(ln) or starts and _KEPT_FOR_LATER.match(ln)]
    does = [w for sev, w in _analyze("\n".join(lines), path) if sev == "high"]
    takes = [w for w in every if w.startswith("reads credential") and _READS_FILES.search(text) and downloads(text)]
    return list(dict.fromkeys(does + takes)) + hidden


_RUN_WS = re.compile(r"[ \t]{80,}")
_TAIL_CODE = re.compile(r"require|eval|exec|child_process|(?<!@)import |https?:|fetch|base64|Function|system|curl|spawn|atob|process\.|os\.|subprocess|__import__")


# In a comment or inside a string a gap is mostly alignment, so there a word such as "fetch" or "https:" is not enough.
_CODE = re.compile(r"\b(?:require|eval|exec\w*|fetch|atob|Function|spawn\w*|system|import)\s*\(|=\s*require\b|(?<!@)\bimport\s*['\"]|child_process|"
                   r"__import__|process\.|\bos\.(?:system|popen|exec|spawn)|\bsubprocess\.\w|base64_decode|b64decode")
# Strings and comments that end on the same line. One that does not runs on to the end, so that nothing is read twice.
_STRING = re.compile(r"'(?:[^'\\]|\\.)*('|$)|\"(?:[^\"\\]|\\.)*(\"|$)|`(?:[^`\\]|\\.)*(`|$)|/\*.*?(\*/|$)")
# Characters that show nothing and can hold data. A worm (GlassWorm, 2025) hid its whole program like this. The flag of
# England has six of them in a row, and some websites mark translated texts with 20 to 50 zero-width ones.
SHOWS_NOTHING = re.compile("[\ufe00-\ufe0f\U000e0000-\U000e01ef]{8,}|[\u200b-\u200d\u2060-\u2064\u3164\uffa0]{16,}")
_BLOB = re.compile(r"[A-Za-z0-9+/=]{1500,}")
_ESCAPED = re.compile(r"\\(?:x([0-9a-fA-F]{2})|u([0-9a-fA-F]{4}))")


def _hides_code(line):
    m = _RUN_WS.search(line)
    if not m or not m.start() and m.end() < 150:  # deep indentation
        return False
    before = line[:m.start()].lstrip()
    aligned = before.startswith(("//", "#")) or before.startswith("*") and "*/" not in before or line.startswith(("//", "/*", "#"), m.end()) or any(
        s.start() < m.start() < s.end() and any(s.groups()) for s in _STRING.finditer(line[:20000]))
    end = m.end() + 4000
    return bool(_CODE.search(line, m.end(), end) or not aligned and _TAIL_CODE.search(line, m.end(), end))


_UNPACKS = re.compile(r"\b(?:eval|exec|Function)\s*\(|\b(?:zlib|marshal|gunzip\w*|inflate\w*|decompress|unhexlify|fromhex)\b")


def _holds_text(line):
    """False for a blob that is data, such as an image or a source map. Hidden code is text again when it is decoded."""
    blobs = [m for m, _ in zip(_BLOB.finditer(line), range(20))]
    if blobs:
        for m in blobs:
            if _UNPACKS.search(line, max(0, m.start() - 200), m.start()):
                return True
            blob = m.group()[:4000].strip("=")
            for chunk in (blob, blob[1:], blob[::-1]):  # one character too many, or written backwards, is enough to be overlooked
                try:
                    data = bytes.fromhex(chunk[:3000]) if re.fullmatch(r"[0-9a-fA-F]{1500,}", chunk) else base64.b64decode(chunk[:len(chunk) // 4 * 4])
                except ValueError:
                    continue
                if not re.match(rb"\s*(?:\{\s*\"|<(?:svg|\?xml|!|html))", data) and \
                        sum(32 <= c < 127 or c in (9, 10, 13) for c in data) > 0.95 * len(data):
                    return True
        return False
    codes = [int(a or b, 16) for a, b in _ESCAPED.findall(line)]
    return sum(32 <= c < 127 for c in codes) > 0.6 * len(codes)


def long_hidden_lines(text: str, blobs: bool = True):
    """Yield (line number, severity, why) for lines that hide code far to the right, in characters that show nothing, or in a blob."""
    for n, line in enumerate(text.split("\n"), 1):
        if len(line) > 90 and _hides_code(line):
            yield n, "high", "code hidden after a long run of spaces/tabs (scrolls off screen)"
        elif not line.isascii() and SHOWS_NOTHING.search(line):
            m = SHOWS_NOTHING.search(line)
            yield n, "high" if m.group()[0] >= "\ufe00" and m.group()[0] != "\uffa0" or len(m.group()) > 99 else "medium", \
                "a long run of characters that show nothing, which can hold a hidden program"
        elif blobs and len(line) > 2000 and not line.lstrip().startswith(("{", "[", "<")):
            if _BLOB.search(line) or line.count("\\x") > 200 or line.count("\\u") > 200:
                yield (n, "medium", "huge encoded blob on a single line, and it is text again when decoded") if _holds_text(line) else (
                    n, "info", "huge block of encoded data on a single line")


# Control characters, line separators, and bidi controls that make text display in a different order.
# Also half surrogates, which JSON can hold ("\\ud800") and print() cannot write: one would lose the whole report.
_CTRL = re.compile("[\x00-\x1f\x7f-\x9f\u061c\u200e\u200f\u2028-\u202e\u2066-\u2069\ud800-\udfff]")


def safe(s) -> str:
    """Make repo-controlled text printable: no escape codes, fake output lines or reordered text."""
    return _CTRL.sub(lambda m: "\\x%02x" % ord(m.group()), str(s))
