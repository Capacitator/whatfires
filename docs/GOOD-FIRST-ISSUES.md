# Good first issues (drafts, to be pasted as GitHub issues)

Suggested labels: `good first issue`, `detector`, `docs`, `help wanted`.

## 1. Gradle and Maven: report `exec`, `Exec` tasks and `<exec-maven-plugin>`
**Labels:** good first issue, detector
`build.gradle(.kts)` and `pom.xml` run code on build. Report only when the command looks risky (reuse `analyze_text`). Fixture + stays-quiet test required.

## 2. Dockerfile: flag `curl | sh`, `ADD http://`, and `--privileged` in compose files
**Labels:** good first issue, detector
Keep it quiet for `apt-get install`. Docs entry in WHAT-IT-CHECKS.md.

## 3. Windows: check `.bat`/`.cmd`/`.ps1` patterns and `tasks.json` `windows` overrides
**Labels:** detector, help wanted
`tasks.json` can override `command` per OS. Currently merged into one string; verify and add tests with CRLF files.

## 4. Jupyter notebooks: list cells with `!` shell magics and `%%bash`
**Labels:** detector
Parse `.ipynb` JSON safely (never execute). Medium when it downloads or pipes to a shell.

## 5. Translate the README: Hindi, Traditional Chinese, Portuguese
**Labels:** good first issue, docs
Put it in `docs/README.<lang>.md`, keep code blocks in English, link it from the README.

## 6. Real-world false-positive report
**Labels:** help wanted, detection
Run `whatfires` on 5 popular repos you know and open an issue for each `high` or surprising `medium`. This is the best way to improve it.

## 7. Add a `pre-commit` hook definition (`.pre-commit-hooks.yaml`)
**Labels:** good first issue
So other repos can run `whatfires` in CI the same way this one does.
