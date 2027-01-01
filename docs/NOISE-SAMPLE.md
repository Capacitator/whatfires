# Noise sample (how often does it cry wolf?)

Run on 2 Jan 2027, version 0.4.0, Linux, Python 3.13, over the newest commit (`git clone --depth 1`) of 764 open source repositories on GitHub.
Nothing was installed, built or executed. There are four groups:

- **474 popular ones**, picked by hand from 18 fields, such as JavaScript, Python, Go, Rust, C, C#, Java, PHP, Ruby, Swift, data science, DevOps, AI agents, VS Code
  extensions, tutorials. Their wrong alarms were used to fix the rules in December, so this column is friendlier than it should be.
- **90 other popular ones**, picked by hand after that.
- **100 popular ones picked by GitHub search** (3,000 to 60,000 stars), new for this run.
- **100 small ones picked by GitHub search** (20 to 300 stars), new for this run.

The names of the popular ones are in [NOISE-REPOS.txt](NOISE-REPOS.txt). The small ones are mostly the project of one person, so they are not named here.

| highest finding | 474 popular | 90 other popular | 100 popular by search | 100 small by search |
|---|---|---|---|---|
| high | 20 | 2 | 3 | 2 |
| medium | 140 | 37 | 18 | 24 |
| info / nothing | 314 | 51 | 79 | 74 |

Version 0.2.0 on the same commits: 15, 2, 2 and 3 high, and 125, 36, 16 and 19 medium. The difference is mostly the new check of Dockerfiles and Compose files.

A first run on the two new groups had two wrong high findings, an old PostScript font with the wrong name and an editor setting for a program from `vendor/`. They were fixed,
and the table is from the run after that. So these columns are also not quite untouched.

Time per repository: 0.19 seconds in the middle, 6.5 at most. It stops after 20,000 files and says so (31 of the 764).

## What was high

- Right (36 of 37 findings): a Compose service with full privileges (12), a privileged devcontainer (11), scripts and tests that start encoded PowerShell (6),
  a devcontainer that downloads an installer and runs it (3), a yarn file in an unusual place (2), `bypassPermissions` (1), `enableAllProjectMcpServers` (1).
  All harmless there as far as I can see, all things you would want to know about in a repo from a stranger.
- Wrong (1 of 37): a test that checks that `rm -rf ~` is refused was read as a command.

## What was medium, most often

A Dockerfile that downloads a script and runs it (59 repositories), git and URL dependencies (40), Claude Code hooks (35), MCP servers (28), devcontainer commands with `sudo` or a
download (24), `ADD` from a URL (15), `pull_request_target` workflows with a check in front (13). Most of it is ordinary, and it says what will run, not that it is bad.

## Limits of this number

- It measures false alarms only. It says nothing about detection rate: no real malware was used.
- One person judged what is right and wrong.
- Run `python3 tools/sample_run.py ~/path/to/clones/*/` from a clone of this repository on your own clones, and open an issue for any `high` that looks wrong.
