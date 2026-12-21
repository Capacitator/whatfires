# Launch plan (honest version)

No fake stars, no asking friends to "star for me", no multi-posting the same text everywhere on one day.
Goal: let people who actually have this problem find it, try it, and tell us when it is wrong.

## Before posting (checklist)
- [ ] Sufal approves creating `Capacitator/whatruns` (not done yet; nothing has been pushed).
- [ ] Add repo description + topics: `security`, `supply-chain-security`, `vscode`, `static-analysis`, `cli`, `python`, `devsecops`, `job-scams`.
- [ ] Add the social preview image (render `docs/demo.svg` to PNG, 1280x640).
- [ ] Publish the 10 drafts from GOOD-FIRST-ISSUES.md as issues; label them.
- [ ] Tag `v0.1.0`; test `pip install git+https://github.com/Capacitator/whatruns` on a clean machine.
- [ ] Read the README as a stranger. 10 seconds: does it say what it does and show the picture?

## Week 1: Show HN, once
Title: `Show HN: Whatruns – list what a cloned repo will run when you open or install it`
First comment (write it yourself, in your own words): why you built it (fake recruiter repos, AI-agent configs), what it is not (not antivirus), the measured noise table, and the limits. Ask for false positives. Post on a weekday around 8-10am US Eastern (about 9-11pm in Taiwan). Stay online and reply to every comment honestly, including "this already exists" (link them, compare, learn).

## Week 1-2: the people with the problem (one post each, read each community's rules first)
- r/netsec: only if it has a real technical writeup; otherwise skip. Self-promo rules are strict.
- r/cybersecurity (read the weekly self-promotion thread rules), r/vscode, r/ClaudeAI / r/ClaudeCode (angle: AI-tool project configs), r/programming is usually hostile to self-posts: skip.
- r/developersIndia and r/cscareerquestions: angle is "fake recruiter coding tests", teach the habit first, tool second. Check rules on self-promotion.
- r/Taiwan / Taiwan dev communities (PTT Soft_Job, Facebook groups): short Mandarin post with the demo picture (write in Sufal's own voice).
- dev.to or a personal post "I scanned 171 repos for what runs when you open them" with the numbers table: this is the content that earns trust.

## Ongoing
- Answer issues fast; every false positive fixed is a README line ("fixed in v0.1.x thanks to ...").
- Submit to awesome lists only where it truly fits (e.g. awesome-security style lists), one PR each, following their contribution rules.
- Do not buy stars, do not use star-for-star groups, do not mass DM. Accounts that do this get flagged by GitHub and by the community.

## What success looks like
Tens of stars from real users and a few contributed detectors in month 1 would be a healthy start; hundreds would be a very good outcome. If the first false-positive reports are not turning into fixes within days, stop promoting and fix quality first.
