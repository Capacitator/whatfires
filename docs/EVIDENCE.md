# Why this idea (research notes, 21 Dec 2026)

Method: GitHub REST search (stars, last push), Hacker News search, web search. Counts were taken on the day above and will drift.

## What I picked and the evidence

- **The risk is documented.** Trend Micro (analysis March, published April 2026; campaign "Void Dokkaebi"): 750+ infected repos, 500+ malicious VS Code task configs, payloads in font/image files. Check Point: Claude Code project files executed commands or leaked API keys on open (CVE-2025-59536, CVE-2026-21852). HN carried "Fake job recruiters hide malware in developer coding challenges" in Feb 2026.
- **The supply is weak.** About twenty "scan an untrusted repo" projects exist on GitHub, all with 0-13 stars and almost all created Oct-Dec 2026 (e.g. repo-sniff 4, polinrider-scanner 4, pkgxray 13). The closest big project, DataDog/guarddog (about 1,300 stars), is made for registry packages; it can also scan a folder.
- **The gap is small.** This note first said that no tool leads with *"what runs, and when?"*. That was wrong: preflight (first commit 21 Oct 2026, "Check a repository before you open it") and repo-trust-scan (12 Jul 2026) do. What whatfires adds is the order by when it fires, checks for `.git/config`, `.npmrc` and `pull_request_target`, and a list of what it cannot see. An earlier version of this note also claimed two things for whatfires alone that preflight does too: following a command into the scripts it starts, and a published false-alarm rate.

## Honest limits

The niche is young and getting crowded. This is a small checklist tool, not antivirus; quality on normal repos and fast fixes for false positives matter more than anything else.
