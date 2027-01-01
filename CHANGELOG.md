# Changelog

## 0.4.0

- Dockerfiles: a download that is run at once, and `ADD` from a URL without a checksum. Compose files: `privileged: true`.
  By @ramlokesh05 (#19), with a small shell reader added later, so that `curl x | VAR=1 sh`, `sh -c "$(curl x)"` and heredocs are seen too.
- `curl x | python3 -m json.tool` and the like only read a download, so they are no longer called high.
- For scripts that start on open or install: sees downloads written in JavaScript and Python, and looks into the files that the script loads.
- Looks for hidden code also in `.jsx`, `.tsx`, `.vue` and `.svelte`, for hidden text in the `AGENTS.md` and `CLAUDE.md` of subfolders, and for URL dependencies in a `Pipfile`.
- Settings at the top of the folder are read even when 20,000 other files come first.
- Commands in `.vscode` or `.claude` of a project in a subfolder are followed into the scripts of that project.
- A fake font or image that begins with the letters of a real one (`wOF2=1;...`) is reported.
- No longer wrong about old PostScript fonts, and about editor programs from `vendor/` or `node_modules/` that are not in the repo.
- The result no longer says that nothing runs on build: ordinary build and test commands were never listed.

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
