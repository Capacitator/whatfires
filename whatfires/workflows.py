"""Find GitHub workflows that hand their secrets to code from a pull request.

`pull_request_target` runs with the repository's own token and secrets, even for a pull request from a stranger's
fork. That is fine until the workflow also checks out the pull request's code. This is a line-based reader for the
way workflows are normally written, not a YAML parser (standard library only).
"""
from __future__ import annotations

import re

TRIGGER = "pull_request_target"

_PR_CODE = (r"(?:github\.event\.pull_request\.(?:head\.(?:sha|ref|label|repo\.\w+)|merge_commit_sha)|github\.head_ref|refs/pull/)")
_USES_CHECKOUT = re.compile(r"(?:^\s*(?:-\s+)?|[{,]\s*)[\"']?uses[\"']?\s*:\s*[\"']?actions/checkout@", re.M | re.I)
_PR_REF = re.compile(rf"(?:^|[\s{{,])[\"']?(?:ref|repository)[\"']?\s*:[^\n]{{0,300}}{_PR_CODE}")
_SHELL_CHECKOUT = re.compile(rf"\bgh\s+pr\s+checkout\b|\bgit\s+pull\b[^\n]{{0,300}}(?:\bpull/|{_PR_CODE})|"
                             rf"\bgit\s+(?:checkout|switch|reset|merge)\b[^\n]{{0,300}}{_PR_CODE}")
_FETCH = re.compile(r"\bgit\s+fetch\b[^\n]{0,300}\bpull/")
_SWITCH = re.compile(r"\bgit\s+(?:checkout|switch|reset|merge)\b(?!-)")  # not `git merge-base`
_RUNS_CODE = re.compile(
    r"\b(?:npm|pnpm|yarn|bun)\s+(?:ci|i|install|run|test|build|exec)\b|\b(?:yarn|pip3?\s+install|uv\s+(?:run|sync|pip)|poetry\s+(?:install|run)|"
    r"make|pytest|tox|nox|bundle|rake|mvn|gradle|docker\s+(?:build|compose))\b|\b(?:cargo|go|dotnet)\s+(?:build|test|run|generate)\b|"
    r"\b(?:python[\d.]*|node|ruby|bash|sh|pwsh)\s+[\w./-]*[\w-]\.\w+|(?:^|[\s;&|])\./[\w.-]+|"
    r"^\s*(?:-\s+)?uses\s*:\s*[\"']?\./", re.M)  # local action
_NOT_FORKS = re.compile(
    r"head\.repo\.full_name\s*==\s*github\.(?:repository|event\.repository\.full_name)\b|"
    r"github\.repository\s*==\s*github\.event\.pull_request\.head\.repo\.full_name|"
    r"!\s*github\.event\.pull_request\.head\.repo\.fork\b|head\.repo\.fork\s*(?:==\s*false|!=\s*true)|"
    rf"github\.event_name\s*!=\s*['\"]{TRIGGER}['\"]|github\.event_name\s*==\s*['\"](?!{TRIGGER}['\"])|"
    r"(?<![!\w.])github\.event\.pull_request\.merged\b(?!\s*(?:==\s*false|!=))")
_GATE = re.compile(r"label|author_association|github\.actor|pull_request\.user\.login|"
                   r"head\.repo\.full_name|github\.triggering_actor", re.I)
_PERMISSION_CHECK = re.compile(r"check-(?:user-|actor-)?permission|getCollaboratorPermissionLevel|"
                               r"collaborators/[^\n]{0,200}/permission", re.I)
_SECRET = re.compile(r"\bsecrets\s*(?:\.\s*(?!GITHUB_TOKEN\b)\w|\[)|\btoJSON\s*\(\s*secrets\b|^\s*secrets\s*:\s*inherit", re.M)


def _indent(line: str) -> int:
    return len(line) - len(line.lstrip(" "))


def _lines(text: str) -> list:
    """[(line number, line)] without comments and blank lines. Long lines are cut, like in analyze_text."""
    out = []
    for n, line in enumerate(text.lstrip("\ufeff").split("\n"), 1):
        line = re.sub(r"(?:^|(?<=\s))#.*", "", line[:3000]).rstrip()
        if line:
            out.append((n, line))
    return out


def _children(lines: list) -> list:
    """Split a block into [(key, lines)] by the keys at its own indentation."""
    if not lines:
        return []
    ind, out = _indent(lines[0][1]), []
    for n, line in lines:
        m = re.match(r"\s*[\"']?([\w.-]+)[\"']?\s*:(?:\s|$)", line) if _indent(line) == ind else None
        if m:
            out.append((m.group(1), [(n, line)]))
        elif out:
            out[-1][1].append((n, line))
    return out


def _shell_checkout(text: str) -> bool:
    # a fetch alone is harmless (often done for a diff); it has to be checked out too
    return bool(_SHELL_CHECKOUT.search(text) or _FETCH.search(text) and _SWITCH.search(text))


def _items(lines: list) -> list:
    """Split the body of `steps:` into one list of lines per `- ` item."""
    if not lines:
        return []
    ind, out = _indent(lines[0][1]), []
    for n, line in lines:
        if _indent(line) == ind and line.lstrip().startswith("-"):
            out.append([])
        if out:
            out[-1].append((n, line))
    return out


def _text(lines: list) -> str:
    return "\n".join(line for _, line in lines)


def _step(lines: list) -> dict:
    """Keys of one step: "- if: x" is read as "  if: x"."""
    return dict(_children([(lines[0][0], lines[0][1].replace("-", " ", 1))] + lines[1:]))


def _condition(body: dict) -> str:
    """The `if:` of a job or a step, on one line."""
    return " ".join(_text(body.get("if", [])).split())


def _runs_code(step: list) -> bool:
    body = _step(step)  # not the name: "make a comment" is not `make`
    return bool(_RUNS_CODE.search(_text(body.get("run", []) + body.get("uses", [])).replace("run:", "", 1)))


def _keeps_forks_out(cond: str) -> bool:
    return "||" not in cond and "!(" not in cond.replace(" ", "") and bool(_NOT_FORKS.search(cond))


def _has_trigger(block: list) -> bool:
    first = block[0][1].split(":", 1)[1]
    if first.strip():  # on: x, on: [x, y], on: {x: ...}
        return bool(re.search(rf"\b{TRIGGER}\b", _text(block)))
    ind = _indent(block[1][1]) if len(block) > 1 else 0
    return any(re.match(rf"\s*(?:-\s*)?[\"']?{TRIGGER}\b", line) for _, line in block[1:] if _indent(line) == ind)


def _read_only(block: list) -> bool:
    return bool(block) and "write" not in _text(block)


def _behind_a_gate(jobs: dict) -> set:
    """Jobs with a gate, plus every job that needs one of them, directly or through another job."""
    needed_by, todo = {}, []
    for job, body in jobs.items():
        for n in re.findall(r"[\w-]+", _text(body.get("needs", []))):
            needed_by.setdefault(n, []).append(job)
        if "environment" in body or _GATE.search(_condition(body)):
            todo.append(job)
        elif _PERMISSION_CHECK.search(_text(body.get("steps", []))):
            todo.append(("after", job))
    seen = set()
    while todo:
        job = todo.pop()
        if isinstance(job, tuple):  # the check protects the jobs after it, not the job it is in
            todo += needed_by.get(job[1], [])
        elif job not in seen:
            seen.add(job)
            todo += needed_by.get(job, [])
    return seen


def risky_checkouts(text: str) -> list:
    """[(severity, job, line, why, snippet)], at most one per job."""
    if TRIGGER not in text:
        return []
    top = dict(_children(_lines(text)))
    if "on" not in top or not _has_trigger(top["on"]):
        return []
    out = []
    shared = _text(top.get("env", []))  # what each job gets; a secret in another job is out of reach
    jobs = {job: dict(_children(block[1:])) for job, block in _children(top.get("jobs", [])[1:])}
    behind_gate = _behind_a_gate(jobs)
    for job, body in jobs.items():
        job_if = _condition(body)
        if _keeps_forks_out(job_if):
            continue
        steps = _items(body.get("steps", [])[1:])
        for i, step in enumerate(steps):
            step_text, step_if = _text(step), _condition(_step(step))
            by_action = _USES_CHECKOUT.search(step_text) and _PR_REF.search(step_text)
            if not (by_action or _shell_checkout(step_text)) or _keeps_forks_out(step_if):
                continue
            later = steps[i + 1:] if by_action else steps[i:]
            folder = re.search(r"^\s*path\s*:\s*[\"']?(?:\./)?([\w./-]+)", step_text, re.M) if by_action else None
            runs = any(_runs_code(s) and (not folder or folder.group(1) in _text(s))
                       and not _keeps_forks_out(_condition(_step(s))) for s in later)
            why = ["anyone who opens a pull request chooses this code, and the job has the repository's token and secrets"]
            if runs:
                why.append("a later step builds or runs it")
            gated = (job in behind_gate or _GATE.search(step_if)
                     or any(_PERMISSION_CHECK.search(_text(s)) for s in steps[:i]))
            if gated:
                why.append("there is a condition, an environment or a permission check in front of it; check that it really stops strangers")
            harmless = _read_only(body.get("permissions") or top.get("permissions", [])) and not (
                _SECRET.search(shared) or any(_SECRET.search(_text(part)) for part in body.values()))
            if harmless:
                why.append("the token is read-only and no other secret is used, which limits the damage")
            line = next((x for x in step if _PR_REF.search(x[1]) or _SHELL_CHECKOUT.search(x[1]) or _FETCH.search(x[1])), step[0])
            out.append(("high" if runs and not gated and not harmless else "medium", job, line[0], "; ".join(why),
                        line[1].strip()))
            break
    return out
