"""Small text helpers: JSONC parsing, line lookup, and command/content analysis."""
from __future__ import annotations

import json
import re

MAX_READ = 1_000_000  # bytes; bigger files are not read whole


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
            while i < n and src[i] != "\n":
                i += 1
            continue
        elif c == "/" and src[i : i + 2] == "/*":
            j = src.find("*/", i + 2)
            i = n if j < 0 else j + 2
            continue
        else:
            out.append(c)
        i += 1
    return re.sub(r",(\s*[}\]])", r"\1", "".join(out))


def load_jsonc(text: str):
    """Parse JSON or JSONC. Returns None when it cannot be parsed."""
    try:
        data = json.loads(strip_jsonc(text.lstrip("﻿")))
    except (ValueError, RecursionError):
        return None
    return data


def find_line(text: str, needle: str) -> int:
    """1-based line number of the first line containing needle, 0 if absent."""
    if not needle:
        return 0
    for n, line in enumerate(text.splitlines(), 1):
        if needle in line:
            return n
    return 0


def clip(s: str, width: int = 140) -> str:
    s = " ".join(str(s).split())
    return s if len(s) <= width else s[: width - 1] + "…"


# --- command analysis -----------------------------------------------------

_SHELLS = r"(?:ba|z|da|k)?sh|python[\d.]*|node|perl|ruby|iex|invoke-expression|powershell|pwsh"
_THROWAWAY = (
    "pastebin.com", "paste.ee", "bit.ly", "tinyurl.com", "is.gd", "ngrok",
    "trycloudflare.com", "workers.dev", "glitch.me", "vercel.app", "herokuapp.com",
    "onrender.com", "discord.com/api/webhooks", "discordapp.com/api/webhooks",
    "api.telegram.org/bot", "mockapi.io", "npoint.io", "jsonkeeper.com",
)

# (regex, severity, reason). Evaluated on a single command or a whole script file.
COMMAND_RULES = [
    (re.compile(rf"(?:curl|wget|iwr|invoke-webrequest|irm|fetch)\b[^\n]*\|\s*(?:sudo\s+)?(?:{_SHELLS})\b", re.I),
     "high", "downloads from the network and pipes it straight into an interpreter"),
    (re.compile(r"powershell[^\n]*\s-(?:e|enc|encodedcommand)\b", re.I),
     "high", "runs an encoded PowerShell command"),
    (re.compile(r"\b(?:crontab|launchctl|schtasks|systemctl\s+enable)\b|LaunchAgents|LaunchDaemons|CurrentVersion\\Run", re.I),
     "high", "installs something that survives a reboot (persistence)"),
    (re.compile(r"rm\s+-[a-z]*r[a-z]*f?\s+(?:~|\$HOME|/)(?:\s|$|/\*)", re.I),
     "high", "recursively deletes your home or root folder"),
    (re.compile(r"(?:\.ssh\b|id_rsa|id_ed25519|\.aws/credentials|\.npmrc|\.netrc|Keychains|Login Data|Local State|"
                r"cookies\.sqlite|wallet\.dat|metamask|exodus|phantom|keystore|\.config/gcloud|\.kube/config)", re.I),
     "high", "reads credential, browser or crypto-wallet locations"),
    (re.compile(r"(?:curl|wget|iwr|invoke-webrequest|irm)\b[^\n]*https?://", re.I),
     "medium", "downloads something from the network"),
    (re.compile(r"base64\s+(?:-d|--decode|-D)\b|\batob\(|Buffer\.from\([^)]*base64|b64decode|FromBase64String", re.I),
     "medium", "decodes base64 data (often used to hide a payload)"),
    (re.compile(r"(?<![\w.])eval\s*\(|\bnew\s+Function\s*\(|\bexec\s*\(\s*(?:base64|zlib|marshal|compile)|Invoke-Expression|\biex\s", re.I),
     "medium", "evaluates a string as code"),
    (re.compile(r"https?://\d{1,3}(?:\.\d{1,3}){3}"),
     "medium", "talks to a raw IP address instead of a domain name"),
    (re.compile(r"\bsudo\b"), "medium", "asks for root (sudo)"),
    (re.compile(r"\bchmod\s+\+?[0-7]*x"), "medium", "makes a file executable and likely runs it"),
    (re.compile(r"\b(?:nohup|disown|setsid)\b|&\s*$"), "medium", "starts a process in the background"),
]

_URL = re.compile(r"https?://[^\s'\"<>)]+", re.I)


def analyze_text(text: str) -> list:
    """Return [(severity, reason)] for a command line or a script body. Deduplicated."""
    seen, out = set(), []
    for rx, sev, why in COMMAND_RULES:
        if rx.search(text) and why not in seen:
            seen.add(why)
            out.append((sev, why))
    low = text.lower()
    if _URL.search(text) and any(h in low for h in _THROWAWAY):
        out.append(("medium", "uses a throw-away hosting, paste or webhook domain"))
    return out


def long_hidden_lines(text: str, blobs: bool = True):
    """Yield (line_no, why) for lines that hide code far to the right or are huge blobs."""
    for n, line in enumerate(text.splitlines(), 1):
        m = re.search(r"\S[ \t]{80,}(\S.*)$", line) if len(line) > 150 else None
        if m and re.search(r"require|eval|exec|child_process|import |https?:|fetch|base64|Function|system|curl|spawn|atob", m.group(1)):
            yield n, "code hidden after a long run of spaces/tabs (scrolls off screen)"
        elif blobs and len(line) > 2000 and not line.lstrip().startswith(("{", "[", "<")):
            if re.search(r"[A-Za-z0-9+/=]{1500,}", line) or line.count("\\x") > 200 or line.count("\\u") > 200:
                yield n, "huge encoded blob on a single line"
