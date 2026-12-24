"""pull_request_target workflows: which ones hand secrets to a stranger's code, and which are fine."""
import time
import unittest

from test_scan import rules, scan

BAD = """name: test
on:
  pull_request_target:
    types: [opened, synchronize]
jobs:
  test:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
        with:
          ref: ${{ github.event.pull_request.head.sha }}
      - run: npm ci && npm test
"""
RULE = "workflow-pr-target"


def wf(text, name=".github/workflows/ci.yml"):
    return [f for f in scan({name: text}).findings if f.rule == RULE]


class MustFlag(unittest.TestCase):
    def high(self, text):
        self.assertEqual([f.severity for f in wf(text)], ["high"], text)

    def medium(self, text):
        self.assertEqual([f.severity for f in wf(text)], ["medium"], text)

    def test_checkout_of_pr_head_then_build_is_high(self):
        f = wf(BAD)[0]
        self.assertEqual((f.severity, f.when, f.line), ("high", "ci", 11))
        self.assertIn('"test"', f.title)

    def test_other_ways_to_write_the_trigger(self):
        old = BAD[BAD.index("on:"):BAD.index("jobs:")]
        for on in ("on: pull_request_target\n", "on: [push, pull_request_target]\n", "'on':\n  - push\n  - pull_request_target\n",
                   '"on": {pull_request_target: {types: [opened]}}\n', "on:\n  push:\n  pull_request_target:\n"):
            self.high(BAD.replace(old, on))

    def test_other_ways_to_get_the_code(self):
        step = BAD[BAD.index("      - uses"):BAD.index("      - run")]
        for s in ("      - uses: actions/checkout@v4\n        with: {ref: '${{ github.head_ref }}'}\n",
                  "      - {uses: actions/checkout@v4, with: {ref: 'refs/pull/${{ github.event.number }}/merge'}}\n",
                  "      - name: get\n        with:\n          repository: ${{ github.event.pull_request.head.repo.full_name }}\n"
                  "        uses: 'actions/checkout@v4'\n",
                  "      - run: gh pr checkout ${{ github.event.number }}\n",
                  "      - run: |\n          git fetch origin pull/${{ github.event.number }}/head:pr\n          git checkout pr\n"):
            self.high(BAD.replace(step, s))

    def test_steps_not_indented_and_crlf(self):
        text = BAD.replace("      - ", "    - ").replace("        with:", "      with:").replace("          ref", "        ref")
        self.high(text)
        self.high(BAD.replace("\n", "\r\n"))

    def test_local_action_after_checkout_is_high(self):
        self.high(BAD.replace("run: npm ci && npm test", "uses: ./.github/actions/build"))

    def test_checkout_without_running_it_is_medium(self):
        self.medium(BAD.replace("npm ci && npm test", "cat README.md"))
        self.medium(BAD.replace("- run: npm ci && npm test", "- name: make a comment\n        run: echo hi"))

    def test_pr_code_in_its_own_folder(self):
        text = BAD.replace("          ref:", "          path: pr\n          ref:")
        self.medium(text)
        self.high(text.replace("npm ci", "cd pr && npm ci"))

    def test_gates_and_read_only_tokens_are_medium(self):
        job = "    runs-on: ubuntu-latest\n"
        self.medium(BAD.replace(job, job + "    if: contains(github.event.pull_request.labels.*.name, 'safe to test')\n"))
        self.medium(BAD.replace(job, job + "    environment: external\n"))
        self.medium(BAD.replace("  test:\n", "  ok:\n    environment: external\n    steps:\n      - run: 'true'\n  test:\n    needs: [ok]\n"))
        check = "      - uses: actions-cool/check-user-permission@v2\n"
        self.medium(BAD.replace("    steps:\n", "    steps:\n" + check))
        self.medium(BAD.replace("  test:\n", "  who:\n    steps:\n" + check + "  lint:\n    needs: who\n  test:\n    needs: [lint, test]\n"))
        self.medium(BAD.replace("jobs:", "permissions:\n  contents: read\njobs:"))
        self.high(BAD.replace("jobs:", "permissions:\n  contents: read\njobs:").replace("npm test", "npm test ${{ secrets.NPM }}"))
        self.high(BAD.replace("jobs:", "permissions:\n  contents: write\njobs:"))

    def test_secret_that_another_job_has(self):
        text = BAD.replace("jobs:\n", "permissions: read-all\njobs:\n  other:\n    runs-on: x\n    env:\n      A: ${{ secrets.A }}\n    steps: []\n")
        self.medium(text)
        self.high(text.replace("jobs:\n", "env:\n  B: ${{ secrets.B }}\njobs:\n"))
        self.high(text.replace("jobs:\n", "env:\n  B: ${{ toJSON(secrets) }}\njobs:\n"))
        self.high(text.replace("npm test\n", "npm test\n        env:\n          C: ${{ secrets.C }}\n"))

    def test_same_repo_check_with_a_way_around_it_is_still_reported(self):
        self.medium(BAD.replace("    runs-on: ubuntu-latest\n", "    if: >-\n      github.event.pull_request.head.repo.full_name == github.repository\n"
                                "      || github.event.action == 'labeled'\n"))


class StaysQuiet(unittest.TestCase):
    def quiet(self, text, name=".github/workflows/ci.yml"):
        self.assertEqual(wf(text, name), [], text)

    def test_ordinary_pull_request_trigger(self):
        self.quiet(BAD.replace("pull_request_target", "pull_request"))

    def test_labeler_that_never_checks_out_the_pr(self):
        self.quiet("on: pull_request_target\njobs:\n  label:\n    steps:\n      - uses: actions/labeler@v5\n")

    def test_checkout_of_the_base_branch(self):
        self.quiet(BAD.replace("        with:\n          ref: ${{ github.event.pull_request.head.sha }}\n", ""))
        self.quiet(BAD.replace("head.sha", "base.sha"))

    def test_trigger_only_mentioned(self):
        self.quiet(BAD.replace("  pull_request_target:", "  pull_request:  # not pull_request_target"))
        self.quiet(BAD.replace("  pull_request_target:\n    types: [opened, synchronize]", "  push:\n    branches:\n      - pull_request_target"))

    def test_risky_ref_only_in_a_comment_or_a_condition(self):
        self.quiet(BAD.replace("          ref:", "          # ref:"))
        self.quiet(BAD.replace("        with:\n          ref: ", "        if: "))

    def test_forks_are_kept_out(self):
        job = "    runs-on: ubuntu-latest\n"
        for cond in ("github.event.pull_request.head.repo.full_name == github.repository", "github.event.pull_request.merged == true",
                     "${{ !github.event.pull_request.head.repo.fork }}", "github.event_name != 'pull_request_target'",
                     "github.event_name == 'push'"):
            self.quiet(BAD.replace(job, job + f"    if: {cond}\n"))
            self.quiet(BAD.replace("        with:", f"        if: {cond}\n        with:"))
        for cond in ("github.event.pull_request.merged == false", "github.event_name == 'pull_request_target'",
                     "${{ !(github.event_name == 'push') }}"):
            self.assertTrue(wf(BAD.replace(job, job + f"    if: {cond}\n")), cond)

    def test_fetching_the_pr_only_for_a_diff(self):
        self.quiet("on: pull_request_target\njobs:\n  a:\n    steps:\n      - run: |\n"
                   "          git fetch origin pull/${{ github.event.number }}/head:pr\n          git diff --stat HEAD pr\n")

    def test_merge_base_is_not_merge(self):
        text = BAD[:BAD.index("      - uses:")] + ("      - run: |\n          git fetch origin pull/${{ github.event.number }}/head:pr\n"
                                                  "          git %s pr origin/main\n          npm test\n")
        self.assertEqual((len(wf(text % "merge-base")), len(wf(text % "merge"))), (0, 1))

    def test_only_the_folder_github_reads(self):
        self.quiet(BAD, "docs/ci.yml")
        self.quiet(BAD, "sub/.github/workflows/ci.yml")


class Hostile(unittest.TestCase):
    def test_garbage_does_not_crash(self):
        for t in ("", "on:", "on:\njobs:", "on: pull_request_target", "on: pull_request_target\njobs:\n  a:\n    steps:\n      -\n",
                  "on: pull_request_target\njobs: 5\n", "on:\n  pull_request_target\njobs:\n\ta:\n\t- x\n", "\ufeff" + BAD,
                  "on: pull_request_target\n- a\njobs:\n  a:\n    steps: []\n    needs: 5\n", "- pull_request_target\n", "\0pull_request_target"):
            self.assertNotIn("scan-error", rules(scan({".github/workflows/a.yml": t})), repr(t))

    def test_escape_codes_in_a_job_line_are_neutralised(self):
        f = wf(BAD.replace("head.sha }}", "head.sha }} \x1b[2J"))[0]
        self.assertNotIn("\x1b", f.snippet)

    def test_big_files_are_fast(self):
        head = "on: pull_request_target\njobs:\n  a:\n    steps:\n      - uses: actions/checkout@v4\n"
        for filler in ("ref: " * 600 + "\n", "git fetch pull/ " * 180 + "\n", "      - run: a\n", "  j:\n", "  j%d: {}\n" % 1,
                       "        run: " + "sh a.a" * 400 + "\n", " " * 2900 + "x\n", "if: !" * 500 + "\n", "make" * 700 + "\n"):
            t = time.process_time()  # CPU time, so a busy machine does not fail this
            scan({".github/workflows/a.yml": head + filler * (900_000 // len(filler))})
            self.assertLess(time.process_time() - t, 5, filler[:20])

    def test_long_chain_of_jobs_is_fast(self):
        t = time.process_time()
        body = BAD[BAD.index("    runs-on"):]
        jobs = "".join(f"  j{i}:\n    needs: j{i - 1}\n" + body for i in range(4000))
        self.assertTrue(wf("on: pull_request_target\njobs:\n" + jobs))
        self.assertLess(time.process_time() - t, 10)


if __name__ == "__main__":
    unittest.main()
