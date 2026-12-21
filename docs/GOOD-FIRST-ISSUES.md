# Good first issues (drafts, to be pasted as GitHub issues)

Suggested labels: `good first issue`, `detector`, `docs`, `help wanted`.

## 1. Detect risky `.github/workflows` that run on `pull_request_target` with checkout of PR code
**Labels:** good first issue, detector
Actions do not run on your machine, but a repo you fork can still leak secrets this way. Add a `when="shell"`-style note or a new `when` value `ci`. Add one must-flag test and one look-alike that stays quiet.

## 2. Gradle and Maven: report `exec`, `Exec` tasks and `<exec-maven-plugin>`
**Labels:** good first issue, detector
`build.gradle(.kts)` and `pom.xml` run code on build. Report only when the command looks risky (reuse `analyze_text`). Fixture + stays-quiet test required.

## 3. Dockerfile: flag `curl | sh`, `ADD http://`, and `--privileged` in compose files
**Labels:** good first issue, detector
Keep it quiet for `apt-get install`. Docs entry in WHAT-IT-CHECKS.md.

## 4. `--format markdown` output for pasting into issues and chats
**Labels:** good first issue
A third renderer next to `render_text` and `render_json` in `report.py`. No colour codes, tables allowed.

## 5. Read `.whatfires-ignore` to silence known findings
**Labels:** good first issue
One `rule:path` per line. Needs a test and a README paragraph. Important for using it in CI on your own repo.

## 6. Windows: check `.bat`/`.cmd`/`.ps1` patterns and `tasks.json` `windows` overrides
**Labels:** detector, help wanted
`tasks.json` can override `command` per OS. Currently merged into one string; verify and add tests with CRLF files.

## 7. Jupyter notebooks: list cells with `!` shell magics and `%%bash`
**Labels:** detector
Parse `.ipynb` JSON safely (never execute). Medium when it downloads or pipes to a shell.

## 8. Translate the README: Hindi, Traditional Chinese, Spanish, Portuguese
**Labels:** good first issue, docs
Put it in `docs/README.<lang>.md`, keep code blocks in English, link it from the README.

## 9. Real-world false-positive report
**Labels:** help wanted, detection
Run `whatfires` on 5 popular repos you know and open an issue for each `high` or surprising `medium`. This is the best way to improve it.

## 10. Add a `pre-commit` hook definition (`.pre-commit-hooks.yaml`)
**Labels:** good first issue
So other repos can run `whatfires` in CI the same way this one does.
