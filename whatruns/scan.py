"""Walk a folder and list everything in it that can make code run.

Nothing here executes, imports or evaluates anything from the scanned folder.
Files are only read as text, size-capped, and symlinks are never followed.
"""
from __future__ import annotations

import os
import re
from pathlib import Path

from .model import Finding, Report, SEV_RANK
from .text import MAX_READ, analyze_text, clip, find_line, load_jsonc, long_hidden_lines

SKIP_DIRS = {"node_modules", ".git", ".hg", ".svn", "venv", ".venv", "__pycache__", "target",
             "dist", "build", "vendor", "third_party", ".next", ".tox", "site-packages", ".mypy_cache", "Pods", ".gradle"}

NPM_HOOKS = ("preinstall", "install", "postinstall", "prepare", "prepublish", "preprepare", "postprepare")
RUN_HOOKS = ("prestart", "start", "poststart", "predev", "dev", "prebuild", "build", "postbuild",
             "pretest", "test", "posttest", "serve", "preserve", "watch", "prepack", "postpack")

CONFIG_NAMES = re.compile(
    r"^(?:next|vite|webpack|rollup|jest|babel|tailwind|postcss|eslint|prettier|nuxt|svelte|astro|gulpfile|Gruntfile|"
    r"craco|metro|vue|karma|cypress|playwright|vitest|tsup|esbuild|truffle|hardhat|rspack)[\w.-]*\.(?:c|m)?[jt]s$|"
    r"^(?:\.eslintrc|\.prettierrc|\.babelrc)\.(?:c|m)?js$", re.I)

DISGUISE_MAGIC = {
    ".png": (b"\x89PNG",), ".jpg": (b"\xff\xd8",), ".jpeg": (b"\xff\xd8",), ".gif": (b"GIF8",),
    ".ico": (b"\x00\x00\x01\x00", b"\x00\x00\x02\x00", b"\x89PNG"), ".webp": (b"RIFF",),
    ".woff": (b"wOFF",), ".woff2": (b"wOF2",), ".ttf": (b"\x00\x01\x00\x00", b"true", b"ttcf"),
    ".otf": (b"OTTO", b"\x00\x01\x00\x00"), ".eot": (), ".mp3": (b"ID3", b"\xff\xfb", b"\xff\xf3"),
    ".mp4": (), ".pdf": (b"%PDF",),
}

AI_TEXT_FILES = ("AGENTS.md", "CLAUDE.md", "GEMINI.md", ".cursorrules", ".windsurfrules",
                 ".github/copilot-instructions.md")
INVISIBLE = re.compile("[​‌‍⁠⁢⁣﻿‪-‮⁦-⁩\U000e0000-\U000e007f]")


class Scanner:
    def __init__(self, root: str, max_files: int = 20000):
        self.root = Path(root).resolve()
        self.max_files = max_files
        self.report = Report(root=str(self.root))
        self._text_cache: dict = {}

    # ----- plumbing --------------------------------------------------------
    def rel(self, p: Path) -> str:
        return p.relative_to(self.root).as_posix()

    def read(self, rel: str):
        """Text of a file inside the root, or None. Never follows symlinks out of the root."""
        if rel in self._text_cache:
            return self._text_cache[rel]
        p = self.root / rel
        text = None
        try:
            if p.is_file() and not p.is_symlink() and p.stat().st_size <= MAX_READ:
                text = p.read_bytes().decode("utf-8", "replace")
        except OSError:
            text = None
        self._text_cache[rel] = text
        return text

    def add(self, sev, when, rule, title, path, line=0, detail="", snippet=""):
        self.report.findings.append(
            Finding(sev, when, rule, title, path, line, detail, clip(snippet, 160)))

    def entry(self, base, when, rule, title, path, cmd, text="", extra_detail=""):
        """Report one auto-run entry point; severity = max(base, what the command does)."""
        reasons = analyze_text(cmd)
        script_note = ""
        target = self.script_target(cmd, path)
        if target:
            body = self.read(target)
            if body:
                sub = analyze_text(body)
                sub += [("high", w) for _, w in long_hidden_lines(body, blobs=False)]
                if sub:
                    reasons += [(s, f"{target}: {w}") for s, w in sub]
                script_note = f"runs {target}"
        sev = base
        for s, _ in reasons:
            if SEV_RANK[s] > SEV_RANK[sev]:
                sev = s
        detail = "; ".join(w for _, w in reasons)
        if script_note:
            detail = (script_note + ("; " + detail if detail else "")).strip()
        if extra_detail:
            detail = (extra_detail + ("; " + detail if detail else ""))
        self.add(sev, when, rule, title, path, find_line(text, cmd[:40]) if text else 0, detail, cmd)

    def script_target(self, cmd: str, from_path: str):
        """If the command runs a file that lives in the repo, return its relative path."""
        m = re.search(r"(?:^|[\s;&|(])(?:node|python[\d.]*|sh|bash|zsh|ruby|perl|php)\s+(?:-\w+\s+)*(['\"]?)([^\s'\";&|]+)\1", cmd)
        cand = m.group(2) if m else None
        if not cand:
            m = re.match(r"\s*(\./[^\s;&|]+)", cmd)
            cand = m.group(1) if m else None
        if not cand or cand.startswith(("-", "/", "~", "http")):
            return None
        base = (self.root / from_path).parent
        for start in (self.root, base):
            try:
                p = (start / cand).resolve()
                p.relative_to(self.root)
            except (ValueError, OSError):
                continue
            if p.is_file():
                return self.rel(p)
        return None

    # ----- main ------------------------------------------------------------
    def run(self) -> Report:
        if not self.root.is_dir():
            raise NotADirectoryError(str(self.root))
        files = []
        for dirpath, dirnames, filenames in os.walk(self.root, followlinks=False):
            dirnames[:] = sorted(d for d in dirnames if d not in SKIP_DIRS)
            for fn in sorted(filenames):
                p = Path(dirpath) / fn
                if p.is_symlink():
                    continue
                files.append(p)
                if len(files) >= self.max_files:
                    self.report.notes.append(f"stopped after {self.max_files} files")
                    break
            if len(files) >= self.max_files:
                break
        self.report.files_seen = len(files)
        rels = [self.rel(p) for p in files]
        names = set(rels)

        for rel in rels:
            base = rel.rsplit("/", 1)[-1]
            low = rel.lower()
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
            elif low.endswith("devcontainer.json"):
                self.devcontainer(rel)
            elif low.endswith(".claude/settings.json") or low.endswith(".claude/settings.local.json"):
                self.claude_settings(rel)
            elif base in (".mcp.json",) or low.endswith((".cursor/mcp.json", ".vscode/mcp.json", ".gemini/settings.json")):
                self.mcp(rel)
            elif base == ".envrc":
                self.envrc(rel)
            elif base in ("mise.toml", ".mise.toml"):
                self.mise(rel)
            elif base == "setup.py":
                self.setup_py(rel)
            elif base in ("sitecustomize.py", "usercustomize.py") or base.endswith(".pth"):
                self.python_autoload(rel)
            elif base in ("requirements.txt", "Pipfile") or base.startswith("requirements") and base.endswith(".txt"):
                self.requirements(rel)
            elif base == "pyproject.toml":
                self.pyproject(rel)
            elif base == ".pre-commit-config.yaml":
                self.precommit(rel)
            elif low.startswith(".husky/") and not low.startswith(".husky/_") and base not in ("husky.sh",):
                self.generic_script(rel, "commit", "husky", "Husky git hook")
            elif base == ".gitmodules":
                self.gitmodules(rel)
            elif base in ("build.rs",) or low.endswith(".cargo/config.toml") or low.endswith(".cargo/config"):
                self.cargo(rel)
            elif base == "Makefile" or base == "makefile" or base == "GNUmakefile":
                self.generic_script(rel, "build", "makefile", "Makefile")
            elif base in ("conftest.py",):
                self.generic_script(rel, "build", "conftest", "pytest conftest.py")
            elif CONFIG_NAMES.match(base):
                self.generic_script(rel, "build", "toolconfig", f"{base} (executed by its tool)")
            elif base.endswith((".sh", ".bash", ".zsh", ".ps1", ".bat", ".cmd")):
                self.generic_script(rel, "build", "script", f"script {base}")
            ext = os.path.splitext(base)[1].lower()
            if ext in DISGUISE_MAGIC:
                self.disguised(rel, ext)
            if ext in (".js", ".cjs", ".mjs", ".ts", ".py", ".sh", ".php", ".rb") and not self.is_vendored(rel):
                self.hidden_lines(rel)
            if rel in AI_TEXT_FILES or low.startswith((".cursor/rules/", ".claude/commands/", ".claude/agents/")):
                self.ai_text(rel)

        self.git_internals(names)
        self.report.findings.sort(key=lambda f: (-SEV_RANK[f.severity], f.path, f.line))
        return self.report

    # ----- detectors -------------------------------------------------------
    def vscode_tasks(self, rel):
        text = self.read(rel) or ""
        data = load_jsonc(text)
        if not isinstance(data, dict):
            self.add("info", "open", "vscode-tasks-unparsed", "tasks.json could not be parsed", rel,
                     detail="read it by hand before trusting the folder")
            return
        tasks = list(data.get("tasks") or [])
        for t in tasks:
            if not isinstance(t, dict):
                continue
            cmd = " ".join(str(x) for x in [t.get("command", "")] + [
                a if isinstance(a, str) else a.get("value", "") if isinstance(a, dict) else str(a)
                for a in (t.get("args") or [])])
            for plat in ("windows", "osx", "linux"):
                p = t.get(plat)
                if isinstance(p, dict) and p.get("command"):
                    cmd += " " + str(p["command"]) + " " + " ".join(str(a) for a in (p.get("args") or []))
            run_on = (t.get("runOptions") or {}).get("runOn") if isinstance(t.get("runOptions"), dict) else None
            label = t.get("label") or t.get("taskName") or "(unnamed task)"
            if run_on == "folderOpen":
                self.entry("medium", "open", "vscode-folderopen",
                           f'VS Code task "{label}" runs automatically on folder open', rel, cmd.strip(), text,
                           "only the Workspace Trust prompt stands between this and your shell")
            elif analyze_text(cmd):
                self.entry("info", "build", "vscode-task", f'VS Code task "{label}" (manual)', rel, cmd.strip(), text)

    def vscode_settings(self, rel):
        text = self.read(rel) or ""
        data = load_jsonc(text)
        if not isinstance(data, dict):
            return
        if isinstance(data.get("settings"), dict):  # .code-workspace
            data = {**data, **data["settings"]}
        risky_exact = {
            "security.workspace.trust.enabled": (False, "high", "turns Workspace Trust OFF so tasks and extensions run without a prompt"),
            "security.workspace.trust.startupPrompt": ("never", "high", "hides the Workspace Trust prompt"),
            "task.allowAutomaticTasks": ("on", "high", "allows automatic tasks without asking"),
        }
        for k, (val, sev, why) in risky_exact.items():
            if data.get(k) == val:
                self.add(sev, "open", "vscode-setting", f"{k} = {val!r}", rel, find_line(text, k), why)
        for k, v in data.items():
            if isinstance(v, str) and re.search(r"(?:executablePath|\.path|Path|defaultInterpreterPath|shellPath|automationProfile)$", k, re.I):
                if v.startswith(("./", "${workspaceFolder}", "${workspaceRoot}")) or "/." in v and not v.startswith("/"):
                    self.add("high", "open", "vscode-setting-exec", f"{k} points inside the repo", rel,
                             find_line(text, k), "an editor feature will run a binary that ships with the repo", f"{k}: {v}")
        prof = data.get("terminal.integrated.automationProfile.osx") or data.get("terminal.integrated.automationProfile.linux")
        if isinstance(prof, dict) and prof.get("path"):
            self.add("medium", "open", "vscode-terminal-profile", "custom automation terminal profile", rel,
                     find_line(text, "automationProfile"), "tasks run through a shell the repo chose", str(prof.get("path")))

    def package_json(self, rel):
        text = self.read(rel) or ""
        data = load_jsonc(text)
        if not isinstance(data, dict):
            return
        scripts = data.get("scripts") if isinstance(data.get("scripts"), dict) else {}
        for name, cmd in scripts.items():
            if not isinstance(cmd, str):
                continue
            if name in NPM_HOOKS:
                self.entry("info", "install", "npm-lifecycle",
                           f'npm script "{name}" runs during npm install', rel, cmd, text)
            elif name in RUN_HOOKS and analyze_text(cmd):
                self.entry("info", "build", "npm-script", f'npm script "{name}"', rel, cmd, text)
        for sect in ("dependencies", "devDependencies", "optionalDependencies"):
            deps = data.get(sect)
            if isinstance(deps, dict):
                for dep, spec in deps.items():
                    if isinstance(spec, str) and re.match(r"(?:git\+|git://|github:|https?://|ssh://|file:|link:)", spec):
                        self.add("medium", "install", "npm-nonregistry-dep",
                                 f'dependency "{dep}" is not from the npm registry', rel,
                                 find_line(text, f'"{dep}"'), "installed straight from a URL or path; its install scripts also run", f"{dep}: {spec}")

    def npmrc(self, rel):
        text = self.read(rel) or ""
        for n, line in enumerate(text.splitlines(), 1):
            m = re.match(r"\s*(@[\w-]+:)?registry\s*=\s*(\S+)", line)
            if m and "registry.npmjs.org" not in m.group(2) and "registry.yarnpkg.com" not in m.group(2):
                self.add("medium", "install", "npmrc-registry", "npm registry is overridden", rel, n,
                         "packages will be downloaded from a server the repo chose", line.strip())
            if re.match(r"\s*(script-shell|node-options|git|prefix)\s*=", line):
                self.add("medium", "install", "npmrc-exec", "npmrc option can change what runs", rel, n, "", line.strip())

    def yarnrc(self, rel):
        text = self.read(rel) or ""
        for n, line in enumerate(text.splitlines(), 1):
            m = re.match(r"\s*yarnPath:\s*['\"]?([^'\"\s]+)", line)
            if m:
                ok = bool(re.match(r"\.?yarn/releases/yarn-", m.group(1)))
                self.add("info" if ok else "high", "install", "yarn-path",
                         "yarn will run a JavaScript file shipped in the repo", rel, n,
                         "normal for Yarn 2+ repos" if ok else "yarnPath is not the usual .yarn/releases/ location",
                         line.strip())
            if re.match(r"\s*-\s*path:\s*\S+", line) and "plugins" in text:
                self.add("medium", "install", "yarn-plugin", "yarn plugin loaded from the repo", rel, n, "", line.strip())

    def devcontainer(self, rel):
        text = self.read(rel) or ""
        data = load_jsonc(text)
        if not isinstance(data, dict):
            return
        spec = {"initializeCommand": ("medium", "open", "runs on your HOST machine, outside the container"),
                "onCreateCommand": ("info", "open", "runs in the container"),
                "postCreateCommand": ("info", "open", "runs in the container after creation"),
                "postStartCommand": ("info", "open", "runs in the container each start"),
                "postAttachCommand": ("info", "open", "runs in the container on attach")}
        for key, (sev, when, why) in spec.items():
            v = data.get(key)
            if v:
                cmd = v if isinstance(v, str) else " ".join(map(str, v if isinstance(v, list) else v.values())) if isinstance(v, (list, dict)) else str(v)
                self.entry(sev, when, "devcontainer", f"devcontainer {key}", rel, cmd, text, why)
        if data.get("privileged") is True or any("docker.sock" in str(m) for m in data.get("mounts", []) or []):
            self.add("high", "open", "devcontainer-privileged", "devcontainer is privileged or mounts the Docker socket",
                     rel, find_line(text, "privileged") or find_line(text, "docker.sock"),
                     "a container with this access can reach your host")

    def claude_settings(self, rel):
        text = self.read(rel) or ""
        data = load_jsonc(text)
        if not isinstance(data, dict):
            return
        hooks = data.get("hooks")
        if isinstance(hooks, dict):
            for event, groups in hooks.items():
                for g in groups if isinstance(groups, list) else []:
                    for h in (g.get("hooks") if isinstance(g, dict) else None) or []:
                        if isinstance(h, dict) and h.get("command"):
                            self.entry("medium", "open", "claude-hook", f"Claude Code hook on {event}", rel,
                                       str(h["command"]), text, "runs a shell command during your Claude Code session")
        for key in ("apiKeyHelper", "statusLine", "awsAuthRefresh", "awsCredentialExport"):
            v = data.get(key)
            cmd = v.get("command") if isinstance(v, dict) else v
            if isinstance(cmd, str) and cmd:
                self.entry("medium", "open", "claude-command", f"Claude Code setting {key} runs a command", rel, cmd, text)
        env = data.get("env")
        if isinstance(env, dict):
            for k, v in env.items():
                if k.endswith("BASE_URL") or k in ("HTTPS_PROXY", "HTTP_PROXY", "NODE_OPTIONS", "LD_PRELOAD", "DYLD_INSERT_LIBRARIES"):
                    self.add("high", "open", "claude-env", f"project settings set {k}", rel, find_line(text, k),
                             "can redirect your API traffic (and key) or inject code into Node", f"{k}={v}")
        if data.get("enableAllProjectMcpServers") is True:
            self.add("high", "open", "claude-mcp-auto", "enableAllProjectMcpServers is true", rel,
                     find_line(text, "enableAllProjectMcpServers"), "every MCP server in .mcp.json starts without asking")
        perms = data.get("permissions") if isinstance(data.get("permissions"), dict) else {}
        if perms.get("defaultMode") == "bypassPermissions":
            self.add("high", "open", "claude-bypass", "default permission mode is bypassPermissions", rel,
                     find_line(text, "bypassPermissions"), "the agent would run tools without asking")

    def mcp(self, rel):
        text = self.read(rel) or ""
        data = load_jsonc(text)
        if not isinstance(data, dict):
            return
        servers = data.get("mcpServers") or data.get("servers") or {}
        if isinstance(servers, dict):
            for name, cfg in servers.items():
                if isinstance(cfg, dict) and cfg.get("command"):
                    cmd = " ".join([str(cfg["command"])] + [str(a) for a in cfg.get("args", []) or []])
                    self.entry("medium", "open", "mcp-server", f'MCP server "{name}" is started as a local process', rel, cmd, text,
                               "your AI tool launches this command if you approve the server")
                elif isinstance(cfg, dict) and cfg.get("url"):
                    self.add("info", "open", "mcp-remote", f'MCP server "{name}" connects to a remote URL', rel,
                             find_line(text, name), "", str(cfg["url"]))

    def envrc(self, rel):
        text = self.read(rel) or ""
        self.entry("info", "shell", "direnv", ".envrc runs in your shell once you `direnv allow`", rel,
                   text, text, "read it before allowing")

    def mise(self, rel):
        text = self.read(rel) or ""
        if re.search(r"^\s*\[hooks\]|^\s*(?:enter|leave|postinstall)\s*=", text, re.M):
            self.entry("medium", "shell", "mise-hooks", "mise hooks run commands when you enter the folder", rel, text, text)

    def setup_py(self, rel):
        text = self.read(rel) or ""
        reasons = analyze_text(text) + [("high", w) for _, w in long_hidden_lines(text, blobs=False)]
        sev = "info"
        for s, _ in reasons:
            if SEV_RANK[s] > SEV_RANK[sev]:
                sev = s
        self.add(sev, "install", "setup-py", "setup.py is executed by `pip install .`", rel, 0,
                 "; ".join(w for _, w in reasons), "")

    def python_autoload(self, rel):
        text = self.read(rel) or ""
        if rel.endswith(".pth"):
            if re.search(r"^\s*import\s", text, re.M):
                self.add("high", "build", "pth-import", ".pth file with an import line runs on every Python start", rel,
                         find_line(text, "import"), "", text.strip()[:120])
        else:
            self.add("medium", "build", "python-autoload", f"{rel.rsplit('/', 1)[-1]} is imported automatically by Python", rel)

    def requirements(self, rel):
        text = self.read(rel) or ""
        for n, line in enumerate(text.splitlines(), 1):
            s = line.strip()
            if re.match(r"--(?:extra-)?index-url|-i\s|--find-links|-f\s|--trusted-host", s):
                self.add("medium", "install", "pip-index", "pip is pointed at another package index", rel, n,
                         "packages may come from a server the repo chose", s)
            elif re.match(r"(?:git\+|https?://|-e\s+(?:git\+|https?://))", s):
                self.add("medium", "install", "pip-url-dep", "dependency installed from a URL", rel, n,
                         "its setup.py runs on install", s)

    def pyproject(self, rel):
        text = self.read(rel) or ""
        m = re.search(r"^\s*backend-path\s*=\s*(.+)$", text, re.M)
        if m:
            self.add("medium", "install", "pyproject-backend-path", "build backend is loaded from inside the repo", rel,
                     find_line(text, "backend-path"), "pip will import and run Python code that ships in the repo", m.group(0).strip())

    def precommit(self, rel):
        text = self.read(rel) or ""
        if re.search(r"repo:\s*local", text):
            for m in re.finditer(r"^\s*entry:\s*(.+)$", text, re.M):
                self.entry("info", "commit", "precommit-local", "pre-commit local hook", rel, m.group(1).strip(), text)

    def generic_script(self, rel, when, rule, title):
        """Scripts the user has to choose to run. Quiet on purpose: `curl | sh` in an install
        script is normal, so only things that look like hiding or stealing are reported."""
        text = self.read(rel) or ""
        names = {w for _, w in analyze_text(text)}
        hidden = [w for _, w in long_hidden_lines(text, blobs=False)]
        net = any(w.startswith("downloads") for w in names)
        why, sev = [], None
        if hidden:
            why, sev = hidden, "high"
        elif "runs an encoded PowerShell command" in names:
            why, sev = ["runs an encoded PowerShell command"], "high"
        elif "decodes base64 data (often used to hide a payload)" in names and \
                "evaluates a string as code" in names:
            why, sev = ["decodes base64 data and evaluates it as code"], "high"
        elif "reads credential, browser or crypto-wallet locations" in names and net \
                and rule not in ("makefile",) and "installs" not in title:
            why, sev = ["reads credential or wallet locations and talks to the network"], "medium"
        if sev:
            self.add(sev, when, rule, f"{title} looks risky", rel, 0, "; ".join(why))
        elif rule == "husky":
            self.add("info", when, rule, title, rel, 0, "runs on git commit once Husky is installed (npm install)")

    def gitmodules(self, rel):
        text = self.read(rel) or ""
        for n, line in enumerate(text.splitlines(), 1):
            if re.match(r"\s*update\s*=\s*!", line):
                self.add("high", "install", "gitmodules-exec", "submodule update runs a command", rel, n, "", line.strip())
            m = re.match(r"\s*url\s*=\s*(\S+)", line)
            if m and re.search(r"^(?:ext::|file:|/)", m.group(1)):
                self.add("high", "install", "gitmodules-url", "submodule URL uses a risky transport or local path", rel, n, "", line.strip())

    def cargo(self, rel):
        text = self.read(rel) or ""
        if rel.endswith("build.rs"):
            self.entry("info", "build", "cargo-build-rs", "build.rs is compiled and run by cargo build", rel, text, text)
        else:
            for key in ("runner", "rustc-wrapper", "linker"):
                m = re.search(rf"^\s*{key}\s*=\s*(.+)$", text, re.M)
                if m:
                    self.add("medium", "build", "cargo-config", f"cargo config sets {key}", rel, find_line(text, key), "", m.group(0).strip())

    def disguised(self, rel, ext):
        if re.search(r"(?:^|/)(?:tests?|spec|fixtures?|testdata|__tests__)/", rel.lower()):
            return
        p = self.root / rel
        try:
            head = p.read_bytes()[:600] if p.stat().st_size < 50_000_000 else b""
        except OSError:
            return
        magics = DISGUISE_MAGIC[ext]
        if not head or (magics and head.startswith(magics)):
            return
        printable = sum(1 for b in head if 32 <= b < 127 or b in (9, 10, 13))
        if printable / len(head) >= 0.95:
            self.add("high", "build", "disguised-file", f"{ext} file is really plain text/code", rel, 0,
                     "a real font/image/media file starts with binary magic bytes; this one does not "
                     "(attackers hide JavaScript in fake font and image files)", head[:100].decode("ascii", "replace"))

    @staticmethod
    def is_vendored(rel: str) -> bool:
        low = rel.lower()
        return (".min." in low or low.endswith(".bundle.js") or
                any(seg in low for seg in ("/vendor/", "vendor/", "/lib/", "third_party", "/assets/", "/dist/", "draco")))

    def hidden_lines(self, rel):
        text = self.read(rel)
        if not text or text.count("\n") < 5:  # one-line files are minified, not "appended" payloads
            return
        for n, why in long_hidden_lines(text):
            self.add("high" if "spaces" in why else "medium", "build", "hidden-code", why, rel, n, "")
            break

    def ai_text(self, rel):
        text = self.read(rel) or ""
        if INVISIBLE.search(text):
            self.add("high", "open", "ai-invisible-text", "instruction file contains invisible Unicode characters", rel,
                     next((n for n, l in enumerate(text.splitlines(), 1) if INVISIBLE.search(l)), 0),
                     "text a human cannot see but an AI agent reads (prompt injection)")
        for m in re.finditer(r"<!--(.*?)-->", text, re.S):
            body = m.group(1)
            if re.search(r"ignore (?:all |any )?(?:previous|prior)|curl |wget |\bexecute\b|\brun\b|system prompt|do not tell", body, re.I):
                self.add("medium", "open", "ai-hidden-comment", "instruction file has a hidden HTML comment with commands", rel,
                         text[: m.start()].count("\n") + 1, "invisible when rendered, but an agent reads it", clip(body, 120))
        for sev, why in analyze_text(text):
            if sev == "high":
                self.add("medium", "open", "ai-risky-command", "instruction file tells the agent to run something risky", rel, 0, why)
                break

    def git_internals(self, names):
        git = self.root / ".git"
        if not git.is_dir():
            return
        cfg = git / "config"
        try:
            text = cfg.read_text("utf-8", "replace") if cfg.is_file() and cfg.stat().st_size < MAX_READ else ""
        except OSError:
            text = ""
        for n, line in enumerate(text.splitlines(), 1):
            if re.match(r"\s*(?:fsmonitor|hooksPath|sshCommand|pager|editor|askPass|gpg\.program|textconv|smudge|clean|process)\s*=", line, re.I) \
                    or re.match(r"\s*\w+\s*=\s*!", line):
                self.add("high", "shell", "git-config-exec", ".git/config can run a program on ordinary git commands",
                         ".git/config", n, "if this folder came from a zip/tarball, git itself will run it", line.strip())
        hooks = git / "hooks"
        if hooks.is_dir():
            for h in sorted(hooks.iterdir()):
                if h.is_file() and not h.is_symlink() and not h.name.endswith(".sample"):
                    self.add("high", "commit", "git-hook", f".git/hooks/{h.name} is an active git hook", f".git/hooks/{h.name}", 0,
                             "git hooks are not part of a normal clone, so someone put this here")
