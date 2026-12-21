# Why this idea (research notes, 21 Dec 2026)

Method: GitHub REST search (stars, last push), Hacker News search, web search. Counts were taken on the day above and will drift.

## What I rejected

| Idea | Why not |
|---|---|
| Indian bank statement PDF to CSV | Indian-specific repos have 0-1 stars, but general "bank statement parser" repos top out around 70 stars and many paid tools exist. Low ceiling, and no real statements to test on. |
| Hinglish to Devanagari converter | Best existing repo has 37 stars; demand unproven; accuracy would need a dictionary and an eval set I cannot honestly produce. |
| Offline resume/ATS checker | Many repos with 0-2 stars, no leader, but no proven pain. |
| WhatsApp chat analyzer | 400+ repos, saturated with Streamlit clones. |

## What I picked and the evidence

- **The risk is documented.** Trend Micro (Mar 2026): 750+ infected repos, 500+ malicious VS Code task configs, payloads in font/image files. Check Point: Claude Code project files executed commands or leaked API keys on open (CVE-2025-59536, CVE-2026-21852). HN carried "Fake job recruiters hide malware in developer coding challenges" in Feb 2026.
- **The supply is weak.** About twenty "scan an untrusted repo" projects exist on GitHub, all with 0-13 stars and almost all created Oct-Dec 2026 (e.g. repo-sniff 4, polinrider-scanner 4, pkgxray 13). The closest big project, DataDog/guarddog (about 1,300 stars), scans registry packages, not the folder you just cloned.
- **The gap is framing and trust.** Most of the small ones are malware-signature scanners or tied to one campaign. None leads with *"what runs, and when?"* in plain words, and they are young, so quality is unproven.

## Honest ceiling

This is a useful small tool for a real, current problem, with no leader yet. It is not a guaranteed star machine: the niche is getting crowded quickly, and hundreds of stars would be a good outcome. Stars will depend on the README being clear, the tool being quiet on normal repos, and people trying it on their own recruiter repos.
