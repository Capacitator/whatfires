# Why this idea (research notes, 21 Dec 2026)

Method: GitHub REST search (stars, last push), Hacker News search, web search. Counts were taken on the day above and will drift.

## What I picked and the evidence

- **The risk is documented.** Trend Micro (analysis March, published April 2026; campaign "Void Dokkaebi"): 750+ infected repos, 500+ malicious VS Code task configs, payloads in font/image files. Check Point: Claude Code project files executed commands or leaked API keys on open (CVE-2025-59536, CVE-2026-21852). HN carried "Fake job recruiters hide malware in developer coding challenges" in Feb 2026.
- **The supply is weak.** About twenty "scan an untrusted repo" projects exist on GitHub, all with 0-13 stars and almost all created Oct-Dec 2026 (e.g. repo-sniff 4, polinrider-scanner 4, pkgxray 13). The closest big project, DataDog/guarddog (about 1,300 stars), scans registry packages, not the folder you just cloned.
- **The gap is framing and trust.** Most of the small ones are malware-signature scanners or tied to one campaign. None leads with *"what runs, and when?"* in plain words, and they are young, so quality is unproven.

## Honest limits

The niche is young and getting crowded. This is a small checklist tool, not antivirus; quality on normal repos and fast fixes for false positives matter more than anything else.
