# Noise sample (how often does it cry wolf?)

Run on 24 Dec 2026, version 0.2.0, Linux, Python 3.13, over the newest commit (`git clone --depth 1`) of **474 popular open-source repositories**,
picked by hand from 18 fields, such as JavaScript, Python, Go, Rust, C, C#, Java, PHP, Ruby, Swift, data science, DevOps, AI agents, VS Code
extensions, tutorials, hobby projects. The names are in [NOISE-REPOS.txt](NOISE-REPOS.txt). Nothing was installed, built or executed.

The first run, with version 0.1.0, had a high finding in 28 of them, and 16 of its 38 high statements were wrong. Those were used to fix the rules,
so the first column below is friendlier than fresh repositories would give. Hence the second column: **90 other repositories**, run once.

| highest finding | 474 repos, 0.1.0 | the same, 0.2.0 | 90 others, 0.2.0 |
|---|---|---|---|
| high | 28 | 15 | 3 |
| medium | 158 | 124 | 35 |
| info / nothing | 288 | 335 | 52 |

Time per repository: 0.16 seconds in the middle, 3 at most (17,551 files). It stops after 20,000 files and says so (20 of the 474).

## What was high

- Right (20 of 22 findings): a devcontainer that is privileged (10), or downloads an installer and runs it (3), tests that start encoded PowerShell (4),
  a yarnPath in an unusual place (2), `enableAllProjectMcpServers` (1). All harmless there, all things you would want to know about in a repo from a stranger.
- Wrong (2 of 22): a test that checks that the text `rm -rf ~` is refused was read as a command, and `../.yarn/releases/` was called unusual (fixed after this run).

## What was medium, most often

Claude Code hooks, git and URL dependencies, MCP servers, other package servers, `pull_request_target` workflows with a check in front, devcontainer commands with `sudo` or a
download. Most of it is ordinary, and it says what will run, not that it is bad.

## Limits of this number

- Popular projects are cleaner than hobby repositories. Yours may look worse.
- It measures false alarms only. It says nothing about detection rate: no real malware was used.
- One person judged what is right and wrong.
- Run `python3 tools/sample_run.py ~/path/to/clones/*/` on your own clones, and open an issue for any `high` that looks wrong.
