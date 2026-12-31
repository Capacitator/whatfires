# Changelog

## Not released yet

- Dockerfiles: a download that is piped into a shell, and `ADD` from a URL without a checksum. Compose files: `privileged: true`.
  By @ramlokesh05 (#19).

## 0.3.0

- Reports npm `overrides` (also nested), yarn `resolutions` and `pnpm.overrides` that replace a package with one from git or a URL.
  By @KangW1201 (#17).

## 0.2.1

- First version on PyPI: `pipx install whatfires`. The code is the same as 0.2.0.

## 0.2.0

- Far fewer wrong alarms, measured on 474 popular repositories: see docs/NOISE-SAMPLE.md.
- New places: Gemini CLI hooks, Codex MCP servers, more Claude Code settings, Composer scripts, build events of .NET projects, git folders of submodules and in subfolders.
- New hiding tricks: programs in variation selectors, code far to the right on a line of its own, compressed or reversed blobs, more ways to write encoded PowerShell.
- Reads long lines and commands to the end, and says when a limit cut something off.
- Hostile files no longer make it slow, use much memory, or end in a traceback.
- Does not run Python files of the folder it scans.

## 0.1.0

First version.
