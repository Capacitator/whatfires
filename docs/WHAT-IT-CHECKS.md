# What whatfires checks

`when` = when the thing fires. Severity: **high** = a normal project would not do this, **medium** = worth reading, **info** = normal, shown so you know it exists.

File names are matched without looking at upper/lower case: on macOS and Windows npm opens `PACKAGE.JSON` as `package.json`.

| Place | when | Reported as |
|---|---|---|
| `.vscode/tasks.json` task with `runOn: folderOpen` | open | medium; high if the command downloads/pipes/decodes/reads credentials, or the script it runs does |
| tasks that a `folderOpen` task pulls in with `dependsOn`, nested ones too | open | same rating, one line per command |
| `.vscode/tasks.json` other tasks | build | only if the command itself looks risky |
| `.vscode/settings.json`, `*.code-workspace` | open | high: settings that end in `executablePath`, `shellPath`, `nodePath` or `binPath` and point inside the repo; medium: tries to turn Workspace Trust off or automatic tasks on (current VS Code ignores both in a folder), `git.path`, custom automation terminal |
| `package.json` `preinstall/install/postinstall/prepare`, `dependencies` (npm), `pnpm:devPreinstall` | install | info; escalated by what the command (and the script file it runs) does |
| `package.json` git/URL/file dependencies, also `user/repo` (GitHub) and `peerDependencies` | install | medium; info for a folder of the same repo, whose package.json is then looked at too, also in `vendor/` and the like |
| `package.json` git/URL/file dependencies in `overrides` (also nested), `resolutions` and `pnpm.overrides` | install | medium; info for a folder of the same repo |
| `package.json` start/dev/build/test | build | only if risky |
| `composer.json` scripts for install and autoload events | install | info; escalated by command and by the script it runs |
| `*.csproj` and other `*proj`, `*.props`, `*.targets`: build events and `<Exec>` | build | only if risky or longer than 2,000 characters |
| `.npmrc` custom registry or exec-style options | install | medium |
| `.yarnrc.yml` `yarnPath` | install | info for `.yarn/releases/yarn-*`, high otherwise |
| `.yarnrc` `yarn-path` (Yarn 1) | install | info for `.yarn/releases/yarn-*`, high otherwise |
| `binding.gyp` (npm runs node-gyp on install, no script needed) | install | info; medium with actions or `<!(...)`; higher by what they do |
| `.pnpmfile.cjs` / `pnpmfile.js` | install | medium, higher by what it does |
| `Dockerfile` and variants, `Containerfile` | build | medium: direct curl/wget piped into an interpreter in RUN; ADD from an HTTP(S) URL without a valid SHA-256 checksum |
| `compose.yaml`, `docker-compose.yml` and variants | build | high: literal `privileged: true` directly under a service |
| `.devcontainer/devcontainer.json` | open | `initializeCommand` medium (runs on your host); other commands info; privileged/docker.sock high |
| `devcontainer.json`, `.claude/settings.local.json`, `.cursor/mcp.json`, `.cursor/hooks.json`, `.vscode/mcp.json` that are symlinks out of the folder (or to nothing) | open | medium; the target is never read |
| `.claude/settings*.json` hooks, `statusLine`, `apiKeyHelper` and other settings that name a command | open | medium, escalated by command and by the script it runs |
| `.claude/settings*.json` `env` `*_BASE_URL`, proxies, `BASH_ENV`, `GIT_SSH_COMMAND`, `NODE_OPTIONS` other than memory and warnings; `enableAllProjectMcpServers`; `bypassPermissions` | open | high |
| `.cursor/hooks.json` commands | open | medium, escalated by command and by the script it runs |
| `.mcp.json`, `.cursor/mcp.json`, `.vscode/mcp.json`, `.gemini/settings.json`, `.codex/config.toml` | open | medium for local-process servers, info for remote URLs, high for an `env` that loads code or sets a proxy |
| `.gemini/settings.json` hooks and tool commands | open | medium, escalated by command |
| `AGENTS.md`, `CLAUDE.md`, `GEMINI.md`, `.cursorrules`, `.cursor/rules/*`, `.claude/commands`, copilot instructions | open | high: invisible Unicode; medium: hidden HTML comments with commands, risky commands |
| `.envrc` (direnv), `mise.toml` hooks, `_.source` and `exec()` | shell | info / medium |
| `setup.py` | install | info; escalated by content |
| `.pth` with `import`, `sitecustomize.py`, `usercustomize.py` | build | high / medium |
| `requirements*.txt`, `Pipfile` index overrides and URL dependencies | install | medium |
| `pyproject.toml` `backend-path` | install | medium |
| `pyproject.toml` `[build-system] requires` with a URL (`name @ https://...`) | install | medium |
| `.pre-commit-config.yaml` local hooks, `.husky/*` | commit | info |
| `.gitmodules` `update = !cmd`, `ext::`/`file:` URLs | install | high |
| `build.rs`, `.cargo/config.toml` runner/linker/wrapper | build | info / medium |
| `Makefile`, `*.sh`, `*.ps1`, `*.bat`, tool configs (`next.config.js`, `vite.config.*`, ...), `conftest.py` | build | quiet; only high when hidden code, encoded PowerShell, base64 + eval; medium for credential reads plus `curl`, `wget` or the like |
| Font/image/media files whose bytes are plain text | build | high |
| Source files with code after 80+ spaces/tabs on a long line, or with 8+ variation selectors or tag characters in a row | build | high; medium for 16 to 99 zero-width characters in a row |
| Huge single-line encoded blobs in non-minified source | build | medium when it is text again once decoded, info otherwise |
| `.git/config` and `.git/config.worktree` exec options, active `.git/hooks/*` (folder copied from a zip/tar), also of submodules and of repositories in subfolders | shell/commit | high |
| `[include] path` in `.git/config` (the included file is checked too when it is inside the folder) | shell | high |
| a committed folder laid out like a git repository (`HEAD` with `objects/` and `refs/`, or with `commondir`) whose config has exec options, or that has hooks | shell | high; hooks medium |
| `.github/workflows/*.yml` with `pull_request_target` that checks out the pull request's code | ci | high if a later step builds or runs that code; medium if not, or if there is a label/author/environment/permission gate, or only a read-only token |

## Command patterns

The command analyser flags: download piped into an interpreter, encoded PowerShell, persistence
(cron, launchd, schtasks, systemd, Run keys), `rm -rf ~`, decoded data that is run at once, credential/wallet paths, plain downloads,
base64 decoding, `eval`/`new Function`/`iex`, raw IP URLs, `sudo`, `chmod +x`, background processes, and
throw-away hosts (paste sites, webhooks, tunnels). See `COMMAND_RULES` in `whatfires/text.py`.

## Not covered (yet)

Folders called `node_modules`, `vendor`, `third_party`, `dist`, `build`, `target`, `Pods`, `venv`, `.venv`, `site-packages`, `.next`, `.tox`
and other caches are skipped, unless an auto-run command starts a file in one of them.

Other GitHub Actions problems (they run on GitHub, not on you): `workflow_run`, script injection through a pull request
title, a checkout hidden in a reusable workflow, a script or an `env:` variable. Dockerfile heredoc script contents, nonstandard escape directives,
shell wrappers (`curl ... | sudo bash`) and process substitution (`bash <(curl ...)`), arbitrary shell syntax, Compose inline maps,
anchors or interpolated privileges (the checks are text-based, not full Docker/YAML parsers). Gradle/Maven build files, Go `generate`,
Jupyter notebooks, obfuscated code inside ordinary source files. See the open issues.

Also not looked at: lockfiles (a changed `resolved` URL), Ruby (`Rakefile`, `Gemfile`, gemspecs), Xcode projects, JetBrains (`.idea`), Vim and Emacs local settings, Nix, `justfile`, `lefthook.yml`,
CMake, and the settings of other AI tools (Windsurf, Zed, opencode, Continue).
