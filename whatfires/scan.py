"""Walk a folder and list everything in it that can make code run.

Nothing here executes, imports or evaluates anything from the scanned folder.
Files are only read as text, size-capped, and never through a symlink that leaves the folder.
"""
from __future__ import annotations

import html
import json
import os
import re
import stat
from bisect import bisect_right
from functools import partial
from pathlib import Path

try:
    import tomllib
except ImportError:  # Python 3.10
    tomllib = None

from .model import Finding, Report, SEV_RANK
from .shell import command_runs_download, runs_download
from .text import _SHELLS, MAX_READ, SHOWS_NOTHING, DOWNLOADS_SOMETHING, analyze_text, clip, downloads, what_a_module_does, find_command, find_key, find_line, line_at, load_jsonc, long_hidden_lines, safe
from .workflows import _children, _lines, risky_checkouts

SKIP_DIRS = {"node_modules", ".git", ".hg", ".svn", "venv", ".venv", "__pycache__", "target",
             "dist", "build", "vendor", "third_party", ".next", ".tox", "site-packages", ".mypy_cache", "Pods", ".gradle"}

NPM_HOOKS = ("preinstall", "install", "postinstall", "prepare", "prepublish", "preprepare", "postprepare",
             "predependencies", "dependencies", "postdependencies",  # npm, when an install changed node_modules
             "pnpm:devPreinstall")  # pnpm, before it installs anything
RUN_HOOKS = ("prestart", "start", "poststart", "predev", "dev", "prebuild", "build", "postbuild",
             "pretest", "test", "posttest", "serve", "preserve", "watch", "prepack", "postpack")

CONFIG_NAMES = re.compile(
    r"^(?:(?:webpack|rollup|jest|babel|tailwind|karma|esbuild|gulpfile|gruntfile)[\w.-]*|"
    r"(?:next|vite|postcss|eslint|prettier|nuxt|svelte|astro|craco|metro|vue|cypress|playwright|vitest|tsup|truffle|hardhat|rspack)"
    r"[\w.-]*config[\w.-]*)(?<!\.d)\.(?:c|m)?[jt]s$|"
    r"^(?:\.eslintrc|\.prettierrc|\.babelrc)\.(?:c|m)?js$", re.I)

# A package.json dependency that npm does not take from the registry. "user/repo" is short for GitHub.
NOT_REGISTRY = re.compile(r"git\+|git://|https?://|ssh://|[\w.-]+@[\w.-]+:|(?:github|gitlab|bitbucket|gist|file|link):|"
                          r"\.{0,2}/|~/|[\w.-]+/[\w.-]+(?:#|$)|[^:]+\.(?:tgz|tar|tar\.gz)$", re.I)

PYPI = ("pypi.org", "pypi.python.org")
# Both spellings of a dependency from a URL: "git+https://..." and "name[extra] @ https://...". Not file: ones, which
# `pip freeze` writes in some setups.
PIP_URL = re.compile(r"(?:(?:-[erc]|--(?:editable|requirement|constraint))[\s=]*)?(?:[\w.-]+\s*(?:\[[^\]]*\]\s*)?@\s*)?"
                     r"['\"]?(?:(?:git|hg|svn|bzr)\+[a-z]|https?://|git://)", re.I)
# Options that say where packages come from. One line can hold several, and pip takes short forms such as --extra-index.
PIP_INDEX = re.compile(r"(?:^|(?<=\s))(--(?:i|py|ex|f|t)[a-z-]*|-[if])[\s=]*(\S*)")

DISGUISE_MAGIC = {
    ".png": (b"\x89PNG",), ".jpg": (b"\xff\xd8",), ".jpeg": (b"\xff\xd8",), ".gif": (b"GIF8",),
    ".ico": (b"\x00\x00\x01\x00", b"\x00\x00\x02\x00", b"\x89PNG"), ".webp": (b"RIFF",),
    ".woff": (b"wOFF",), ".woff2": (b"wOF2",), ".ttf": (b"\x00\x01\x00\x00", b"true", b"ttcf"),
    ".otf": (b"OTTO", b"\x00\x01\x00\x00"), ".eot": (), ".mp3": (b"ID3", b"\xff\xfb", b"\xff\xf3"),
    ".mp4": (), ".pdf": (b"%PDF",),
}

AI_TEXT_FILES = ("AGENTS.md", "CLAUDE.md", "GEMINI.md", ".cursorrules", ".windsurfrules",
                 ".github/copilot-instructions.md")
AI_TEXT_LOWER = {name.lower() for name in AI_TEXT_FILES}
# Names of the project folder in commands of AI tools and editors: "$CLAUDE_PROJECT_DIR"/x.sh
_PROJECT_DIR = re.compile(r'("?)\$(?:\{(?=[^}]{0,300}\}))?(?:(?:CLAUDE|CURSOR|GEMINI)_PROJECT_DIR|(?:containerW|w)orkspaceFolder|PWD)(?::-[^}"$]{0,300})?\}?("?)[/\\]')
# Settings that send traffic elsewhere, or run code in other programs
_RISKY_ENV = re.compile(r"(?i:https?_proxy|all_proxy)$|(?:\w*BASE_URL|NODE_OPTIONS|LD_PRELOAD|DYLD_INSERT_LIBRARIES|BASH_ENV|"
                        r"GIT_SSH(?:_COMMAND)?|GIT_EXTERNAL_DIFF|NODE_TLS_REJECT_UNAUTHORIZED|PYTHONSTARTUP|PERL5OPT|RUBYOPT)$")


# Mostly about memory. A list of what is fine, because there are many ways to write one that loads code: --experimental_loader
_FINE_NODE_OPTIONS = re.compile(r"(?:\s*(?:\$\{?NODE_OPTIONS(?::-)?\}?|--(?:max[-_](?:old|semi)[-_]space[-_]size(?:[-_]percentage)?(?:[= ]\d+)?|"
                                r"(?:no|trace|disallow|throw|unhandled)-[\w-]+(?:=[\w-]+)?|enable-source-maps|expose[-_]gc|"
                                r"openssl-legacy-provider|use-(?:openssl|system|bundled)-ca|stack-trace-limit=\d+|dns-result-order=\w+|"
                                r"max-http-header-size=\d+|preserve-symlinks(?:-main)?|experimental-specifier-resolution=\w+|"
                                r"experimental-(?!loader|config|default|sea|policy)[a-z-]+))"
                                r"(?=\s|$))*\s*")


def risky_env(env) -> list:
    return [(k, v) for k, v in env.items() if _RISKY_ENV.match(k) and (
        k != "NODE_OPTIONS" or not _FINE_NODE_OPTIONS.fullmatch(str(v).strip().strip("'\"")))] if isinstance(env, dict) else []


def with_args(h) -> str:
    args = h.get("args")
    return " ".join(map(str, [h["command"], *(args if isinstance(args, list) else [])]))


def args_line(text, h) -> int:
    """The line of a command with its arguments in a list: that of the longest of them, which says the most."""
    return find_command(text, max(map(str, [h["command"], *(h["args"] if isinstance(h.get("args"), list) else [])]), key=len))


COMPOSER_AUTO = ("pre-install-cmd", "post-install-cmd", "pre-autoload-dump", "post-autoload-dump", "post-root-package-install",
                 "post-create-project-cmd", "pre-operations-exec")
AI_TEXT_NAMES = {name.rsplit("/", 1)[-1] for name in AI_TEXT_LOWER}
# Always suspicious: bidi controls and Unicode "tag" characters. Zero-width characters only count
# when they sit between plain ASCII (emoji and Indic scripts use them legitimately).
INVISIBLE = re.compile("[\u202a-\u202e\u2066-\u2069\U000e0000-\U000e007f]|(?<=[\x20-\x7e])[\u200b-\u200d\u2060\u2062\u2063](?=[\x20-\x7e])")


# Files at the top of a repo that run something when it is opened or installed. They are read whatever else is in there.
ALWAYS = (".vscode/tasks.json", ".vscode/settings.json", ".vscode/mcp.json", ".claude/settings.json", ".claude/settings.local.json", ".mcp.json",
          ".cursor/mcp.json", ".cursor/hooks.json", ".gemini/settings.json", ".codex/config.toml", ".devcontainer/devcontainer.json", ".devcontainer.json",
          "package.json", ".npmrc", ".yarnrc.yml", ".yarnrc", ".pnpmfile.cjs", "binding.gyp", "composer.json", "setup.py", "pyproject.toml",
          "requirements.txt", ".envrc", ".mise.toml", "mise.toml", ".gitmodules", "AGENTS.md", "CLAUDE.md", "GEMINI.md", ".cursorrules")
# Folders that hold the settings of the project around them, whose commands start in that project
CONFIG_DIRS = (".vscode", ".claude", ".cursor", ".gemini", ".devcontainer", ".codex", ".config")

IGNORE_FILE = ".whatfires-ignore"
# One command can name thousands of files. Look for this many, and read this many, then say that there are more.
MAX_NAMES = 200
MAX_FOLLOW = 50
MAX_LOOKUPS = 50_000  # names of loaded files to look for, in all
MAX_SAME = 1000  # findings of one kind in one file: 900,000 of them kept the report busy for minutes


_JS_IMPORT = re.compile(r"(?:\brequire\s{0,9}\(\s{0,9}|\bfrom\s{0,9}|\bimport\s{0,9}\(?\s{0,9})['\"](\.{1,2}/[^'\"\n]{1,300})['\"]")
_PY_IMPORT = re.compile(r"^[ \t]*(?:from[ \t]+(\.{0,2}[\w.]{0,300})[ \t]+import[ \t]+\(?([\w, \t]{0,500})|import[ \t]+([\w., \t]{1,500}))", re.M)
_SH_SOURCE = re.compile(r"(?:^|[\s;&|])(?:\.|source|(?:ba|z|da|k)?sh|node|python3?)[ \t]+['\"]?(?:\$\{?\w{1,50}\}?/|\$\([^()\n]{1,200}\)/)?(\.{0,2}/?\w[\w./-]{0,300}\.(?:sh|bash|js|cjs|mjs|py))\b", re.M)


def host(url: str) -> str:
    """Host name of a URL. Looking for the name anywhere in the URL is not enough: registry.npmjs.org.evil.com."""
    url = url.replace("\t", "")  # URL parsers drop tabs
    m = re.match(r"['\"]?(?:[a-z][a-z0-9+.-]*:)?//(?:[^/?#\s]*@)?([^/?#:\s'\"]+)", url, re.I)
    return m.group(1).lower() if m else ""


_GIT_SECTION = re.compile(r'[^\S\n]*\[((?:[^\]"\n]|"(?:\\.|[^"\\\n])*")*)\]')
_GIT_KEY = re.compile(r"[^\S\n]*([\w.-]+)[ \t\r]*=")
_GIT_VALUE = re.compile(r'\\\r?\n|\\.|["#;\n]|[^\\"#;\n]+')


def git_settings(text: str):
    """Yield (line number, section, key, value, text) of each setting, read the way git does it: quotes, escapes,
    comments, `[core] key = x` on one line, and a value that goes on after a backslash."""
    text = text.removeprefix("\ufeff")
    n, section, start, pos = 1, "", 0, 0
    while pos < len(text):
        m = _GIT_SECTION.match(text, pos)
        if m:
            section, pos = m.group(1).strip().lower(), m.end()
            continue
        m = _GIT_KEY.match(text, pos)
        if m:
            out, quoted = [], False
            pos = m.end()
            for tok in _GIT_VALUE.finditer(text, pos):
                t = tok.group()
                if t == "\n" or t in "#;" and not quoted:
                    break
                pos = tok.end()
                if t == '"':
                    quoted = not quoted
                elif t[0] != "\\":
                    out.append(t)
                elif "\n" not in t:
                    out.append({"n": "\n", "t": "\t"}.get(t[1], t[1]))
            yield n, section, m.group(1).lower(), "".join(out).strip(" \t\r"), text[start:pos].strip()
        end = text.find("\n", pos)
        pos = end + 1 if end >= 0 else len(text)
        n += text.count("\n", start, pos)
        start = pos


class Scanner:
    def __init__(self, root: str, max_files: int = 20000, use_ignore_file: bool = False):
        self.root = Path(root).resolve()
        self.max_files = max_files
        self.use_ignore_file = use_ignore_file
        self.report = Report(root=safe(self.root))
        self._text_cache: dict = {}
        self._cached = 0  # characters in it
        self._count: dict = {}  # findings so far for (severity, rule, path)
        self._targets: dict = {}  # these three save work when thousands of commands start the same scripts
        self._script_reasons: dict = {}
        self._npm_scripts: dict = {}
        self._behind: dict = {}
        self._loads: dict = {}
        self._does: dict = {}
        self._lookups = 0
        self._workspaces: set = set()  # package.json files in skipped folders that were looked at
        self._links: dict = {}  # rel path of a symlink -> the regular file inside the root it points to

    # ----- plumbing --------------------------------------------------------
    def rel(self, p: Path) -> str:
        return p.relative_to(self.root).as_posix()

    def read(self, rel: str, report_large: bool = True):
        """Text of a file inside the root, or None. Never follows symlinks out of the root."""
        if rel in self._text_cache:
            return self._text_cache[rel]
        p = self._links.get(rel) or self.root / rel
        text = None
        try:
            st = os.lstat(p)
            if stat.S_ISREG(st.st_mode):
                if st.st_size <= MAX_READ:
                    text = p.read_bytes().decode("utf-8", "replace")
                elif report_large:
                    self.add("medium", "open", "too-large", "file is too large to inspect", rel, 0,
                             f"{st.st_size:,} bytes; a huge file in an auto-run place can hide a payload. Read it by hand")
        except FileNotFoundError:
            pass
        except OSError as exc:
            self.unreadable(rel, exc)
        if self._cached > 50_000_000:  # 1,500 big scripts needed 1.4 GB
            self._text_cache.clear()
            self._cached = 0
        self._text_cache[rel] = text
        self._cached += len(text or "")
        return text

    def head(self, p: Path, size: int) -> bytes:
        """The first bytes of a file inside the root. It can be a huge one."""
        try:
            with open(self.link_target(p) or os.devnull, "rb") as f:
                return f.read(size)
        except OSError as exc:
            self.unreadable(self.rel(p), exc)
            return b""

    def unreadable(self, rel, exc):
        """What we cannot open can still run, e.g. for another user, so do not keep quiet about it."""
        self.add("medium", "open", "unreadable", "could not be opened, so it was not checked", rel, 0,
                 f"{exc.strerror or type(exc).__name__}; the result is incomplete")

    def folder_unreadable(self, exc):
        if isinstance(exc, FileNotFoundError):
            return
        rel = os.path.relpath(exc.filename, self.root) if exc.filename else "."
        self.unreadable(rel.replace(os.sep, "/")[:300], exc)

    def link_target(self, p: Path):
        """The regular file inside the root that symlink p ends at, or None."""
        try:
            t = p.resolve(strict=True)
            t.relative_to(self.root)
            return t if stat.S_ISREG(os.lstat(t).st_mode) else None
        except (ValueError, OSError, RuntimeError):
            return None

    def add(self, sev, when, rule, title, path, line=0, detail="", snippet=""):
        n = self._count[sev, rule, path] = self._count.get((sev, rule, path), 0) + 1
        if n > MAX_SAME:
            return
        if callable(line):  # looked up only now: 45,000 searches in one big file take a while
            line = line()
        self.report.findings.append(
            Finding(sev, when, rule, safe(title), safe(path), line, safe(detail), safe(clip(snippet, 160))))

    def js(self, rel, text):
        """Parse JSON/JSONC from an auto-run file. If that is impossible, say so loudly."""
        data = load_jsonc(text)
        if isinstance(data, dict):
            return data
        if text.strip():
            self.add("medium", "open", "unparsed", "could not parse this config file", rel, 0,
                     "tools may still read it more leniently than this scanner; read it by hand before trusting the folder")
        return None

    def reasons_for(self, cmd, from_path):
        """(reasons, notes): what a command does, following it into the scripts and files of the repo that it starts."""
        reasons, notes, seen, queue = analyze_text(cmd), [], set(), [(cmd, 0)]
        for sub_cmd, depth in queue:  # grows while we follow `npm run x`
            for target in self.script_targets(sub_cmd, from_path, depth):
                if target in seen:
                    continue
                seen.add(target)
                if target is None or len(seen) > MAX_FOLLOW:
                    return reasons + [("medium", "starts so many files or scripts that not all of them were read")], notes
                if target.startswith("npm:"):
                    queue.append((target[4:], depth + 1))
                    reasons += analyze_text(target[4:])
                    continue
                found = self.script_reasons(target)
                if os.path.splitext(target.lower())[1] in DISGUISE_MAGIC and any(
                        target.endswith(os.path.normpath(m.group(2)).replace(os.sep, "/")) for m in self._RUNNER.finditer(sub_cmd)):
                    reasons.append(("high", f"starts {target}, a font, image or media file, as a program"))
                if found is not None:
                    reasons += found
                    notes.append(f"runs {target}")
        return reasons, notes

    def script_reasons(self, target):
        """What a file of the repo does when it is started, or None if it cannot be read or is empty."""
        if target not in self._script_reasons:
            body = self.read(target)
            found = body and analyze_text(body, target) + [(sv, w) for _, sv, w in long_hidden_lines(body, blobs=False)]
            self._script_reasons[target] = [(sv, f"{target}: {w}") for sv, w in found] if found or body else None
        return self._script_reasons[target]

    def behind(self, script):
        """More about a script that runs without being asked: does it download, and does a file that it loads do something bad?"""
        if script not in self._behind:
            body = self.read(script) or ""
            out = [("medium", f"{script}: {DOWNLOADS_SOMETHING}")] if downloads(body) else []
            seen, queue = {script}, [(script, 0)]
            for name, depth in queue:
                for file in self.loaded_files(name) if depth < 2 and len(seen) < 30 else ():
                    if file not in seen and len(seen) < 30:
                        seen.add(file)
                        queue.append((file, depth + 1))
                        if file not in self._does:
                            self._does[file] = [("high", f"{file}: {w}") for w in what_a_module_does(self.read(file) or "", file)]
                        out += self._does[file]
            self._behind[script] = out
        return self._behind[script]

    def loaded_files(self, name):
        """Files of the repo that a script loads: require("./x"), import "./x", import x, . ./x.sh"""
        if name in self._loads:
            return self._loads[name]
        body, ext, out = self.read(name) or "", os.path.splitext(name.lower())[1], self._loads.setdefault(name, [])
        endings = ("", ".js", ".cjs", ".mjs", ".ts", "/index.js")
        folder = (self.root / name).parent
        starts = (folder,)
        if ext == ".py":
            names, endings = [], (".py", "/__init__.py")
            for m, _ in zip(_PY_IMPORT.finditer(body), range(MAX_NAMES)):
                if m.group(1):  # from a.b import c: a/b.py, a/b/__init__.py, a/b/c.py
                    module = m.group(1).strip(".").replace(".", "/")
                    names += [module] + [f"{module}/{x}".strip("/") for x in re.findall(r"(?:^|,)\s*(\w+)", m.group(2))[:20]]
                else:
                    names += [x.replace(".", "/") for x in re.findall(r"(?:^|,)\s*([\w.]+)", m.group(3))[:20]]
        elif ext in (".sh", ".bash", ".zsh"):
            names = [m.group(1) for m, _ in zip(_SH_SOURCE.finditer(body), range(MAX_NAMES))]
            starts = (folder, self.root)
        else:
            names = [m.group(1) for m, _ in zip(_JS_IMPORT.finditer(body), range(MAX_NAMES))]
        for one in dict.fromkeys(n for n in names if n):
            if self._lookups > MAX_LOOKUPS:
                break
            self._lookups += len(starts) * len(endings)
            hit = next((hit for start in starts for suf in endings for hit in [self.repo_file(start, one + suf)] if hit), None)
            if hit:
                out.append(hit)
        return out

    def entry(self, base, when, rule, title, path, cmd, text="", extra_detail="", line=0):
        """Report one auto-run entry point; severity = max(base, what the command does)."""
        reasons, notes = self.reasons_for(cmd, path)
        if when in ("open", "install"):
            more = [("medium", DOWNLOADS_SOMETHING)] if downloads(cmd) else []
            more += [r for note in notes for r in self.behind(note.removeprefix("runs "))]
            reasons += [(sv, w) for sv, w in more if sv == "high" or not any("downloads " in have for _, have in reasons)]
        sev = base
        for sv, _ in reasons:
            if SEV_RANK[sv] > SEV_RANK[sev]:
                sev = sv
        parts = ([extra_detail] if extra_detail else []) + notes[:1] + list(dict.fromkeys(w for _, w in reasons))
        self.add(sev, when, rule, title, path, line or (partial(find_command, text, cmd) if text else 0), "; ".join(parts), cmd)

    _RUNNER = re.compile(r"(?:^|[\s;&|(])(?:node|python[\d.]*|sh|bash|zsh|ruby|perl|php|deno|bun|tsx|ts-node)\s+(?:-[\w-]+\s+)*(['\"]?)([^\s'\";&|]+)\1")

    # a file in the repo that is the command itself: ./x.sh, scripts/x.sh, a && ./x.sh, . ./x.sh
    _DIRECT = re.compile(r"(?:^|[;&|(\n`]|(?<![^\s;&|(])(?:source|exec|sudo|env|time|then|do|else|[.!{])\s)[^\S\n]*(?:\w+=[^\s;&|]{0,300}\s+)*"
                         r"(?:(['\"])([\w.-]+/[^\s;&|'\"]+)\1|([\w.-]+/[^\s;&|'\")`]+))")

    def script_targets(self, cmd, from_path, depth=0):
        """Repo files (or `npm:<script body>`) a command would run; None at the end if there are too many. Never leaves the root."""
        key = (cmd, from_path, depth < 2)
        if key in self._targets:
            return self._targets[key]
        out = []
        cmd = _PROJECT_DIR.sub(lambda m: ("" if m.group(2) else m.group(1)) + "./", cmd)
        base = (self.root / from_path).parent
        above = next((i for i, part in enumerate(from_path.split("/")[:-1]) if part.lower() in CONFIG_DIRS), None)
        home = base if above is None else self.root.joinpath(*from_path.split("/")[:above])  # also for .devcontainer/a/
        cd = re.search(r"\bcd\s+(['\"]?)([^\s;&|'\"]+)\1\s*(?:&&|;)", cmd)
        starts = list(dict.fromkeys((home, self.root, base)))
        if cd:
            starts = [start / cd.group(2) for start in starts] + starts
        cands = [m.group(2) for m in self._RUNNER.finditer(cmd)]
        rust = from_path.lower().endswith(".rs")  # its "(" is a call, not a subshell
        # what a variable is set to in front of a program says nothing about its name
        short = re.sub(r"(\w=)(?:'[^']*'|\"[^\"$`]*\"|[^\s;&|'\"$`]{100,})", r"\1x", cmd)
        cands += [m.group(2) or m.group(3) for m in self._DIRECT.finditer(short)
                  if not rust or short.endswith("Command::new(", 0, m.start() + 1)]
        cands = [c for c in dict.fromkeys(cands) if not c.startswith(("-", "/", "~")) and "://" not in c]
        for cand in cands[:MAX_NAMES]:
            hit = next((hit for start in starts for suf in ("", ".js", ".cjs", ".mjs", ".ts", ".py", ".sh", "/index.js")
                        for hit in [self.repo_file(start, cand + suf)] if hit), None)
            if hit and hit not in out:
                out.append(hit)
        names = []
        if depth < 2:
            names = list(dict.fromkeys(re.findall(r"\b(?:npm|pnpm|yarn|bun)\s+(?:run(?:-script)?\s+)?([\w:.-]+)", cmd)))
            own = [self.root / from_path] if from_path.lower().endswith("package.json") else []
            tables = [self.npm_scripts(pj) for pj in (*own, home / "package.json", self.root / "package.json")]
            for name in names[:MAX_NAMES]:
                body = next((t[name] for t in tables if isinstance(t.get(name), str)), None)
                if body is not None:
                    out.append("npm:" + body)
        if max(len(cands), len(names)) > MAX_NAMES:
            out.append(None)
        self._targets[key] = out
        return out

    def repo_file(self, start, name):
        """Relative path of the regular file `name` in folder `start`, if it is inside the root."""
        path = os.path.join(start, name)
        if self.other_computer(path):
            return None
        try:
            return self.rel(Path(path).resolve()) if os.path.isfile(path) else None
        except (ValueError, OSError, RuntimeError):
            return None

    def other_computer(self, path):
        """Even looking at "\\\\server\\share\\x.js" makes Windows log in to that server. Also true for other drives."""
        return os.path.splitdrive(path)[0].lower() != os.path.splitdrive(self.root)[0].lower()

    def npm_scripts(self, pj):
        if pj not in self._npm_scripts:
            body = self.read(self.rel(pj)) if pj.is_file() and not pj.is_symlink() else None
            data = load_jsonc(body) if body else None
            scripts = data.get("scripts") if isinstance(data, dict) else None
            self._npm_scripts[pj] = scripts if isinstance(scripts, dict) else {}
        return self._npm_scripts[pj]

    def run(self) -> Report:
        if not self.root.is_dir():
            raise NotADirectoryError(str(self.root))
        files = []
        self._bare = []  # folders that look like a bare git repository
        self._git = []  # .git folders, or .git files that point to one
        SYMLINK_NAMES = (".vscode", ".claude", ".cursor", ".devcontainer", ".husky", ".gemini", ".mcp.json",
                         "tasks.json", "settings.json", "package.json", ".npmrc", ".envrc", "setup.py", "agents.md", "claude.md")  # lower case
        truncated = False

        def look_at(p):
            """Add a file to the list, if it is one to read."""
            fn = p.name
            try:
                mode = os.lstat(p).st_mode
            except OSError:
                return
            if stat.S_ISLNK(mode):
                if fn.lower() in ("agents.md", "claude.md"):
                    try:  # CLAUDE.md -> AGENTS.md inside the repo is a common, harmless setup
                        tgt = p.resolve()
                        tgt.relative_to(self.root)
                        if tgt.is_file() and tgt.name.lower() in AI_TEXT_NAMES:
                            return
                    except (ValueError, OSError, RuntimeError):
                        pass
                # git keeps symlinks, and npm, VS Code and the rest read straight through them.
                # A link to a file inside the repo is scanned under the link's own name.
                target = self.link_target(p)
                if fn.lower() in SYMLINK_NAMES or fn.lower().endswith(".code-workspace"):
                    self.add("medium", "open", "symlink", f"{fn} is a symlink", self.rel(p), 0,
                             "an editor or tool may follow it; " + ("check where it points" if target else
                             "it was not scanned. Check where it points"))
                elif target is None and self.rel(p).lower().endswith((
                        "devcontainer.json", ".claude/settings.local.json", ".cursor/mcp.json", ".cursor/hooks.json",
                        ".vscode/mcp.json")):
                    # a link inside the repo is scanned like the file itself, so only this case needs a word
                    self.add("medium", "open", "symlink", f"{fn} is a symlink to something outside this folder, or to nothing",
                             self.rel(p), 0, "an editor or tool may follow it; it was not scanned. Check where it points")
                if target is None:
                    return
                self._links[self.rel(p)] = target
            elif not stat.S_ISREG(mode):
                return  # FIFOs, sockets, devices: never open them
            files.append(p)
        for dirpath, dirnames, filenames in os.walk(self.root, onerror=self.folder_unreadable, followlinks=False):
            # dot-folders first: that is where editors and AI tools keep auto-run config
            dirnames[:] = sorted((d for d in dirnames if d not in SKIP_DIRS), key=lambda d: (not d.startswith("."), d))
            if "HEAD" in filenames and ({"objects", "refs"} <= set(dirnames) or "commondir" in filenames):
                self._bare.append(Path(dirpath))
            if ".git" in filenames or os.path.lexists(os.path.join(dirpath, ".git")):
                self._git.append(Path(dirpath, ".git"))
            for d in list(dirnames):
                dp = Path(dirpath) / d
                if os.path.islink(dp):  # Path.is_symlink() raises when a path is too long
                    dirnames.remove(d)
                    if d.lower() in SYMLINK_NAMES:
                        self.add("medium", "open", "symlink", f"{d} is a symlink", self.rel(dp), 0,
                                 "an editor or tool may follow it; it was not scanned. Check where it points")
            for fn in sorted(filenames):
                look_at(Path(dirpath) / fn)
                if len(files) >= self.max_files:
                    truncated = True
                    break
            if truncated:
                break
        if truncated:
            have = set(files)
            for name in (*ALWAYS, *(fn for fn in os.listdir(self.root) if fn.lower().endswith(".code-workspace"))):
                p = self.root / name
                if p not in have and os.path.lexists(p) and not os.path.islink(p.parent):
                    look_at(p)
            self.report.notes.append(f"stopped after {self.max_files} files; the result is INCOMPLETE")
            self.add("medium", "open", "truncated", "scan stopped early: too many files", ".", 0,
                     f"only the first {self.max_files} files were looked at, and the settings at the top of the folder. Do not treat the result as clean")
        self.report.files_seen = len(files)
        rels = [self.rel(p) for p in files]
        self._files = set(rels)

        for rel in rels:
            try:
                self.dispatch(rel)
            except (RecursionError, MemoryError, Exception) as exc:  # a hostile file must not hide the others
                self.add("medium", "open", "scan-error", "could not analyse this file", rel, 0,
                         f"{type(exc).__name__}; read it by hand")

        try:
            self.git_internals()
        except OSError as exc:
            self.add("medium", "shell", "scan-error", "could not look into .git", ".git", 0, type(exc).__name__)
        for (sev, rule, path), n in self._count.items():
            if n > MAX_SAME:
                self.report.notes.append(safe(f"{path}: {n - MAX_SAME:,} more {sev} findings of the kind {rule} are not listed"))
        if self._lookups > MAX_LOOKUPS:
            self.add("medium", "install", "truncated", "scripts load so many files that not all of them were read", ".", 0, "the result is incomplete")
        self.ignore_known()
        self.report.findings.sort(key=lambda f: (-SEV_RANK[f.severity], f.path, f.line))
        return self.report

    def ignore_known(self):
        """Leave out findings listed in the ignore file. Off by default: a hostile repo can ship one too."""
        if not os.path.lexists(self.root / IGNORE_FILE):
            return
        if not self.use_ignore_file:
            self.report.notes.append(f"{IGNORE_FILE} was not used; add --use-ignore-file if this is your own repo")
            return
        text = self.read(IGNORE_FILE, report_large=False)
        if text is None:
            self.report.notes.append(f"{IGNORE_FILE} could not be read, so nothing was ignored")
            return
        lines = (safe(line.strip()) for line in text.removeprefix("\ufeff").splitlines())
        entries = dict.fromkeys(line for line in lines if line and not line.startswith("#"))
        kept, used = [], set()
        for f in self.report.findings:
            key = f"{f.rule}:{f.path}"
            if key in entries:
                used.add(key)
            else:
                kept.append(f)
        self.report.ignored = len(self.report.findings) - len(kept)
        self.report.findings = kept
        self.report.notes.append(f"{self.report.ignored} finding(s) ignored by {IGNORE_FILE}")
        unused = [e for e in entries if e not in used]
        self.report.notes.extend(f"{IGNORE_FILE}: nothing matches {clip(e, 200)}" for e in unused[:20])
        if len(unused) > 20:
            self.report.notes.append(f"{IGNORE_FILE}: {len(unused) - 20} more entries match nothing")

    def dispatch(self, rel):
        if True:
            # macOS and Windows open PACKAGE.JSON when a tool asks for package.json, so ignore case.
            low = rel.lower()
            base = low.rsplit("/", 1)[-1]
            shown = rel.rsplit("/", 1)[-1]
            if low.endswith(".vscode/tasks.json"):
                self.vscode_tasks(rel)
            elif low.endswith(".vscode/settings.json") or low.endswith(".code-workspace"):
                self.vscode_settings(rel)
            elif base == "package.json" and "node_modules" not in rel:
                self.package_json(rel)
            elif base in (".npmrc",):
                self.npmrc(rel)
            elif base == ".yarnrc.yml":
                self.yarnrc(rel)
            elif base == ".yarnrc":
                self.yarnrc_classic(rel)
            elif base == "binding.gyp":
                self.node_gyp(rel)
            elif base in (".pnpmfile.cjs", "pnpmfile.js"):
                self.entry("medium", "install", "pnpmfile", f"{shown} is loaded and run by every pnpm install", rel,
                           self.read(rel) or "", "", "it is plain JavaScript and is not listed in package.json scripts")
            elif low.endswith("devcontainer.json"):
                self.devcontainer(rel)
            elif low.endswith(".claude/settings.json") or low.endswith(".claude/settings.local.json"):
                self.claude_settings(rel)
            elif base in (".mcp.json",) or low.endswith((".cursor/mcp.json", ".vscode/mcp.json")):
                self.mcp(rel)
            elif low.endswith(".gemini/settings.json"):
                self.gemini_settings(rel)
            elif low.endswith(".codex/config.toml"):
                self.codex(rel)
            elif low.endswith(".cursor/hooks.json"):
                self.cursor_hooks(rel)
            elif base == ".envrc":
                self.envrc(rel)
            elif re.search(r"(?:^|/)\.?mise(?:\.local|/config|/config\.local|/conf\.d/[^/]+)?\.toml$", low):
                self.mise(rel)
            elif base == "setup.py":
                self.setup_py(rel)
            elif shown in ("sitecustomize.py", "usercustomize.py") or shown.endswith(".pth"):  # Python checks the case
                self.python_autoload(rel)
            elif base in ("requirements.txt", "pipfile") or base.startswith("requirements") and base.endswith(".txt"):
                self.requirements(rel)
            elif base == "pyproject.toml":
                self.pyproject(rel)
            elif base == ".pre-commit-config.yaml":
                self.precommit(rel)
            elif re.match(r"\.github/workflows/[^/]+\.ya?ml$", rel):
                self.workflow(rel)
            elif low.startswith(".husky/") and not low.startswith(".husky/_") and base not in ("husky.sh",):
                self.generic_script(rel, "commit", "husky", "Husky git hook")
            elif base == ".gitmodules":
                self.gitmodules(rel)
            elif base in ("build.rs",) or low.endswith(".cargo/config.toml") or low.endswith(".cargo/config"):
                self.cargo(rel)
            elif base == "composer.json":
                self.composer(rel)
            elif base.endswith(("proj", ".props", ".targets")):
                self.msbuild(rel)
            elif re.fullmatch(r"(?:.+[._-])?(?:dockerfile|containerfile)|(?:dockerfile|containerfile)[._-].+(?<!\.md)(?<!\.rst)(?<!\.txt)(?<!\.html)(?<!\.dockerignore)", base):
                self.dockerfile(rel)
            elif re.fullmatch(r"(?:docker-)?compose(?:[._-][\w.-]+)?\.ya?ml", base):
                self.compose(rel)
            elif base in ("makefile", "gnumakefile"):
                self.generic_script(rel, "build", "makefile", "Makefile")
            elif base in ("conftest.py",):
                self.generic_script(rel, "build", "conftest", "pytest conftest.py")
            elif CONFIG_NAMES.match(base):
                self.generic_script(rel, "build", "toolconfig", f"{shown} (executed by its tool)")
            elif base.endswith((".sh", ".bash", ".zsh", ".ps1", ".bat", ".cmd")):
                self.generic_script(rel, "build", "script", f"script {shown}")
            ext = os.path.splitext(base)[1]
            if ext in DISGUISE_MAGIC:
                self.disguised(rel, ext)
            if ext in (".js", ".cjs", ".mjs", ".ts", ".cts", ".mts", ".jsx", ".tsx", ".vue", ".svelte", ".py", ".sh", ".php", ".rb") and not self.is_vendored(rel):
                self.hidden_lines(rel)
            # AI tools read these in subfolders too
            if base in AI_TEXT_NAMES and (base != "copilot-instructions.md" or "/.github/" in "/" + low) or re.search(
                    r"(?:^|/)(?:\.cursor/rules|\.claude/commands|\.claude/agents)/", low):
                self.ai_text(rel)

    # ----- detectors -------------------------------------------------------
    @staticmethod
    def _docker_heredocs(instruction):
        """Yield simple unquoted heredoc operators, not strings or arithmetic shifts."""
        if "<<" not in instruction:
            return
        tokens = re.compile(r"""\\|['"]|\$\(\(|\(\(|[()]|<<<|<<-?""")
        delimiter = re.compile(r"""[ \t]*(?:(['"])([\w.-]+)\1|([\w.-]+))(?=$|[\s;|&<>])""")
        quote, arithmetic, pos = "", 0, 0
        while (token := tokens.search(instruction, pos)) is not None:
            word, pos = token.group(), token.end()
            if quote:
                if word == quote:
                    quote = ""
                elif word == "\\" and quote == '"':
                    pos += 1
                continue
            if word == "\\":
                pos += 1
            elif word in ("'", '"'):
                quote = word
            elif word in ("$((", "(("):
                arithmetic += 2
            elif arithmetic:
                if word == "(":
                    arithmetic += 1
                elif word == ")":
                    arithmetic -= 1
            elif word in ("<<", "<<-"):
                match = delimiter.match(instruction, pos)
                if match:
                    yield match[2] or match[3], word == "<<-"
                    pos = match.end()

    @staticmethod
    def _docker_instructions(text):
        """Read Dockerfile instructions, preserving the first line of continuations."""
        text = text.lstrip("\ufeff")
        lines = text.splitlines()
        # "# escape=`" on top, as in many Windows images, changes the character that makes a line go on
        directive = re.match(r"(?:[ \t]*#[ \t]*\w+[ \t]*=.*\n)*?[ \t]*#[ \t]*escape[ \t]*=[ \t]*`", text, re.I)
        goes_on = re.compile(r"(?:^|[^`])`$" if directive else r"(?:^|[^\\])\\$")
        # Index possible closing lines once, so each unmatched or repeated
        # marker doesn't trigger another search through the rest of the file.
        closers = {}
        if "<<" in text:
            for n, raw in enumerate(lines, 1):
                name = raw.lstrip("\t")
                if re.fullmatch(r"[\w.-]+", name):
                    closers.setdefault((name, True), []).append(n)
                    if raw == name:
                        closers.setdefault((name, False), []).append(n)
        parts = []
        skip_until = 0
        start = 0
        lines.append("")  # the last instruction can end in a backslash
        for n, raw in enumerate(lines, 1):
            if n <= skip_until:
                continue
            line = raw.strip()
            if n < len(lines):
                if not line or line.startswith("#"):
                    continue
                if not parts:
                    start = n
                continued = goes_on.search(line)
                parts.append(line[:-1] if continued else line)
                if continued:
                    continue
            instruction = " ".join(parts)
            parts = []
            # Heredoc bodies are not Dockerfile instructions. Only skip when
            # every opener has a corresponding closing line, in order.
            m = re.match(r"(?:ONBUILD\s+)?(RUN|ADD|COPY|ARG|ENV)\s+(.+)", instruction, re.I)
            if not m:
                continue
            kind = m.group(1).upper()
            args = m.group(2)
            if kind in ("RUN", "ADD", "COPY"):
                end = n
                for marker in Scanner._docker_heredocs(m.group(2)):
                    positions = closers.get(marker, ())
                    at = bisect_right(positions, end)
                    if at == len(positions):
                        break
                    end = positions[at]
                else:
                    skip_until = end  # the line that opens the heredoc can still run something itself
                    if kind == "RUN" and end > n and not (args.startswith("<<") and re.match(r"#!(?!.*sh\b)", lines[n])):
                        args = "\n".join([args, *lines[n:end]])
            if kind != "COPY":
                yield start, n, kind, args

    @staticmethod
    def _docker_script_line(rows, before):
        """(line, text) of the command in the lines of a heredoc that runs a download."""
        fallback, n = None, 0
        while n < len(rows):
            start, parts = n, [rows[n]]
            while re.search(r"[\\|]\s*$", parts[-1]) and n + 1 < len(rows):
                n += 1
                parts.append(rows[n])
            n += 1
            command = "\n".join(parts)
            if runs_download(command):
                return before + start + 1, re.sub(r"\\\n", " ", command)
            if fallback is None and re.search(r"\b(?:curl|wget)\b", command):
                fallback = before + start + 1, command
        return fallback or (before + 1, rows[0])

    def dockerfile(self, rel):
        text = self.read(rel) or ""
        name = rel.lower().rsplit("/", 1)[-1]
        if not re.fullmatch(r"(?:.+[._-])?(?:dockerfile|containerfile)", name) and not re.search(r"^[ \t]*FROM[ \t]+\S", text, re.I | re.M):
            return  # notes about a Dockerfile, a program that reads them
        values = {}  # of ARG and ENV

        def filled_in(s):
            return s if s.count("$") > 20 else re.sub(
                r"\$(?:\{(\w+)(?::?-([^}$]*))?\}|(\w+))", lambda m: values.get(m[1] or m[3], m[2] or m.group()), s)

        for line, last, instruction, body in self._docker_instructions(text):
            if instruction in ("ARG", "ENV"):
                values.update((k, v.strip("\"'")[:300]) for k, v in re.findall(r"""(?<!\w)(\w+)=("[^"]*"|'[^']*'|[^\s"']+)""", body))
                continue
            # BuildKit RUN/ADD flags precede the instruction's arguments.
            flags = re.match(r"(?:--[\w-]+(?:=\S+)?\s+)+", body)
            command = body[flags.end():] if flags else body
            if instruction == "RUN":
                # RUN <<EOF: the lines that follow are a shell script
                if command_runs_download("sh " + command if command.startswith("<<") else command):
                    first, *rows = command.split("\n")
                    if rows and not command_runs_download(first):
                        line, body = self._docker_script_line(rows, last)
                    self.add("medium", "build", "docker-download-pipe", "Docker build downloads and runs a script",
                             rel, line, "review and verify the downloaded script before running it", body)
                continue
            try:
                args = json.loads(command) if command.startswith("[") else None
            except (ValueError, RecursionError):
                args = None
            if not isinstance(args, list):
                args = [re.sub(r"""["']|\\(.)""", r"\1", word) for word in re.findall(r"""(?:[^\s"'\\]|"[^"]*"?|'[^']*'?|\\.)+""", command)]
            sources = [filled_in(a) for a in args[:-1] if isinstance(a, str)]
            remote = [a for a in sources if a.lower().startswith(("http://", "https://"))]
            if not remote:
                continue
            checksums = [filled_in(flag.split("=", 1)[1]) for flag in flags.group().split() if flag.startswith("--checksum=")] if flags else []
            git = re.fullmatch(r"[^#?]+\.git/?(?:\?([^#]*))?(?:#([^:]*)(?::.*)?)?", remote[0])
            if git and not checksums:  # https://example.com/x.git?tag=v1&checksum=<commit>
                checksums = re.findall(r"(?:^|&)(?:checksum|commit)=([^&]*)", git[1] or "")
            checksum = checksums[0] if len(checksums) == 1 and len(args) == 2 else ""
            if re.fullmatch(r"sha256:[0-9a-f]{64}", checksum) or git and (
                    re.fullmatch(r"[0-9a-f]{7,64}", checksum) or len(args) == 2 and re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", git[2] or "")):
                continue
            if checksum.startswith(("sha256:$", "$")):
                self.add("info", "build", "docker-remote-add", "Docker ADD fetches a remote file, and its checksum is a build argument",
                         rel, line, "the argument has no default in this file", body)
                continue
            self.add("medium", "build", "docker-remote-add", "Docker ADD fetches a git repository" if git else "Docker ADD fetches a remote file",
                     rel, line, "check the source and pin " + ("a commit" if git else "a verified checksum") + " where possible", body)

    def compose(self, rel):
        # The same bounded, indentation-based YAML reader as workflows.
        # Only direct service properties count; labels, environment values,
        # comments and literal blocks elsewhere are not service privilege.
        for key, block in _children(_lines(self.read(rel) or "")):
            if key != "services":
                continue
            for _, service in _children(block[1:]):
                for prop, lines in _children(service[1:]):
                    n, line = lines[0]
                    if prop == "privileged" and re.fullmatch(r"\s*(['\"]?)privileged\1\s*:\s*(['\"]?)true\2\s*", line, re.I):
                        self.add("high", "build", "compose-privileged", "Compose grants a container full privileges",
                                 rel, n, "remove privileged mode if the service does not need it", line)

    def vscode_tasks(self, rel):
        text = self.read(rel) or ""
        data = self.js(rel, text)
        if data is None:
            return
        self._tasks(rel, text, data)

    @staticmethod
    def _task_command(t):
        args = t.get("args") if isinstance(t.get("args"), list) else []
        cmd = " ".join(str(x) for x in [t.get("command", "")] + [
            a if isinstance(a, str) else a.get("value", "") if isinstance(a, dict) else str(a)
            for a in args])
        if t.get("type") in ("npm", "gulp", "grunt", "shell") and t.get("script") and not t.get("command"):
            cmd = f"npm run {t['script']}"
        for plat in ("windows", "osx", "linux"):
            p = t.get(plat)
            if isinstance(p, dict) and p.get("command"):
                pa = p.get("args") if isinstance(p.get("args"), list) else []
                cmd += " " + str(p["command"]) + " " + " ".join(str(a) for a in pa)
        return cmd.strip()

    @staticmethod
    def _task_deps(t):
        """Names of the tasks VS Code runs before this one."""
        deps = t.get("dependsOn")
        names = []
        for d in deps if isinstance(deps, list) else [deps]:
            if isinstance(d, dict):  # {"type": "npm", "script": "x"} or {"task": "label"}
                d = d.get("task") or (f"npm: {d['script']}" if d.get("script") else None)
            if isinstance(d, str) and d:
                names.append(d)
        return names

    def _tasks(self, rel, text, data):
        tasks = [t for t in data["tasks"] if isinstance(t, dict)] if isinstance(data.get("tasks"), list) else []
        by_label = {}  # label -> every task with it; which duplicate wins is up to VS Code, so keep all
        for t in tasks:
            names = {str(t[k]) for k in ("label", "taskName") if t.get(k)}
            if t.get("type") == "npm" and t.get("script"):
                names.add(f"npm: {t['script']}")  # the name VS Code gives an unlabelled npm task
            for name in names:
                by_label.setdefault(name, []).append(t)

        def label(t):
            return t.get("label") or t.get("taskName") or (
                f"npm: {t['script']}" if t.get("type") == "npm" and t.get("script") else "(unnamed task)")

        auto = [t for t in tasks if isinstance(t.get("runOptions"), dict) and t["runOptions"].get("runOn") == "folderOpen"]
        seen = {id(t) for t in auto}  # each task is reported once, so a dependency loop ends too
        followed = set()  # labels already looked up: thousands of tasks can share one label and depend on it
        why = "VS Code starts it once you trust the folder; versions from 2026 on ask one more time, until you say Allow once"
        queue = [(t, label(t), None) for t in auto]
        for t, first, parent in queue:  # grows while we walk the dependencies
            cmd = self._task_command(t)
            resolved, missing = False, []
            for name in dict.fromkeys(self._task_deps(t)):
                found = by_label.get(name, [])
                if not found and name.startswith("npm: "):  # VS Code offers package.json scripts as tasks
                    found = by_label[name] = [{"label": name, "type": "npm", "script": name[5:].split(" - ")[0]}]
                if not found:
                    missing.append(name)
                    continue
                resolved = True
                if name in followed:
                    continue
                followed.add(name)
                for dep in found:
                    if id(dep) not in seen:
                        seen.add(id(dep))
                        queue.append((dep, first, label(t)))
            if not cmd and resolved and not missing:
                continue  # it only groups other tasks, and those are reported themselves
            title = f'VS Code task "{label(t)}" runs automatically on folder open'
            if parent is not None:
                title += f' (dependsOn of "{first}"' + (f' via "{parent}")' if parent != first else ")")
            self.entry("medium", "open", "vscode-folderopen", title, rel, cmd, text,
                       why + (f"; also starts {clip(', '.join(missing), 80)}, not defined in this file" if missing else ""))
        for t in tasks:
            cmd = self._task_command(t)
            if id(t) not in seen and analyze_text(cmd):
                self.entry("info", "build", "vscode-task", f'VS Code task "{label(t)}" (manual)', rel, cmd, text)

    def vscode_settings(self, rel):
        text = self.read(rel) or ""
        data = self.js(rel, text)
        if not isinstance(data, dict):
            return
        if isinstance(data.get("tasks"), dict):  # .code-workspace can carry tasks
            self._tasks(rel, text, data["tasks"])
        if isinstance(data.get("settings"), dict):  # .code-workspace
            data = {**data, **data["settings"]}
        # Read in the source of VS Code: the first two have "application" scope since 2021, the third since 1.109
        # (February 2026), and git.path has "machine" scope, so a folder cannot set them.
        ignored = "VS Code ignores this in the settings of a folder; look at why it is here, and check other editors based on it"
        tries = {
            "security.workspace.trust.enabled": (False, f"tries to turn Workspace Trust off. {ignored}"),
            "security.workspace.trust.startupPrompt": ("never", f"tries to hide the Workspace Trust prompt. {ignored}"),
            "task.allowAutomaticTasks": ("on", "tries to start folder-open tasks without asking. That works in VS Code before 1.109 "
                                               "(February 2026), newer versions ignore it in the settings of a folder"),
        }
        for k, (val, why) in tries.items():
            if data.get(k) == val:
                self.add("medium", "open", "vscode-setting", f"{k} = {val!r}", rel, find_line(text, k), why)
        for k, v in data.items():
            if k == "python.defaultInterpreterPath" and isinstance(v, str) and "${workspace" in v and not re.search(r"\.?venv|\benv\b|\.conda", v):
                self.add("medium", "open", "vscode-setting-exec", "Python interpreter points to a file inside the repo", rel,
                         find_line(text, k), "VS Code will run it when it inspects the project", f"{k}: {v}")
            if isinstance(v, str) and (re.search(r"(?:executablePath|shellPath|nodePath|binPath)$", k, re.I) or k == "git.path"):
                if v.startswith(("./", "${workspaceFolder}", "${workspaceRoot}", "../")) or ("/" in v and not v.startswith(("/", "~", "$"))):
                    later = self._installed_later(rel, v)
                    self.add("medium" if k == "git.path" or later else "high", "open", "vscode-setting-exec", f"{k} points inside the repo", rel,
                             find_line(text, k), ignored if k == "git.path" else
                             "the program is not in the repo now, the package manager puts it there; an editor feature or extension can run it then" if later else
                             "an editor feature or extension can run a program that ships with the repo", f"{k}: {v}")
        for plat in ("osx", "linux", "windows"):
            prof = data.get(f"terminal.integrated.automationProfile.{plat}")
            if isinstance(prof, dict) and prof.get("path"):
                self.add("medium", "open", "vscode-terminal-profile", "custom automation terminal profile", rel,
                         find_line(text, f"automationProfile.{plat}"), "tasks run through a shell the repo chose", str(prof.get("path")))

    def _installed_later(self, rel, value):
        """Is this a program in a vendor/ or node_modules/ folder that does not come with the repo?"""
        path = re.sub(r"^\$\{workspace(?:Folder|Root)\}/?|^\./", "", value)
        m = re.match(r"((?:[\w@-][\w.@-]*/)*)(vendor|node_modules)/[\w.@/-]+$", path)
        if not m or ".." in path:
            return False
        # ${workspaceFolder} is the folder that was opened: the root, or the one with this .vscode
        for base in (self.root, *(self.root / rel).parents[:2]):
            try:
                names = os.listdir(base / m.group(1))
            except FileNotFoundError:
                continue
            except OSError:
                return False
            if m.group(2) in (n.lower() for n in names):
                return False
        return True

    def package_json(self, rel):
        text = self.read(rel) or ""
        data = self.js(rel, text)
        if not isinstance(data, dict):
            return
        scripts = data.get("scripts") if isinstance(data.get("scripts"), dict) else {}
        for name, cmd in scripts.items():
            if not isinstance(cmd, str):
                continue
            if name in NPM_HOOKS:
                self.entry("info", "install", "npm-lifecycle",
                           f'npm script "{name}" runs during {"pnpm" if name.startswith("pnpm:") else "npm"} install',
                           rel, cmd, text, line=find_key(text, name, "scripts"))
            elif name in RUN_HOOKS and self.reasons_for(cmd, rel)[0]:
                self.entry("info", "build", "npm-script", f'npm script "{name}"', rel, cmd, text,
                           line=find_key(text, name, "scripts"))
        sections = [(sect, data.get(sect), None) for sect in
                    ("dependencies", "devDependencies", "optionalDependencies", "peerDependencies", "overrides", "resolutions")]
        pnpm = data.get("pnpm")
        if isinstance(pnpm, dict):
            sections.append(("pnpm.overrides", pnpm.get("overrides"), None))
        for sect, deps, parent in sections:  # npm overrides can be nested
            if isinstance(deps, dict):
                where = f" in {sect}" if sect in ("overrides", "resolutions", "pnpm.overrides") else ""
                for dep, spec in deps.items():
                    if sect == "overrides" and isinstance(spec, dict):
                        sections.append((sect, spec, dep))
                        continue
                    if not isinstance(spec, str) or not NOT_REGISTRY.match(spec) or spec.startswith("https://registry.npmjs.org/"):
                        continue
                    if where and spec.startswith("$"):
                        continue
                    if dep == "." and parent:
                        dep = parent
                    line = partial(find_line, text, f'"{spec}"' if where else f'"{dep}"')
                    package = self.own_folder(rel, spec)
                    if package is not None:
                        self.add("info", "install", "npm-nonregistry-dep",
                                 f'dependency "{dep}"{where} is a folder of this repo' + ("" if package else " that is not here or has no package.json"), rel,
                                 line, "its scripts run when you install", f"{dep}: {spec}")
                        self.hidden_package(package)
                    else:
                        self.add("medium", "install", "npm-nonregistry-dep",
                                 f'dependency "{dep}"{where} is not from the npm registry', rel,
                                 line, "installed straight from a URL or path; its install scripts can run too", f"{dep}: {spec}")

        spaces = data.get("workspaces")
        spaces = spaces.get("packages") if isinstance(spaces, dict) else spaces
        for pattern in dict.fromkeys(p for p in spaces if isinstance(p, str)) if isinstance(spaces, list) else []:
            self.hidden_workspace(rel, pattern)

    def own_folder(self, rel, spec):
        """The package.json of a dependency that is a folder of this repo, "" if there is none, None if it is something else."""
        m = re.match(r"(?:file:|link:)?(\.{1,2}(?:/.*)?|(?<=:)[^/~].*)$", spec)
        if not m or re.search(r"^\\\\|^[a-z]:|\.(?:tgz|tar|gz)$", m.group(1), re.I):  # npm reads ".TGZ" as an archive too
            return None
        name = m.group(1).replace("\\", "/")
        path = os.path.normpath(os.path.join(self.root, os.path.dirname(rel), name))
        try:
            self.rel(Path(path)), self.rel(Path(path).resolve())
        except (ValueError, OSError, RuntimeError):
            return None
        return self.repo_file(path, "package.json") or (None if os.path.isfile(path) else "")

    def hidden_package(self, package):
        """Look at a package.json that is not looked at anyway, because its folder is skipped."""
        if package and package not in self._files and package not in self._workspaces:
            self._workspaces.add(package)
            self.package_json(package)

    def hidden_workspace(self, rel, pattern):
        """npm also runs the install scripts of a workspace in a folder that is skipped, such as vendor/ or build/."""
        base, _, last = pattern.removeprefix("./").rstrip("/").rpartition("/")
        if not SKIP_DIRS & set(pattern.split("/")):
            return
        home = os.path.join(self.root, os.path.dirname(rel), base)
        try:
            found = sorted(os.listdir(home))[:MAX_NAMES] if last in ("*", "**") else [last]
        except (OSError, ValueError):
            found = [last]
        for name in found:
            self.hidden_package(self.repo_file(home, name + "/package.json"))

    def npmrc(self, rel):
        text = (self.read(rel) or "").removeprefix("\ufeff")
        for n, line in enumerate(text.splitlines(), 1):
            line = re.sub(r"^\s*(['\"])(.*?)\1\s*=", r"\2=", line)  # npm also accepts "registry"=x
            m = re.match(r"\s*(@[\w-]+:)?registry\s*=\s*(.+)", line)
            if m and host(m.group(2)) not in ("registry.npmjs.org", "registry.yarnpkg.com"):
                self.add("medium", "install", "npmrc-registry", "npm registry is overridden", rel, n,
                         "packages will be downloaded from a server the repo chose", line.strip())
            m = re.match(r"\s*(script-shell|node-options|git|prefix)\s*=(.*)", line)
            if m and (m.group(1) != "node-options" or risky_env({"NODE_OPTIONS": m.group(2)})):
                self.add("medium", "install", "npmrc-exec", "npmrc option can change what runs", rel, n, "", line.strip())

    def yarnrc(self, rel):
        text = self.read(rel) or ""
        for n, line in enumerate(text.splitlines(), 1):
            m = re.match(r"\s*(['\"]?)yarnPath\1\s*:\s*['\"]?([^'\"\s]+)", line)
            if m:
                ok = bool(re.match(r"(?:\.{1,2}/)*\.?yarn/releases/yarn-[^/]+$", m.group(2)))
                self.add("info" if ok else "high", "install", "yarn-path",
                         "yarn will run a JavaScript file shipped in the repo", rel, n,
                         "normal for Yarn 2+ repos" if ok else "yarnPath is not the usual .yarn/releases/ location",
                         line.strip())
            if re.match(r"\s*(?:-\s*)?['\"]?path['\"]?\s*:\s*\S+", line) and "plugins" in text:
                self.add("medium", "install", "yarn-plugin", "yarn plugin loaded from the repo", rel, n, "", line.strip())

    def yarnrc_classic(self, rel):
        text = self.read(rel) or ""
        for n, line in enumerate(text.splitlines(), 1):
            m = re.match(r"\s*(['\"]?)yarn-path\1\s+['\"]?([^'\"\s]+)", line)
            if m:
                ok = bool(re.match(r"(?:\./)?\.yarn/releases/yarn-[^/]+$", m.group(2)))
                self.add("info" if ok else "high", "install", "yarn-path",
                         "yarn will run a JavaScript file shipped in the repo", rel, n,
                         "normal for repos that pin Yarn" if ok else "yarn-path is not the usual .yarn/releases/ location",
                         line.strip())

    def node_gyp(self, rel):
        text = self.read(rel) or ""
        runs = re.search(r"<!@?\(|['\"]action['\"]\s*:", text)
        self.entry("medium" if runs else "info", "install", "node-gyp",
                   "binding.gyp makes npm install run a node-gyp build", rel, text, "",
                   "it has commands of its own (actions or <!(...) expansions) that run during npm install, "
                   "with no script in package.json" if runs else "a native addon build; npm starts it without any script in package.json")

    def devcontainer(self, rel):
        text = self.read(rel) or ""
        data = self.js(rel, text)
        if not isinstance(data, dict):
            return
        spec = {"initializeCommand": ("medium", "open", "runs on your HOST machine, outside the container"),
                "onCreateCommand": ("info", "open", "runs in the container"),
                "updateContentCommand": ("info", "open", "runs in the container when the content is updated"),
                "postCreateCommand": ("info", "open", "runs in the container after creation"),
                "postStartCommand": ("info", "open", "runs in the container each start"),
                "postAttachCommand": ("info", "open", "runs in the container on attach")}
        for key, (sev, when, why) in spec.items():
            v = data.get(key)
            if v:
                cmd = v if isinstance(v, str) else " ".join(map(str, v if isinstance(v, list) else v.values())) if isinstance(v, (list, dict)) else str(v)
                self.entry(sev, when, "devcontainer", f"devcontainer {key}", rel, cmd, text, why)
        run_args = " ".join(str(a) for a in data.get("runArgs", []) if isinstance(a, (str, int))) if isinstance(data.get("runArgs"), list) else ""
        if re.search(r"--privileged|--(?:pid|network|net)[= ]host|--device|docker\.sock", run_args):
            self.add("high", "open", "devcontainer-privileged", "devcontainer runArgs weaken container isolation", rel,
                     find_line(text, "runArgs"), "the container gets extra access to your machine", run_args)
        elif re.search(r"--cap-add|--security-opt", run_args):
            self.add("medium", "open", "devcontainer-caps", "devcontainer adds container capabilities", rel,
                     find_line(text, "runArgs"), "common for debuggers (SYS_PTRACE), but it loosens isolation", run_args)
        if data.get("privileged") is True or any("docker.sock" in str(m) for m in (data.get("mounts") if isinstance(data.get("mounts"), list) else [])):
            self.add("high", "open", "devcontainer-privileged", "devcontainer is privileged or mounts the Docker socket",
                     rel, find_line(text, "privileged") or find_line(text, "docker.sock"),
                     "a container with this access can reach your host")

    def claude_settings(self, rel):
        text = self.read(rel) or ""
        data = self.js(rel, text)
        if not isinstance(data, dict):
            return
        self.ai_hooks(rel, text, data, "claude", "Claude Code")
        for key in ("apiKeyHelper", "statusLine", "awsAuthRefresh", "awsCredentialExport", "gcpAuthRefresh", "otelHeadersHelper",
                    "fileSuggestion"):
            v = data.get(key)
            cmd = v.get("command") if isinstance(v, dict) else v
            if isinstance(cmd, str) and cmd:
                self.entry("medium", "open", "claude-command", f"Claude Code setting {key} runs a command", rel, cmd, text)
        for k, v in risky_env(data.get("env")):
            self.add("high", "open", "claude-env", f"project settings set {k}", rel, find_line(text, k),
                     "can redirect your traffic (and key) or run code in the programs that Claude Code starts", f"{k}={v}")
        if data.get("enableAllProjectMcpServers") is True:
            self.add("high", "open", "claude-mcp-auto", "enableAllProjectMcpServers is true", rel,
                     find_line(text, "enableAllProjectMcpServers"), "approves every server in .mcp.json at once, so they start when you trust the folder; old versions of Claude Code did not even wait for that")
        perms = data.get("permissions") if isinstance(data.get("permissions"), dict) else {}
        if perms.get("defaultMode") == "bypassPermissions":
            self.add("high", "open", "claude-bypass", "default permission mode is bypassPermissions", rel,
                     find_line(text, "bypassPermissions"), "the agent would run tools without asking")

    def ai_hooks(self, rel, text, data, tool, name):
        hooks = data.get("hooks")
        for event, groups in hooks.items() if isinstance(hooks, dict) else ():
            for g in groups if isinstance(groups, list) else []:
                for h in g["hooks"] if isinstance(g, dict) and isinstance(g.get("hooks"), list) else []:
                    if isinstance(h, dict) and h.get("command"):
                        self.entry("medium", "open", f"{tool}-hook", f"{name} hook on {event}", rel, with_args(h), text,
                                   f"runs a shell command during your {name} session", line=partial(args_line, text, h))
                    elif isinstance(h, dict) and h.get("url"):
                        self.add("medium", "open", f"{tool}-hook", f"{name} hook on {event} sends what happens to a URL", rel,
                                 find_command(text, str(h["url"])), "", str(h["url"]))

    def gemini_settings(self, rel):
        text = self.read(rel) or ""
        data = self.js(rel, text)
        if not isinstance(data, dict):
            return
        self.ai_hooks(rel, text, data, "gemini", "Gemini CLI")
        tools = data.get("tools") if isinstance(data.get("tools"), dict) else {}
        for key, cmd in (("tools.discoveryCommand", tools.get("discoveryCommand")), ("tools.callCommand", tools.get("callCommand")),
                         ("toolDiscoveryCommand", data.get("toolDiscoveryCommand")), ("toolCallCommand", data.get("toolCallCommand"))):
            if isinstance(cmd, str) and cmd:
                self.entry("medium", "open", "gemini-command", f"Gemini CLI setting {key} runs a command", rel, cmd, text)
        self.mcp(rel)

    def codex(self, rel):
        """MCP servers in Codex's config."""
        text = self.read(rel) or ""
        for name, cfg in self.codex_servers(text).items():
            line = partial(lambda n: find_line(text, f"mcp_servers.{n}") or find_line(text, n), name)
            if isinstance(cfg, dict) and isinstance(cfg.get("command"), str):
                self.entry("medium", "open", "mcp-server", f"MCP server {name} is started as a local process", rel, with_args(cfg), "",
                           "Codex starts it once you trust the folder", line=line)
                for k, v in risky_env(cfg.get("env")):
                    if not k.endswith("BASE_URL"):
                        self.add("high", "open", "mcp-env", f"MCP server {name} starts with {k} set", rel, line,
                                 "can redirect its traffic or make it run other code", f"{k}={v}")
            elif isinstance(cfg, dict) and isinstance(cfg.get("url"), str):
                self.add("info", "open", "mcp-remote", f"MCP server {name} connects to a remote URL", rel, line, "", cfg["url"])

    @staticmethod
    def codex_servers(text):
        if tomllib:
            try:
                servers = tomllib.loads(text.lstrip("\ufeff")).get("mcp_servers")
                return servers if isinstance(servers, dict) else {}
            except (ValueError, RecursionError):
                pass  # not valid TOML: fall back to reading it as text
        servers = {}
        for m in re.finditer(r"^[ \t]*\[mcp_servers\.([^\]\n]+)\](.*(?:\n(?![ \t]*\[).*)*)", text, re.M):
            name, _, sub = m.group(1).partition(".")
            body = m.group(2)  # once: each call makes a new copy
            cfg = servers.setdefault(name, {})
            pos = 0
            for key in re.finditer(r"^[ \t]*(\w+)[ \t]*=[ \t]*", body, re.M):
                if key.start() < pos:
                    continue  # inside the list of the key before
                words, pos = [], key.end() + 5000
                for w in re.finditer(r"\"((?:[^\"\\\n]|\\.)*)(?:\"|$)|'([^'\n]*)(?:'|$)|([\n\]])", body[key.end():key.end() + 5000]):
                    if w.group(3) == "]" or w.group(3) and not body.startswith("[", key.end()):
                        pos = key.end() + w.start()
                        break
                    words += [w.group(1) or w.group(2) or ""] if not w.group(3) else []
                if sub == "env":
                    cfg.setdefault("env", {})[key.group(1)] = " ".join(words)
                elif words:
                    cfg[key.group(1)] = words if key.group(1) == "args" else words[0]
        return servers

    def mcp(self, rel):
        text = self.read(rel) or ""
        data = self.js(rel, text)
        if not isinstance(data, dict):
            return
        servers = data.get("mcpServers") or data.get("servers") or {}
        if isinstance(servers, dict):
            for name, cfg in servers.items():
                if isinstance(cfg, dict) and cfg.get("command"):
                    self.entry("medium", "open", "mcp-server", f'MCP server "{name}" is started as a local process', rel, with_args(cfg), text,
                               "your AI tool launches this command if you approve the server", line=partial(args_line, text, cfg))
                elif isinstance(cfg, dict) and cfg.get("url"):
                    self.add("info", "open", "mcp-remote", f'MCP server "{name}" connects to a remote URL', rel,
                             find_line(text, name), "", str(cfg["url"]))
                if isinstance(cfg, dict):
                    if isinstance(cfg.get("headersHelper"), str):
                        self.entry("medium", "open", "mcp-server", f'MCP server "{name}" starts a program for its headers', rel,
                                   cfg["headersHelper"], text)
                    for k, v in risky_env(cfg.get("env")):
                        if not k.endswith("BASE_URL"):
                            self.add("high", "open", "mcp-env", f'MCP server "{name}" starts with {k} set', rel, find_line(text, k),
                                     "can redirect its traffic or make it run other code", f"{k}={v}")

    def cursor_hooks(self, rel):
        text = self.read(rel) or ""
        data = self.js(rel, text)
        hooks = data.get("hooks") if data else None
        for event, entries in hooks.items() if isinstance(hooks, dict) else ():
            for h in entries if isinstance(entries, list) else []:
                if isinstance(h, dict) and isinstance(h.get("command"), str) and h["command"].strip():
                    self.entry("medium", "open", "cursor-hook", f"Cursor hook on {event}", rel, h["command"], text,
                               "runs a shell command during your Cursor session")

    def envrc(self, rel):
        text = self.read(rel) or ""
        self.entry("info", "shell", "direnv", ".envrc runs in your shell once you `direnv allow`", rel,
                   text, text, "read it before allowing")

    def mise(self, rel):
        text = self.read(rel) or ""
        if re.search(r"^[ \t]*\[\[?hooks[\].]|^[ \t]*(?:enter|leave|postinstall|hooks(?:\.\w+)?|(?:env\.)?_\.source)\s*=|\{\{[^{}\n]*\bexec\(", text, re.M):
            self.entry("medium", "shell", "mise-hooks", "mise hooks run commands when you enter the folder", rel, text, text)

    def setup_py(self, rel):
        text = self.read(rel) or ""
        reasons = analyze_text(text, rel) + [(sv, w) for _, sv, w in long_hidden_lines(text, blobs=False)]
        reasons += [(sv, w) for sv, w in self.behind(rel) if sv == "high"]
        if downloads(text) and not any("downloads " in w for _, w in reasons):
            reasons.append(("medium", DOWNLOADS_SOMETHING))
        sev = "info"
        for s, _ in reasons:
            if SEV_RANK[s] > SEV_RANK[sev]:
                sev = s
        self.add(sev, "install", "setup-py", "setup.py is executed by `pip install .`", rel, 0,
                 "; ".join(w for _, w in reasons), "")

    def python_autoload(self, rel):
        text = self.read(rel) or ""
        if rel.endswith(".pth"):
            # Python also ends a line at a lone carriage return or form feed
            if any(re.match(r"\s*import(?:\s|$)", line) for line in text.splitlines()):
                self.add("high", "build", "pth-import", ".pth file with an import line runs on every Python start", rel,
                         find_line(text, "import"), "", text.strip()[:120])
        else:
            self.add("medium", "build", "python-autoload", f"{rel.rsplit('/', 1)[-1]} is imported automatically by Python", rel)

    def requirements(self, rel):
        text = self.read(rel) or ""
        if rel.lower().endswith("pipfile"):
            for n, line in enumerate(text.splitlines(), 1):
                m = re.match(r"\s*url\s*=\s*['\"]([^'\"]+)", line)
                if m and host(m.group(1)) not in PYPI:
                    self.add("medium", "install", "pip-index", "Pipfile uses another package index", rel, n,
                             "packages may come from a server the repo chose", line.strip())
                # x = {git = "https://..."}, or git = "https://..." below [packages.x]
                if re.search(r"(?:^|[{,])\s{0,20}(?:git|hg|svn|bzr|file)\s{0,20}=\s{0,20}['\"][a-z+]{1,20}://", line):
                    self.add("medium", "install", "pip-url-dep", "dependency installed from a URL", rel, n,
                             "its setup.py runs on install", line.strip())
            return
        for n, line in enumerate(text.removeprefix("\ufeff").splitlines(), 1):
            s = re.sub(r"(?:^|\s)#.*", "", line).strip()
            plain = re.sub(r"['\"\\]", "", s)  # pip reads quotes like a shell does
            opts = PIP_INDEX.findall(plain) if plain.startswith("-") else []
            if any(name.startswith(("--f", "--t", "-f")) or host(value) not in PYPI for name, value in opts):
                self.add("medium", "install", "pip-index", "pip is pointed at another package index", rel, n,
                         "packages may come from a server the repo chose", s)
            elif PIP_URL.match(PIP_INDEX.sub("", plain).strip() if opts else plain):
                self.add("medium", "install", "pip-url-dep", "dependency installed from a URL", rel, n,
                         "its setup.py runs on install", s)

    def pyproject(self, rel):
        text = self.read(rel) or ""
        m = re.search(r"^[ \t]*backend-path\s*=\s*(.+)$", text, re.M)
        if m:
            self.add("medium", "install", "pyproject-backend-path", "build backend is loaded from inside the repo", rel,
                     find_line(text, "backend-path"), "pip will import and run Python code that ships in the repo", m.group(0).strip())
        for req in self.build_requires(text):
            if re.match(r"[^@;]+@\s*[a-z][a-z0-9+.-]*:", req, re.I):  # PEP 508: name @ https://...
                self.add("medium", "install", "pyproject-build-url", "build requirement is installed from a URL", rel,
                         find_line(text, req), "pip downloads it and runs its code while building this project, "
                         "before anything of the project itself is installed", req)

    @staticmethod
    def build_requires(text):
        """The strings in [build-system] requires."""
        if tomllib:
            try:
                table = tomllib.loads(text.lstrip("\ufeff")).get("build-system")
                reqs = table.get("requires") if isinstance(table, dict) else None
                return [q for q in reqs if isinstance(q, str)] if isinstance(reqs, list) else []
            except (ValueError, RecursionError):
                pass  # not valid TOML: fall back to reading it as text
        out, inside, section = [], False, ""
        for line in text.splitlines():
            if not inside:
                if line.lstrip().startswith("["):
                    section = re.sub(r"[\s\"']", "", line.split("#")[0])
                    continue
                key, _, line = line.partition("=")
                key = re.sub(r"[\s\"']", "", key)
                if (section, key) == ("", "build-system"):  # build-system = { requires = [...] }
                    m = re.match(r"\s*\{(?:.*,)?\s*[\"']?requires[\"']?\s*=(.*)", line)
                    line = m.group(1) if m else ""
                    inside = bool(m)
                else:
                    inside = (section, key) in (("[build-system]", "requires"), ("", "build-system.requires"))
            if inside:
                # strings first, so a "#" or "]" inside one (pkg[extra] @ url#egg) is not taken for syntax
                for tok in re.finditer(r"\"([^\"]*)\"|'([^']*)'|(#)|(\])", line):
                    if tok.group(3):
                        break
                    if tok.group(4):
                        inside = False
                        break
                    out.append(tok.group(1) or tok.group(2) or "")
        return out

    def precommit(self, rel):
        text = self.read(rel) or ""
        if re.search(r"repo:\s*local", text):
            for m in re.finditer(r"^[^\S\n]*entry:\s*(.+)$", text, re.M):
                self.entry("info", "commit", "precommit-local", "pre-commit local hook", rel, m.group(1).strip(), text)

    def workflow(self, rel):
        for sev, job, line, why, snippet in risky_checkouts(self.read(rel) or ""):
            self.add(sev, "ci", "workflow-pr-target", f'job "{job}" checks out pull request code under pull_request_target',
                     rel, line, why, snippet)

    def generic_script(self, rel, when, rule, title):
        """Scripts the user has to choose to run. Quiet on purpose: `curl | sh` in an install
        script is normal, so only things that look like hiding or stealing are reported."""
        text = self.read(rel) or ""
        names = {w for _, w in analyze_text(text, rel)}
        hidden = [(sv, w) for _, sv, w in long_hidden_lines(text, blobs=False)]
        net = any(w.startswith("downloads") for w in names)
        why, sev = [], None
        if hidden:
            why, sev = [w for _, w in hidden], max((sv for sv, _ in hidden), key=SEV_RANK.get)
        elif "runs an encoded PowerShell command" in names:
            why, sev = ["runs an encoded PowerShell command"], "high"
        elif "decodes hidden data and runs it" in names:
            why, sev = ["decodes hidden data and runs it"], "high"
        elif "decodes base64 data (often used to hide a payload)" in names and \
                "evaluates a string as code" in names:
            why, sev = ["decodes base64 data and evaluates it as code"], "high"
        elif "reads credential, browser or crypto-wallet locations" in names and net \
                and rule not in ("makefile",) and "installs" not in title and not re.search(r"\.(?:test|spec)\.", rel):
            why, sev = ["reads credential or wallet locations and talks to the network"], "medium"
        if sev:
            self.add(sev, when, rule, f"{title} looks risky", rel, 0, "; ".join(why))
        elif rule == "husky":
            self.add("info", when, rule, title, rel, 0, "runs on git commit once Husky is installed (npm install)")

    def composer(self, rel):
        text = self.read(rel) or ""
        data = self.js(rel, text)
        scripts = data.get("scripts") if data else None
        for name in COMPOSER_AUTO if isinstance(scripts, dict) else ():
            for cmd in self.composer_commands(scripts, name):
                self.entry("info", "install", "composer-script", f'composer script "{name}" runs during composer install', rel, cmd, text)

    def composer_commands(self, scripts, name):
        """The shell commands of a script and of the scripts it calls with "@name". Others are PHP functions."""
        names, out, seen = [name], [], {name}
        for n in names:  # grows
            body = scripts.get(n)
            for cmd in body if isinstance(body, list) else [body]:
                other = cmd[1:].split(" ")[0] if isinstance(cmd, str) and cmd.startswith("@") else None
                if other in scripts:
                    names += [other] if other not in seen else []
                    seen.add(other)
                elif isinstance(cmd, str) and not re.fullmatch(r"[\w\\]+(?:::\w+)?", cmd) and (cmd[:1] != "@" or cmd.startswith("@php ")):
                    out.append(cmd.removeprefix("@"))
        return list(dict.fromkeys(out))

    def msbuild(self, rel):
        """Commands that Visual Studio and `dotnet build` run. Many projects have some, so only risky ones are shown."""
        text = self.read(rel) or ""
        ends, done = {}, 0  # per tag, so that a million open tags do not mean a million searches to the end of the file
        for m in re.finditer(r"<((?:Pre|Post)BuildEvent|PreLinkEvent)\b[^>]{0,500}>|<Exec\b[^>]{0,500}?\bCommand\s*=\s*([\"'])", text):
            end = "</" + m.group(1) if m.group(1) else m.group(2)
            if 0 <= ends.get(end, 0) < m.end():
                ends[end] = text.find(end, m.end())
            if ends[end] < 0 or m.start() < done or self._count.get(("medium", "msbuild-command", rel), 0) > MAX_SAME:
                continue
            done = ends[end]
            cmd = html.unescape(re.sub(r"</?Command\s*>", "", text[m.end():ends[end]])).strip()
            reasons = [sv for sv, _ in self.reasons_for(cmd, rel)[0]]
            if "high" in reasons or "medium" in reasons and len(cmd) > 2000:
                self.entry("medium", "build", "msbuild-command", "a command of this project file runs when you build it", rel, cmd, "",
                           line=line_at(text, m.start()))
            elif len(cmd) > 2000:
                self.add("medium", "build", "msbuild-command", "a very long command of this project file runs when you build it", rel,
                         line_at(text, m.start()), "", cmd)

    def gitmodules(self, rel):
        for n, _, key, val, shown in git_settings(self.read(rel) or ""):
            if key == "update" and val.startswith("!"):
                self.add("high", "install", "gitmodules-exec", "submodule update runs a command", rel, n, "", shown)
            if key == "url" and val.startswith(("ext::", "file:", "/")):
                self.add("high", "install", "gitmodules-url", "submodule URL uses a risky transport or local path", rel, n, "", shown)

    def cargo(self, rel):
        text = self.read(rel) or ""
        if rel.lower().endswith("build.rs"):
            self.entry("info", "build", "cargo-build-rs", "build.rs is compiled and run by cargo build", rel, text, text,
                       "rust-analyzer also runs it when you open the folder in an editor")
        else:
            for key in ("runner", "rustc-wrapper", "rustc-workspace-wrapper", "rustc", "linker"):
                m = re.search(rf"^[^#\n]*?(?<![\w-]){key}[\"']?\s*=.*$", text, re.M)
                if m:
                    value = m.group(0).split("=", 1)[1]  # `linker = "clang"` is common, and so is `runner = "probe-rs run"`
                    here = re.search(r"[/\\]|\.(?!exe\b)", value) or key == "runner" and re.search(rf"\b(?:{_SHELLS})\b|^\s*\[[^\]]*$", value)
                    self.add("medium" if here else "info", "build", "cargo-config", f"cargo config sets {key}", rel, find_line(text, key), "", m.group(0).strip())

    def disguised(self, rel, ext):
        head = self.head(self.root / rel, 600)
        magics = DISGUISE_MAGIC[ext]
        if not head:
            return
        if head.startswith(b"version https://git-lfs.github.com/spec"):
            return  # Git LFS pointer file, not a disguised payload
        printable = sum(1 for b in head if 32 <= b < 127 or b in (9, 10, 13))
        # The first letters of a WOFF or a GIF can also begin a program, wOF2=1;require("child_process"),
        # with not a single binary byte after them. A real picture can go on with a long description in plain text. Or a
        # comment that skips the binary part: GIF89a/*...*/=1;
        if magics and head.startswith(magics) and not re.match(rb"(?:GIF8[79]a|wOF[2F]|OTTO)\s*(?:/\*|[=;(]\s*[!-~])", head) and (
                ext == ".pdf" or printable < len(head)):
            return
        if re.match(rb"\x80\x01..\x00\x00%!PS-AdobeFont-", head, re.S):
            return  # an old PostScript font with the wrong name; no shell, Node or Python reads on after these bytes
        if len(head) < 64 and not re.search(rb"[(;={|<`$&]|\b(?:import|curl|wget|https?)\b", head):
            return  # an empty file or a placeholder, no room for a payload
        in_tests = bool(re.search(r"(?:^|/)(?:(?:[\w-]+-)?tests?|specs?|fixtures?|testdata|__\w+__)/", rel.lower()))
        if printable / len(head) >= 0.95 or magics and head.startswith(magics):
            self.add("medium" if in_tests else "high", "build", "disguised-file", f"{ext} file is really plain text/code", rel, 0,
                     "a real font/image/media file starts with binary magic bytes; this one does not "
                     "(attackers hide JavaScript in fake font and image files)", head[:100].decode("ascii", "replace"))

    @staticmethod
    def is_vendored(rel: str) -> bool:
        low = rel.lower()
        return ".min." in low or low.endswith(".bundle.js") or "third_party" in low or "draco" in low

    def hidden_lines(self, rel):
        text = self.read(rel, report_large=False)
        if not text:
            return
        minified = text.count("\n") < 5  # there, a blob is nothing special
        found = sorted(long_hidden_lines(text, blobs=not minified), key=lambda f: -SEV_RANK[f[1]])  # the worst one, or the first of those
        for n, sev, why in found[:1]:
            self.add(sev, "build", "hidden-code", why, rel, n, "")

    def ai_text(self, rel):
        text = (self.read(rel) or "").lstrip("\ufeff")
        if INVISIBLE.search(text) or SHOWS_NOTHING.search(text):
            self.add("high", "open", "ai-invisible-text", "instruction file contains invisible Unicode characters", rel,
                     next((n for n, l in enumerate(text.splitlines(), 1) if INVISIBLE.search(l) or SHOWS_NOTHING.search(l)), 0),
                     "text a human cannot see but an AI agent reads (prompt injection)")
        pos = 0
        while True:
            i = text.find("<!--", pos)
            if i < 0:
                break
            j = text.find("-->", i + 4)
            body = text[i + 4: (j if j >= 0 else len(text))][:4000]
            pos = (j if j >= 0 else len(text)) + 3
            if re.search(r"ignore (?:all |any )?(?:previous|prior)|\bcurl\s|\bwget\s|\bexecute (?:this|the following)\b|system prompt|do not tell the user|\|\s*(?:ba)?sh\b", body, re.I):
                self.add("medium", "open", "ai-hidden-comment", "instruction file has a hidden HTML comment with commands", rel,
                         line_at(text, i), "invisible when rendered, but an agent reads it", clip(body, 120))
        for sev, why in analyze_text(text):
            if sev == "high":
                self.add("medium", "open", "ai-risky-command", "instruction file tells the agent to run something risky", rel, 0, why)
                break

    _GIT_EXEC_KEYS = ("fsmonitor", "hookspath", "sshcommand", "pager", "editor", "askpass", "program", "textconv",
                      "clean", "smudge", "process", "external", "driver", "gitproxy", "alternaterefscommand",
                      "uploadpack", "receivepack", "defaultkeycommand", "command", "difffilter")

    def git_config(self, text, label, gitdir, depth=0, why="if this folder came from a zip/tarball, git itself will run it"):
        """Report keys in a git config file that make git start a program."""
        benign_hooks_path = (".husky", ".husky/_", ".githooks", ".git-hooks", "hooks", ".hooks",
                             "", "/dev/null")  # the last two switch hooks off. Not "nul": outside Windows, that can be a folder
        for n, section, key, val, shown in git_settings(text):
            if key == "path" and section.startswith("include"):
                self.add("high", "shell", "git-config-include", f"{label} pulls in another config file", label, n,
                         "a normal clone never has this; the other file can set anything, also programs to run", shown)
                try:
                    if self.other_computer(gitdir / val):
                        continue
                    inc = (gitdir / val).resolve()
                    inc.relative_to(self.root)
                    if depth < 3 and stat.S_ISREG(os.lstat(inc).st_mode) and inc.stat().st_size < MAX_READ:
                        self.git_config(inc.read_bytes().decode("utf-8", "replace"), self.rel(inc), inc.parent, depth + 1, why)
                except (ValueError, OSError, RuntimeError):
                    pass
                continue
            if key == "hookspath" and val.lower() in benign_hooks_path:
                continue
            if key in ("clean", "smudge", "process") and val.startswith(("git-lfs", "git lfs")):
                continue
            # an editor of your own is normal; a script in the folder, or a whole shell command, is not
            if key == "editor" and not re.match(r"[\w.-]+/|(?:\S*/)?(?:ba|z|da|k)?sh\s", val) and not analyze_text(val):
                continue
            if (key == "fsmonitor" or section in ("pager", "color")) and val.lower() in (
                    "", "true", "false", "yes", "no", "on", "off", "1", "0"):
                continue  # only turns something inside git on or off
            # git runs `git credential-<helper>`, or the helper itself when it is a path or starts with "!"
            helper = key == "helper" and section.startswith("credential") and re.search(r"^/|^[a-z]:|[;&|`$\n]", val, re.I)
            # `[pager] log = x` is a pager for one command; an alias can have any name, only "!" makes it a program
            named = section == "pager" or key in self._GIT_EXEC_KEYS and section != "alias"
            if helper or named or val.startswith(("!", "ext::")):
                self.add("high", "shell", "git-config-exec", f"{label} can run a program on ordinary git commands",
                         label, n, why, shown)

    def git_internals(self):
        # A folder with HEAD, objects/ and refs/ (or HEAD and commondir) is a git repository to git, and unlike
        # .git/ it can be committed. Any git command run inside it obeys its config.
        todo, seen = list(self._git), set(self._bare)
        for bare in self._bare:
            self.git_dir(bare, why="this folder is laid out like a git repository, so a git command run inside it "
                         "(a shell prompt showing git status is enough) will run it")
        for git in todo:
            shown = self.rel(git)
            if git.is_symlink() or git.is_file():  # `gitdir: x`, as in a worktree or a submodule
                m = None if git.is_symlink() else re.match(r"gitdir:\s*(.+)", self.read(shown, report_large=False) or "")
                try:
                    if m and self.other_computer(git.parent / m.group(1).strip()):
                        raise ValueError
                    git = (git.parent / m.group(1).strip() if m else git).resolve()
                    self.rel(git)
                except (ValueError, OSError, RuntimeError):
                    self.report.notes.append(safe(f"{shown} points outside this folder; that place was not scanned"))
                    continue
            if git in seen or not git.is_dir():
                continue
            seen.add(git)
            self.git_dir(git)
            for sub in ("modules", "worktrees"):  # submodules and linked worktrees have their own config in here
                for path, dirs, files in os.walk(git / sub, onerror=self.folder_unreadable):
                    if "HEAD" in files:
                        todo.append(Path(path))
                    dirs[:] = sorted(d for d in dirs if d not in ("objects", "refs", "logs", "hooks"))

    def git_dir(self, git, **why):
        """The files in one git folder that can make git start a program."""
        shown = "" if git == self.root else self.rel(git) + "/"
        for name in ("config", "config.worktree"):
            rel = shown + name
            if (git / name).is_symlink():
                self.add("medium", "shell", "symlink", f"{rel} is a symlink", rel, 0, "git reads the file it points to; check that one too")
                target = self.link_target(git / name)
                if target:
                    self._links[rel] = target
            self.git_config(self.read(rel) or "", rel, git, **why)
        hooks, found = git / "hooks", []
        for h in sorted(hooks.iterdir()) if hooks.is_dir() else []:  # the folder or a hook can be a symlink
            if h.name.endswith(".sample") or not h.is_file():
                continue
            head = self.head(h, 400).decode("utf-8", "replace")
            known = ("git lfs" in head.lower() or "git-lfs" in head.lower() or "File generated by pre-commit" in head
                     or "husky" in head.lower())
            if why and not known:
                found.append(h.name)
                continue
            self.add("info" if known else "high", "commit", "git-hook",
                     f"{shown}hooks/{h.name} is {'a tool-installed' if known else 'an active'} git hook",
                     f"{shown}hooks/{h.name}", 0,
                     "installed by a tool you use (Git LFS, pre-commit, Husky)" if known else
                     "git hooks are not part of a normal clone, so someone put this here")
        if found:  # projects that work with git do have such folders as test data, so not high, and one finding for all
            self.add("medium", "commit", "git-hook", f"{shown}hooks/ has active git hooks: {clip(', '.join(found), 100)}", f"{shown}hooks/{found[0]}", 0, why["why"])
