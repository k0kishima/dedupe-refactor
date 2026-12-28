"""Check the dedupe-refactor nightly ledger script against throwaway git repositories.

Each test creates a bare origin and a working checkout in a temporary directory and replaces gh
and npx with fake scripts. No real GitHub, no real user's ~/.claude, no network.
"""

import contextlib
import copy
import datetime as dt
import importlib.util
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import textwrap
import unittest
from unittest import mock

SCRIPT = Path(__file__).resolve().parents[1] / "skills/dedupe-refactor/scripts/dedupe_ledger.py"
spec = importlib.util.spec_from_file_location("dedupe_ledger", SCRIPT)
dedupe_ledger = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = dedupe_ledger
spec.loader.exec_module(dedupe_ledger)

PREFIX = "claude/nightly-dedupe-"
NOW = "2026-12-05T03:00:00+09:00"
RECENT_FULL_SCAN = "2026-12-01T03:00:00+09:00"
LEDGER_DIR = ".maintenance/dedupe"

FAKE_GH = textwrap.dedent(
    """\
    import json, os, sys
    path = os.environ.get("FAKE_GH_FIXTURE", "")
    if not os.path.exists(path):
        sys.exit(1)
    data = json.load(open(path))
    args = sys.argv[1:]
    if args[:2] == ["pr", "list"]:
        # Like the real gh, return only the fields asked for with --json (so a forgotten field shows up)
        fields = args[args.index("--json") + 1].split(",")
        # Like the real gh, return only the first --limit PRs (30 by default); list prs newest first
        limit = int(args[args.index("--limit") + 1]) if "--limit" in args else 30
        prs = data.get("prs", [])[:limit]
        print(json.dumps([{k: v for k, v in pr.items() if k in fields} for pr in prs]))
        sys.exit(0)
    if args[:2] == ["issue", "view"]:
        issue = data.get("issues", {}).get(args[2])
        if issue is None:
            sys.exit(1)
        print(json.dumps(issue))
        sys.exit(0)
    sys.exit(1)
    """
)

# A fake npx that writes a jscpd-report.json shaped like jscpd 5.4.3's to --output <dir>
FAKE_NPX = textwrap.dedent(
    """\
    import json, os, sys
    args = sys.argv[1:]
    out = args[args.index("--output") + 1]
    report = {
        "duplicates": [
            {"firstFile": {"name": "src/a.py", "start": 1}, "secondFile": {"name": "src/b.py", "start": 3},
             "fragment": "one", "lines": 9, "tokens": 48},
            {"firstFile": {"name": "lib/x.py", "start": 10}, "secondFile": {"name": "src/a.py", "start": 20},
             "lines": 12, "tokens": 100},
            {"firstFile": {"name": "lib/x.py", "start": 1}, "secondFile": {"name": "lib/y.py", "start": 1},
             "fragment": "three", "lines": 30, "tokens": 300},
        ],
        "statistics": {"total": {"clones": 3, "duplicatedLines": 51, "percentage": 12.5}},
    }
    with open(os.path.join(out, "jscpd-report.json"), "w") as handle:
        json.dump(report, handle)
    with open(os.environ["FAKE_NPX_ARGS"], "w") as handle:
        json.dump(args, handle)
    """
)


def make_item(item_id, **fields):
    item = {
        "id": item_id, "title": f"duplication {item_id}", "lens": 1, "priority": "high", "status": "open",
        "locations": ["src/a.py:1"], "plan": "consolidate them", "impact": "2 sites in src",
        "createdRun": "2026-12-01", "updatedRun": "2026-12-01", "attempts": 0,
        "branch": None, "commit": None, "pr": None, "issue": None, "reason": None,
    }
    item.update(fields)
    return item


def make_finding(finding_id, **fields):
    finding = {"id": finding_id, "title": f"finding {finding_id}", "location": "src/a.py:2",
               "note": "the boundary value looks wrong", "status": "open", "issue": None, "createdRun": "2026-12-01"}
    finding.update(fields)
    return finding


def at(minutes):
    return (dt.datetime.fromisoformat(NOW) + dt.timedelta(minutes=minutes)).isoformat()


class LedgerTestCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(os.path.realpath(tmp.name))
        (self.tmp / "gitconfig").write_text(
            "[user]\n\tname = Test\n\temail = test@example.com\n"
            "[commit]\n\tgpgsign = false\n[init]\n\tdefaultBranch = main\n"
        )
        gh = self.tmp / "bin/gh"
        npx = self.tmp / "bin/npx"
        gh.parent.mkdir()
        gh.write_text(f"#!{sys.executable}\n" + FAKE_GH)
        npx.write_text(f"#!{sys.executable}\n" + FAKE_NPX)
        gh.chmod(0o755)
        npx.chmod(0o755)
        self.npx = npx
        self.gh_fixture = self.tmp / "gh.json"
        env = mock.patch.dict(os.environ, {
            "GIT_CONFIG_GLOBAL": str(self.tmp / "gitconfig"),
            "GIT_CONFIG_NOSYSTEM": "1",
            "DEDUPE_GH": str(gh),
            "DEDUPE_NPX": str(self.tmp / "bin/missing-npx"),
            "FAKE_GH_FIXTURE": str(self.gh_fixture),
            "FAKE_NPX_ARGS": str(self.tmp / "npx-args.json"),
        })
        env.start()
        self.addCleanup(env.stop)
        state_dir = self.tmp / "state"
        state_dir.mkdir()
        patcher = mock.patch.object(dedupe_ledger, "state_dir", lambda: str(state_dir))
        patcher.start()
        self.addCleanup(patcher.stop)
        self.set_gh(prs=[])

        self.remote = self.tmp / "remote.git"
        self.work = self.tmp / "work"
        self.dir = self.work / LEDGER_DIR
        self.git_in(self.tmp, "init", "-q", "--bare", "-b", "main", str(self.remote))
        self.git_in(self.tmp, "init", "-q", "-b", "main", str(self.work))
        self.git("remote", "add", "origin", str(self.remote))
        (self.work / "src").mkdir()
        (self.work / "src/a.py").write_text("a = 1\n")
        (self.work / "src/b.py").write_text("b = 1\n")
        self.dir.mkdir(parents=True)
        self.write_config()
        (self.dir / "jscpd.json").write_text('{"reporters": ["json"], "mode": "weak"}\n')
        self.write_ledger(self.base_ledger())
        self.commit_all("init")
        ledger = self.read_ledger()
        ledger["scan"]["lastScanCommit"] = self.head()
        self.write_ledger(ledger)
        self.commit_all("record the scan")
        self.git("push", "-q", "-u", "origin", "main")

    # --- helpers

    def git_in(self, cwd, *args):
        import subprocess

        proc = subprocess.run(["git", *args], cwd=str(cwd), capture_output=True, text=True)
        if proc.returncode != 0:
            raise AssertionError(f"git {args} failed: {proc.stderr}")
        return proc.stdout.strip()

    def git(self, *args):
        return self.git_in(self.work, *args)

    def head(self):
        return self.git("rev-parse", "HEAD")

    def commit_all(self, message):
        self.git("add", "-A")
        self.git("commit", "-q", "-m", message)

    def write_config(self, **overrides):
        config = copy.deepcopy(dedupe_ledger.DEFAULT_CONFIG)
        config["gates"] = [{"name": "test", "command": "true"}]
        config["caps"]["itemsPerRun"] = 3
        config["restricted"] = ["adding or updating dependencies"]
        for key, value in overrides.items():
            if isinstance(value, dict):
                config[key].update(value)
            else:
                config[key] = value
        (self.dir / "config.json").write_text(json.dumps(config, ensure_ascii=False, indent=2) + "\n")

    def base_ledger(self, **fields):
        ledger = dedupe_ledger.empty_ledger()
        ledger["scan"]["lastFullScanAt"] = RECENT_FULL_SCAN
        ledger.update(fields)
        return ledger

    def write_ledger(self, ledger):
        (self.dir / "ledger.json").write_text(json.dumps(ledger, ensure_ascii=False, indent=2) + "\n")

    def read_ledger(self):
        return json.loads((self.dir / "ledger.json").read_text())

    def update_ledger(self, **fields):
        ledger = self.read_ledger()
        ledger.update(fields)
        self.write_ledger(ledger)
        return ledger

    def items(self):
        return {item["id"]: item for item in self.read_ledger()["items"]}

    def set_gh(self, prs=None, issues=None):
        self.gh_fixture.write_text(json.dumps({"prs": prs or [], "issues": issues or {}}))

    def cli(self, *args, now=NOW):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = dedupe_ledger.main(["--dir", str(self.dir), "--now", now, *args])
        self.last_stderr = err.getvalue()
        return code, out.getvalue()

    def cli_json(self, *args, now=NOW):
        code, out = self.cli(*args, now=now)
        self.assertEqual(code, 0, self.last_stderr)
        return json.loads(out)

    def preflight(self, *args, now=NOW):
        return self.cli_json("preflight", *args, now=now)

    def push_pr_branch(self, number, branch, ledger, extra_file=None):
        """Put the ledger on a branch off the base and publish it to origin as refs/pull/<N>/head."""
        self.git("checkout", "-q", "-b", branch)
        if extra_file:
            (self.work / extra_file).write_text("x = 2\n")
        self.write_ledger(ledger)
        self.commit_all(f"nightly {branch}")
        sha = self.head()
        self.git("push", "-q", "origin", f"HEAD:refs/pull/{number}/head")
        self.git("checkout", "-q", "main")
        return sha


class ReconcileTest(LedgerTestCase):
    def test_pr_open_on_base_becomes_done(self):
        self.update_ledger(nextId=2, declinedStreak=1, items=[
            make_item("D-0001", status="pr-open", branch=PREFIX + "20261204", commit="abc1234")])
        self.commit_all("merged nightly PR")

        result = self.preflight()

        self.assertEqual(result["reconcile"]["done"], ["D-0001"])
        self.assertEqual(self.items()["D-0001"]["status"], "done")
        self.assertEqual(self.read_ledger()["declinedStreak"], 0)

    def closed_pr_scenario(self):
        self.update_ledger(nextId=2, items=[make_item("D-0001", title="A")])
        self.commit_all("base items")
        branch = PREFIX + "20261204"
        pr_ledger = self.read_ledger()
        pr_ledger["items"][0].update(status="pr-open", branch=branch, commit="abc1234")
        pr_ledger["items"].append(make_item("D-0002", title="B", priority="medium"))
        pr_ledger["findings"].append(make_finding("F-0001"))
        pr_ledger["nextId"], pr_ledger["nextFindingId"] = 3, 2
        sha = self.push_pr_branch(7, branch, pr_ledger, extra_file="src/c.py")
        # readable from refs/pull/7/head even after the branch is deleted
        self.git("branch", "-q", "-D", branch)
        self.set_gh(prs=[{"number": 7, "state": "CLOSED", "headRefName": branch, "headRefOid": sha,
                          "isCrossRepository": False}])
        return branch

    def test_closed_unmerged_pr_items_become_declined(self):
        self.closed_pr_scenario()

        result = self.preflight()

        items = self.items()
        self.assertEqual(result["reconcile"]["declined"], ["D-0001"])
        self.assertEqual(items["D-0001"]["status"], "declined")
        self.assertEqual(items["D-0001"]["pr"], 7)
        self.assertIn("PR #7", items["D-0001"]["reason"])
        self.assertEqual(items["D-0002"]["status"], "open")
        self.assertEqual(sorted(result["reconcile"]["imported"]), ["D-0002", "F-0001"])
        ledger = self.read_ledger()
        self.assertEqual(ledger["declinedStreak"], 1)
        self.assertEqual(ledger["reconciledPrs"], [7])
        self.assertEqual((ledger["nextId"], ledger["nextFindingId"]), (3, 2))

    def test_closed_pr_import_renumbers_colliding_ids(self):
        self.closed_pr_scenario()
        # another D-0002 was added on the base before the PR was closed
        ledger = self.update_ledger(nextId=3, items=[make_item("D-0001", title="A"),
                                                     make_item("D-0002", title="another duplication")])
        self.commit_all("another item on base")

        self.preflight()

        items = self.items()
        self.assertEqual(items["D-0002"]["title"], "another duplication")
        self.assertEqual(items["D-0003"]["title"], "B")
        self.assertEqual(self.read_ledger()["nextId"], 4)
        self.assertEqual(len(items), len(ledger["items"]) + 1)

    def test_locally_merged_closed_pr_is_not_declined(self):
        self.update_ledger(nextId=2, items=[make_item("D-0001")])
        self.commit_all("base items")
        branch = PREFIX + "20261204"
        pr_ledger = self.read_ledger()
        pr_ledger["items"][0].update(status="pr-open", branch=branch, commit="abc1234")
        sha = self.push_pr_branch(8, branch, pr_ledger, extra_file="src/c.py")
        self.git("merge", "-q", "--ff-only", branch)
        self.set_gh(prs=[{"number": 8, "state": "CLOSED", "headRefName": branch, "headRefOid": sha,
                          "isCrossRepository": False}])

        result = self.preflight()

        self.assertEqual(result["reconcile"]["done"], ["D-0001"])
        self.assertEqual(result["reconcile"]["declined"], [])
        self.assertEqual(self.items()["D-0001"]["status"], "done")
        self.assertEqual(self.read_ledger()["declinedStreak"], 0)

    def test_open_pr_blocks(self):
        self.set_gh(prs=[
            {"number": 9, "state": "OPEN", "headRefName": PREFIX + "20261204", "headRefOid": "x",
             "isCrossRepository": False},
            {"number": 3, "state": "OPEN", "headRefName": "feature/other", "headRefOid": "y",
             "isCrossRepository": False},
        ])

        result = self.preflight()

        self.assertEqual(result["mode"], "blocked")
        self.assertEqual(result["reconcile"]["pendingPrs"], [9])
        self.assertTrue(result["reconcile"]["ghAvailable"])

    def test_declined_streak_suspends_and_resume_clears(self):
        self.update_ledger(declinedStreak=2)
        self.commit_all("two declined PRs")
        self.assertEqual(self.preflight()["mode"], "suspended")

        self.git("checkout", "-qb", "resume")
        self.assertEqual(self.cli_json("resume")["declinedStreak"], 0)
        self.assertEqual(self.read_ledger()["declinedStreak"], 0)
        self.commit_all("resume")
        self.git("checkout", "-q", "main")
        self.git("merge", "-q", "resume")
        self.assertNotEqual(self.preflight()["mode"], "suspended")

    def test_issue_not_planned_declines(self):
        self.update_ledger(nextId=2, nextFindingId=2, items=[
            make_item("D-0001", status="needs-decision", issue=12, reason="touches the public API")],
            findings=[make_finding("F-0001", status="issue", issue=13)])
        self.commit_all("handed to people")
        self.set_gh(issues={
            "12": {"state": "CLOSED", "stateReason": "NOT_PLANNED", "labels": []},
            "13": {"state": "CLOSED", "stateReason": "COMPLETED", "labels": []},
        })

        result = self.preflight()

        self.assertEqual(result["reconcile"]["declined"], ["D-0001"])
        self.assertEqual(self.items()["D-0001"]["status"], "declined")
        self.assertEqual(self.read_ledger()["findings"][0]["status"], "closed")
        # turning down an issue is not turning down a nightly PR, so the streak does not grow
        self.assertEqual(self.read_ledger()["declinedStreak"], 0)

    def test_issue_approve_label_reopens(self):
        self.update_ledger(nextId=3, items=[
            make_item("D-0001", status="needs-decision", issue=12, attempts=2, reason="failed twice"),
            make_item("D-0002", status="needs-decision", issue=14, reason="awaiting a decision")])
        self.commit_all("handed to people")
        self.set_gh(issues={
            "12": {"state": "OPEN", "stateReason": None, "labels": [{"name": "maintenance:approved"}]},
            "14": {"state": "OPEN", "stateReason": None, "labels": [{"name": "maintenance:dedupe"}]},
        })

        result = self.preflight()

        items = self.items()
        self.assertEqual(result["reconcile"]["reopened"], ["D-0001"])
        self.assertEqual((items["D-0001"]["status"], items["D-0001"]["attempts"]), ("open", 0))
        self.assertEqual(items["D-0002"]["status"], "needs-decision")

    def test_missing_locations_become_stale(self):
        self.update_ledger(nextId=3, items=[
            make_item("D-0001", locations=["src/gone.py:3"]),
            make_item("D-0002", locations=["src/gone.py:1", "src/a.py:2"])])
        self.commit_all("items")

        result = self.preflight()

        self.assertEqual(result["reconcile"]["stale"], ["D-0001"])
        self.assertEqual(self.items()["D-0001"]["status"], "stale")
        self.assertEqual(self.items()["D-0002"]["status"], "open")

    def test_reconcile_is_idempotent(self):
        self.closed_pr_scenario()
        ctx = dedupe_ledger.Context(str(self.dir), NOW)
        first = ctx.load_ledger()
        second = copy.deepcopy(first)
        dedupe_ledger.reconcile(ctx, first)
        dedupe_ledger.reconcile(ctx, second)
        self.assertEqual(first, second)
        again = copy.deepcopy(first)
        rerun = dedupe_ledger.reconcile(ctx, again)
        self.assertEqual(again, first)
        self.assertEqual((rerun["declined"], rerun["imported"]), ([], []))

        self.preflight()
        self.commit_all("record the reconcile")
        before = (self.dir / "ledger.json").read_text()
        result = self.preflight()
        self.assertFalse(result["ledgerChanged"])
        self.assertEqual(result["reconcile"]["declined"], [])
        self.assertEqual((self.dir / "ledger.json").read_text(), before)
        self.assertEqual(self.read_ledger()["declinedStreak"], 1)

    def test_no_gh_treats_unmerged_remote_branch_as_pending(self):
        self.update_ledger(nextId=2, items=[
            make_item("D-0001", status="done", branch=PREFIX + "20261203", commit="abc1234")])
        self.commit_all("an adopted item")
        self.git("push", "-q", "origin", "main")
        for day in ("20261201", "20261203"):
            self.git("checkout", "-q", "-b", PREFIX + day)
            (self.work / f"src/{day}.py").write_text("x = 1\n")
            self.commit_all(day)
            self.git("push", "-q", "origin", PREFIX + day)
            self.git("checkout", "-q", "main")
        self.git("push", "-q", "origin", f"main:{PREFIX}20261202")  # an ancestor of the base

        result = self.preflight("--no-gh")

        self.assertFalse(result["reconcile"]["ghAvailable"])
        self.assertEqual(result["reconcile"]["pendingPrs"], [f"branch:{PREFIX}20261201"])
        self.assertEqual(result["mode"], "blocked")

    def test_preflight_refuses_other_branch_and_dirty_tree(self):
        (self.work / "src/a.py").write_text("a = 2\n")
        code, _ = self.cli("preflight")
        self.assertEqual(code, 1)
        self.assertIn("uncommitted changes", self.last_stderr)
        self.git("checkout", "-q", "--", "src/a.py")
        self.git("checkout", "-q", "-b", "feature")
        code, _ = self.cli("preflight")
        self.assertEqual(code, 1)
        self.assertIn("not on the base branch", self.last_stderr)


class ForkPrTest(LedgerTestCase):
    """A PR from a fork is not a nightly PR, even when its branch name has the nightly prefix.

    Anyone can pick any branch name, so identifying by name alone would let an outsider stop
    unattended runs and put items and decisions they wrote into the ledger.
    """

    BRANCH = PREFIX + "20261204"
    # treating a PR with a missing or non-boolean field as before would leave the hole, so treat it like a fork
    NOT_SAME_REPO = {"fork": {"isCrossRepository": True}, "missing": {},
                     "null": {"isCrossRepository": None}, "not a boolean": {"isCrossRepository": 0}}

    def set_pr(self, state, sha, extra):
        self.set_gh(prs=[{"number": 7, "state": state, "headRefName": self.BRANCH, "headRefOid": sha, **extra}])

    def push_outside_ledger(self):
        """Put on refs/pull/7/head every kind of record that would change the ledger if it were taken."""
        self.update_ledger(nextId=2, items=[make_item("D-0001", title="A")])
        self.commit_all("base items")
        pr_ledger = self.read_ledger()
        pr_ledger["items"][0].update(status="pr-open", branch=self.BRANCH, commit="abc1234")
        pr_ledger["items"].append(make_item("D-0002", title="an outside item", priority="high"))
        pr_ledger["findings"].append(make_finding("F-0001"))
        pr_ledger["kept"].append(make_kept("K-0001", decidedCommit=self.head()))
        pr_ledger.update(nextId=3, nextFindingId=2, nextKeptId=2)
        return self.push_pr_branch(7, self.BRANCH, pr_ledger, extra_file="src/c.py")

    def assert_nothing_taken(self, result, before):
        self.assertEqual(self.read_ledger(), before)
        self.assertFalse(result["ledgerChanged"])
        self.assertEqual((result["reconcile"]["declined"], result["reconcile"]["imported"]), ([], []))
        self.assertEqual((before["declinedStreak"], before["reconciledPrs"]), (0, []))

    def test_open_fork_pr_is_reported_but_does_not_block(self):
        for name, extra in self.NOT_SAME_REPO.items():
            with self.subTest(name):
                self.set_pr("OPEN", "x", extra)

                result = self.preflight()

                self.assertNotEqual(result["mode"], "blocked")
                self.assertTrue(result["reconcile"]["ghAvailable"])
                self.assertEqual(result["reconcile"]["pendingPrs"], [])
                self.assertEqual(result["reconcile"]["ignoredPrs"], [7])

    def test_open_fork_pr_does_not_hide_the_nightly_pr(self):
        self.set_gh(prs=[
            {"number": number, "state": "OPEN", "headRefName": branch, "headRefOid": "x",
             "isCrossRepository": cross}
            for number, branch, cross in ((12, self.BRANCH, True), (11, self.BRANCH, False),
                                          (10, self.BRANCH, True), (9, "feature/other", True))])

        result = self.preflight()

        self.assertEqual(result["mode"], "blocked")
        self.assertEqual(result["reconcile"]["pendingPrs"], [11])
        self.assertEqual(result["reconcile"]["ignoredPrs"], [10, 12])

    def test_closed_fork_pr_brings_nothing_into_the_ledger(self):
        sha = self.push_outside_ledger()
        before = self.read_ledger()
        for name, extra in self.NOT_SAME_REPO.items():
            for state in ("CLOSED", "MERGED"):
                with self.subTest(name, state=state):
                    self.set_pr(state, sha, extra)

                    result = self.preflight()

                    self.assert_nothing_taken(result, before)
                    self.assertEqual(result["reconcile"]["ignoredPrs"], [])

    def test_same_closed_pr_from_the_repository_itself_is_taken(self):
        # control for the test above: the same content is taken from a branch of someone with write access
        sha = self.push_outside_ledger()
        self.set_pr("CLOSED", sha, {"isCrossRepository": False})

        result = self.preflight()

        self.assertEqual(result["reconcile"]["declined"], ["D-0001"])
        self.assertEqual(sorted(result["reconcile"]["imported"]), ["D-0002", "F-0001", "K-0001"])
        ledger = self.read_ledger()
        self.assertEqual((ledger["declinedStreak"], ledger["reconciledPrs"]), (1, [7]))

    def newer_fork_prs(self):
        """60 fork PRs newer than the nightly PR, newest first like the real gh."""
        return [{"number": number, "state": "OPEN", "headRefName": self.BRANCH, "headRefOid": "x",
                 "isCrossRepository": True} for number in range(159, 99, -1)]

    def test_many_newer_fork_prs_do_not_push_out_the_open_nightly_pr(self):
        # --limit also counts fork PRs, so a small limit would miss the pending nightly PR
        self.set_gh(prs=self.newer_fork_prs() + [
            {"number": 7, "state": "OPEN", "headRefName": self.BRANCH, "headRefOid": "x",
             "isCrossRepository": False}])

        result = self.preflight()

        self.assertEqual(result["mode"], "blocked")
        self.assertEqual(result["reconcile"]["pendingPrs"], [7])
        self.assertEqual(result["reconcile"]["ignoredPrs"], list(range(100, 160)))

    def test_many_newer_fork_prs_do_not_push_out_the_closed_nightly_pr(self):
        # with a small limit, the human rejection would not reach the next run
        sha = self.push_outside_ledger()
        self.set_gh(prs=self.newer_fork_prs() + [
            {"number": 7, "state": "CLOSED", "headRefName": self.BRANCH, "headRefOid": sha,
             "isCrossRepository": False}])

        result = self.preflight()

        self.assertEqual(result["reconcile"]["declined"], ["D-0001"])
        self.assertEqual(sorted(result["reconcile"]["imported"]), ["D-0002", "F-0001", "K-0001"])
        ledger = self.read_ledger()
        self.assertEqual((ledger["declinedStreak"], ledger["reconciledPrs"]), (1, [7]))

    def test_manual_preflight_ignores_closed_fork_pr(self):
        sha = self.push_outside_ledger()
        before = self.read_ledger()
        self.git("checkout", "-q", "-b", "refactor/dedupe-b")
        for name, extra in self.NOT_SAME_REPO.items():
            with self.subTest(name):
                self.set_pr("CLOSED", sha, extra)

                self.assert_nothing_taken(self.preflight("--manual"), before)


class NightlyCycleTest(LedgerTestCase):
    def start(self):
        run = self.preflight()
        self.git("checkout", "-qb", run["branch"])
        return run

    def land(self, run):
        self.cli_json("record-run", "--mode", run["mode"], "--gates", "pass")
        self.commit_all("save run")
        self.assertTrue(self.cli_json("delivery")["publish"])
        self.git("checkout", "-q", "main")
        self.git("merge", "-q", run["branch"])

    def test_empty_scans_advance_once_even_with_merged_checkpoint_pr(self):
        self.write_ledger(dedupe_ledger.empty_ledger())
        self.commit_all("new ledger")
        for mode in ("full", "incremental"):
            run = self.start()
            self.assertEqual(run["mode"], mode)
            self.cli_json("set-scan", "--mode", mode, "--commit", run["base"]["sha"])
            self.land(run)
            self.set_gh(prs=[dict(number=9, state="MERGED", headRefName=run["branch"], isCrossRepository=False)])
            self.assertEqual(self.preflight()["mode"], "noop")
            (self.work / "src/a.py").write_text("a = 2\n")
            if mode == "full":
                self.commit_all("a change")

    def test_adoption_gets_one_checkpoint(self):
        self.update_ledger(nextId=2, items=[make_item("D-0001", status="pr-open")])
        self.commit_all("outside adoption")
        run = self.start()
        self.assertEqual(run["mode"], "checkpoint")
        self.land(run)
        self.assertEqual(self.preflight()["mode"], "noop")
        self.assertEqual(self.items()["D-0001"]["status"], "done")

    def test_failure_count_survives_between_runs(self):
        self.update_ledger(nextId=2, items=[make_item("D-0001")])
        self.commit_all("remaining work")
        for count in (1, 2):
            run = self.start()
            self.assertEqual(run["mode"], "drain")
            self.assertEqual(self.cli_json("set", "D-0001", "--attempt")["attempts"], count)
            self.land(run)
        self.assertEqual(self.preflight()["mode"], "noop")
        self.assertEqual(self.cli_json("pick"), [])
        self.assertEqual(self.items()["D-0001"]["status"], "needs-decision")

    def test_resume_replays_discarded_declines(self):
        prs = []
        for n in (1, 2):
            branch = PREFIX + str(n)
            item = make_item(f"D-{n:04}", status="pr-open", branch=branch)
            self.push_pr_branch(n, branch, self.base_ledger(nextId=n+1, items=[item]))
            prs.append(dict(number=n, state="CLOSED", headRefName=branch, isCrossRepository=False))
        self.set_gh(prs=prs)
        self.assertEqual(self.preflight()["mode"], "suspended")
        self.git("restore", "--", LEDGER_DIR + "/ledger.json")
        self.git("checkout", "-qb", "resume")
        self.cli_json("resume")
        self.assertEqual(self.read_ledger()["reconciledPrs"], [1, 2])
        self.commit_all("acknowledge declines")
        self.git("checkout", "-q", "main")
        self.git("merge", "-q", "resume")
        self.assertEqual(self.preflight()["mode"], "noop")

    def test_failed_read_does_not_consume_a_decline(self):
        self.set_gh(prs=[dict(number=8, state="CLOSED", headRefName=PREFIX+"8", isCrossRepository=False)])
        self.assertEqual(self.cli("preflight")[0], 1)
        self.assertEqual(self.read_ledger()["reconciledPrs"], [])
        self.assertEqual(self.git("status", "--porcelain"), "")

    def test_same_day_new_count_and_pr_are_per_run(self):
        self.write_ledger(dedupe_ledger.empty_ledger())
        self.commit_all("first inventory")
        run = self.start()
        self.cli_json("set-scan", "--mode", "full", "--commit", run["base"]["sha"])
        self.cli_json("add", "--title", "first only", "--lens", "1", "--locations", "src/a.py:1",
                      "--plan", "extract", "--impact", "two", "--priority", "high")
        self.land(run)
        second = self.start()
        self.assertNotEqual(second["runId"], run["runId"])
        row = self.cli_json("record-run", "--mode", "drain", "--gates", "pass")
        self.assertEqual(row["items"]["new"], 0)
        self.assertNotIn("first only", self.cli("render", "pr")[1])
        self.commit_all("log only")
        self.assertFalse(self.cli_json("delivery")["publish"])

    def test_no_gates_allows_inventory_only(self):
        self.write_config(gates=[])
        self.update_ledger(nextId=2, items=[make_item("D-0001")])
        self.commit_all("no verification")
        self.assertTrue(self.preflight()["auditOnly"])
        self.assertEqual(self.cli_json("pick"), [])
        self.assertEqual(self.cli("set", "D-0001", "--status", "pr-open", "--branch", "topic",
                                  "--commit", self.head(), "--sites-before", "2", "--sites-after", "1")[0], 2)

    def test_policy_change_holds_old_backlog(self):
        self.write_config(restricted=["src/*.py"])
        self.update_ledger(nextId=2, items=[make_item("D-0001")])
        self.commit_all("new policy")
        self.assertEqual(self.preflight()["mode"], "checkpoint")
        self.assertEqual(self.items()["D-0001"]["status"], "needs-decision")
        self.assertEqual(self.cli_json("pick"), [])

    def test_delivery_checks_the_implementation_branch_and_protected_paths(self):
        self.write_config(restricted=["src/b.py"])
        self.update_ledger(nextId=2, items=[make_item("D-0001")])
        self.commit_all("backlog")
        run = self.start()
        (self.work / "src/a.py").write_text("a = 3\n")
        self.commit_all("share implementation")
        self.cli_json("set", "D-0001", "--status", "pr-open", "--target", "src/a.py#a",
                      "--commit", self.head(), "--branch", run["branch"], "--sites-before", "2", "--sites-after", "1")
        self.cli_json("record-run", "--mode", run["mode"], "--gates", "pass")
        self.assertEqual(self.cli("record-run", "--mode", run["mode"], "--gates", "pass")[0], 2)
        self.commit_all("record")
        self.assertEqual(self.cli_json("delivery"), {"publish": True, "ledgerOnly": False})
        (self.work / "src/b.py").write_text("b = 3\n")
        self.commit_all("changed restricted destination")
        self.assertEqual(self.cli("delivery")[0], 1)

    def test_approval_label_cannot_reset_attempts_forever(self):
        self.update_ledger(nextId=2, items=[make_item("D-0001", status="needs-decision", issue=12)])
        self.commit_all("waiting")
        self.set_gh(issues={"12": {"state": "OPEN", "labels": [{"name": "maintenance:approved"}]}})
        self.assertEqual(self.preflight()["reconcile"]["reopened"], ["D-0001"])
        for _ in range(2):
            self.cli_json("set", "D-0001", "--attempt")
        self.commit_all("approval used up")
        self.assertEqual(self.preflight()["reconcile"]["reopened"], [])
        self.assertEqual(self.cli_json("pick"), [])

    def test_delivery_refuses_failed_final_gate(self):
        self.write_ledger(dedupe_ledger.empty_ledger())
        self.commit_all("new ledger")
        run = self.start()
        self.cli_json("set-scan", "--mode", "full", "--commit", run["base"]["sha"])
        self.cli_json("record-run", "--mode", "full", "--gates", "fail")
        self.commit_all("failed")
        self.assertEqual(self.cli("delivery")[0], 1)


class ModeTest(LedgerTestCase):
    def test_mode_full_when_never_scanned(self):
        self.write_ledger(dedupe_ledger.empty_ledger())
        self.commit_all("fresh ledger")

        result = self.preflight()

        self.assertEqual(result["mode"], "full")
        self.assertTrue(result["scan"]["fullDue"])

    def test_mode_full_when_interval_elapsed(self):
        ledger = self.read_ledger()
        ledger["scan"]["lastFullScanAt"] = "2026-11-04T03:00:00+09:00"
        self.write_ledger(ledger)
        self.commit_all("old scan")

        self.assertEqual(self.preflight()["mode"], "full")

    def test_mode_drain_when_backlog_reaches_cap(self):
        self.update_ledger(nextId=4, items=[make_item("D-0001"), make_item("D-0002", priority="medium"),
                                            make_item("D-0003")])
        (self.work / "src/b.py").write_text("b = 2\n")
        self.commit_all("backlog and a change")

        result = self.preflight()

        self.assertEqual(result["mode"], "drain")
        self.assertEqual(result["scan"]["changedFiles"], 1)
        self.assertEqual(result["backlog"]["high"], 2)

    def test_mode_incremental_on_changed_files(self):
        (self.work / "src/b.py").write_text("b = 2\n")
        self.commit_all("a change")

        result = self.preflight()

        self.assertEqual(result["mode"], "incremental")
        self.assertEqual(result["scan"]["changedFiles"], 1)
        self.assertEqual(Path(result["scan"]["changedFilesPath"]).read_text(), "src/b.py\n")

    def test_mode_noop_when_nothing_to_do(self):
        self.update_ledger(nextId=2, items=[make_item("D-0001", priority="low")])
        self.commit_all("a low item only")

        result = self.preflight()

        self.assertEqual(result["mode"], "noop")
        self.assertEqual(result["backlog"]["low"], 1)

    def test_excluded_paths_do_not_count_as_changed(self):
        for path in ("node_modules/x/index.js", "web/node_modules/y/index.js"):
            (self.work / path).parent.mkdir(parents=True)
            (self.work / path).write_text("module.exports = 1\n")
        self.update_ledger(declinedStreak=0, reconciledPrs=[1])
        self.commit_all("vendored and ledger changes")

        result = self.preflight()

        self.assertEqual(result["scan"]["changedFiles"], 0)
        self.assertEqual(result["mode"], "noop")

    def test_globstar_matches_any_depth(self):
        patterns = ["**/node_modules/**", "dist/**"]
        self.assertTrue(dedupe_ledger.is_excluded("node_modules/a.js", patterns))
        self.assertTrue(dedupe_ledger.is_excluded("a/b/node_modules/c/d.js", patterns))
        self.assertTrue(dedupe_ledger.is_excluded("dist/x/y.js", patterns))
        self.assertFalse(dedupe_ledger.is_excluded("src/node_modules_like.js", patterns))


class ItemCommandTest(LedgerTestCase):
    def test_add_and_list(self):
        # the title is non-ASCII on purpose: it must survive the ledger and the list output as is
        self.assertEqual(self.cli_json("add", "--title", "日付整形の重複", "--lens", "2", "--priority",
                                       "medium", "--locations", "src/a.py:1, src/b.py:3",
                                       "--plan", "move it into util", "--impact", "2 sites"), {"id": "D-0001"})
        self.assertEqual(self.cli_json("add-finding", "--title", "boundary", "--location", "src/a.py:9",
                                       "--note", "suspected off-by-one"), {"id": "F-0001"})
        item = self.items()["D-0001"]
        self.assertEqual(item["locations"], ["src/a.py:1", "src/b.py:3"])
        self.assertEqual(item["createdRun"], "2026-12-05")
        code, out = self.cli("list", "--status", "open", "--format", "compact")
        self.assertEqual(code, 0)
        self.assertEqual(out, "D-0001\topen\tmedium\t日付整形の重複\tsrc/a.py:1, src/b.py:3\t\n")
        code, _ = self.cli("add", "--title", "t", "--lens", "1", "--priority", "high", "--locations",
                           "src/a.py:1", "--plan", "p", "--impact", "i", "--status", "needs-decision")
        self.assertEqual(code, 2)

    def test_pick_orders_high_before_medium_and_respects_cap(self):
        self.update_ledger(nextId=7, items=[
            make_item("D-0001", priority="medium"),
            make_item("D-0002"),
            make_item("D-0003", priority="low"),
            make_item("D-0004", attempts=2),
            make_item("D-0005"),
            make_item("D-0006", status="pr-open", branch=PREFIX + "20261205", commit="abc1234"),
        ])

        self.assertEqual([i["id"] for i in self.cli_json("pick")], ["D-0002", "D-0005"])
        self.assertEqual([i["id"] for i in self.cli_json("pick", "--limit", "1")], ["D-0002"])
        self.write_config(caps={"itemsPerRun": 8})
        self.assertEqual([i["id"] for i in self.cli_json("pick")], ["D-0002", "D-0005", "D-0001"])

    def test_attempt_limit_moves_item_to_needs_decision(self):
        self.update_ledger(nextId=2, items=[make_item("D-0001")])

        self.assertEqual(self.cli_json("set", "D-0001", "--attempt")["status"], "open")
        item = self.cli_json("set", "D-0001", "--attempt")

        self.assertEqual((item["status"], item["attempts"]), ("needs-decision", 2))
        self.assertEqual(item["reason"], "automatic implementation failed after 2 attempts")
        self.assertEqual(self.cli_json("pick"), [])

    def test_invalid_transition_exits_2(self):
        self.update_ledger(nextId=3, items=[make_item("D-0001", status="done"), make_item("D-0002")])
        before = (self.dir / "ledger.json").read_text()

        for args in (["D-0001", "--status", "open"],
                     ["D-0002", "--status", "pr-open", "--commit", "abc1234"],
                     ["D-0002", "--status", "needs-decision"],
                     ["D-0002", "--status", "done"],
                     ["D-0009", "--status", "open"]):
            with self.subTest(args=args):
                code, _ = self.cli("set", *args)
                self.assertEqual(code, 2)
        self.assertEqual((self.dir / "ledger.json").read_text(), before)

        item = self.cli_json("set", "D-0002", "--status", "pr-open", "--target", "src/a.py#rule", "--commit", "abc1234",
                             "--branch", PREFIX + "20261205", "--sites-before", "3", "--sites-after", "1")
        self.assertEqual(item["status"], "pr-open")
        item = self.cli_json("set", "D-0002", "--status", "open")
        self.assertEqual((item["branch"], item["commit"]), (None, None))
        self.assertEqual((item["sitesBefore"], item["sitesAfter"]), (None, None))

    def test_set_scan_records_full_scan_time(self):
        scan = self.cli_json("set-scan", "--mode", "full", "--commit", "abc1234")
        self.assertEqual(scan["lastFullScanAt"], "2026-12-05T03:00:00+09:00")
        self.assertEqual(scan["lastScanCommit"], "abc1234")
        scan = self.cli_json("set-scan", "--mode", "incremental", "--commit", "def5678")
        self.assertEqual((scan["lastScanCommit"], scan["lastFullScanCommit"]), ("def5678", "abc1234"))

    def test_validate_reports_bad_shapes(self):
        self.assertEqual(self.cli_json("validate"), {"ok": True, "errors": []})
        self.write_config(issues={"mode": "sometimes"})
        self.update_ledger(items=[make_item("D-0001", status="maybe")])
        code, out = self.cli("validate")
        self.assertEqual(code, 1)
        errors = json.loads(out)["errors"]
        self.assertTrue(any("issues.mode" in e for e in errors))
        self.assertTrue(any("status" in e for e in errors))
        self.assertTrue(any("nextId" in e for e in errors))


class RunCommandTest(LedgerTestCase):
    def test_budget_stops_on_minutes_and_items(self):
        code, _ = self.cli("budget")
        self.assertEqual(code, 1)  # there is no run state before preflight
        self.preflight()

        self.assertFalse(self.cli_json("budget", now=at(30))["stop"])
        late = self.cli_json("budget", now=at(90))
        self.assertTrue(late["stop"])
        self.assertEqual(late["elapsedMin"], 90.0)

        self.update_ledger(nextId=4, items=[
            make_item(f"D-000{n}", status="pr-open", branch=PREFIX + "20261205", commit="abc1234")
            for n in (1, 2, 3)])
        full = self.cli_json("budget", now=at(10))
        self.assertTrue(full["stop"])
        self.assertEqual(full["implemented"], 3)

    def test_measure_failure_returns_nulls(self):
        result = self.cli_json("measure", "--label", "before")
        self.assertEqual((result["clones"], result["duplicatedLines"]), (None, None))
        self.assertIn("error", result)

        failing = self.tmp / "bin/failing-npx"
        failing.write_text("#!/bin/sh\necho boom >&2\nexit 1\n")
        failing.chmod(0o755)
        with mock.patch.dict(os.environ, {"DEDUPE_NPX": str(failing)}):
            result = self.cli_json("measure", "--label", "after")
        self.assertEqual((result["clones"], result["duplicatedLines"]), (None, None))
        self.assertIn("boom", result["error"])

    def test_measure_reads_report_and_seeds(self):
        base = self.head()
        (self.work / "src/a.py").write_text("a = 3\n")
        self.commit_all("touch a")
        self.preflight()

        with mock.patch.dict(os.environ, {"DEDUPE_NPX": str(self.npx)}):
            result = self.cli_json("measure", "--label", "before", "--changed-since", base)

        self.assertEqual((result["clones"], result["undecided"], result["duplicatedLines"]), (3, 3, 51))
        self.assertNotIn("percentage", json.dumps(result))
        self.assertEqual(result["seeds"], ["lib/x.py:10 <=> src/a.py:20 (12L/100tok)",
                                           "src/a.py:1 <=> src/b.py:3 (9L/48tok)"])
        self.assertTrue(result["recorded"])
        args = json.loads((self.tmp / "npx-args.json").read_text())
        self.assertEqual(args[:3], ["--yes", "jscpd@5.4.3", "--silent"])
        self.assertIn(str(self.dir / "jscpd.json"), args)

    def test_issue_candidates_respect_mode_and_cap(self):
        self.update_ledger(nextId=5, nextFindingId=3, items=[
            make_item(f"D-000{n}", status="needs-decision", reason="awaiting a decision") for n in (1, 2, 3)
        ] + [make_item("D-0004", status="needs-decision", reason="awaiting a decision", issue=5)],
            findings=[make_finding("F-0001"), make_finding("F-0002", status="issue", issue=6)])

        self.assertEqual([c["id"] for c in self.cli_json("issue-candidates")], ["D-0001", "D-0002", "D-0003"])
        self.write_config(caps={"issuesPerRun": 5})
        self.assertEqual([c["id"] for c in self.cli_json("issue-candidates")],
                         ["D-0001", "D-0002", "D-0003", "F-0001"])
        self.write_config(issues={"mode": "off"})
        self.assertEqual(self.cli_json("issue-candidates"), [])

    def test_record_run_and_render(self):
        self.update_ledger(nextId=3, items=[make_item("D-0001", reason="touches the public API",
                                                      status="needs-decision"),
                                            make_item("D-0002", status="declined", reason="rejected")])
        self.commit_all("items")
        self.preflight()
        self.cli_json("add", "--title", "new duplication", "--lens", "1", "--priority", "high",
                      "--locations", "src/b.py:1", "--plan", "p", "--impact", "i")
        self.cli_json("set", "D-0003", "--status", "pr-open", "--target", "src/a.py#rule", "--commit", "abc1234",
                      "--branch", PREFIX + "20261205", "--sites-before", "3", "--sites-after", "1")

        row = self.cli_json("record-run", "--mode", "drain", "--gates", "pass", "--notes", "ok",
                            now=at(42))

        self.assertEqual(row["durationMin"], 42.0)
        self.assertEqual(row["items"], {"new": 1, "implemented": 1, "reverted": 0, "needsDecisionNew": 0,
                                        "withdrawn": 0, "kept": 0, "sitesReduced": 2})
        self.assertEqual(row["totals"], {"done": 0, "declined": 1, "withdrawn": 0, "kept": 0,
                                         "sitesReduced": 0})
        self.assertTrue(row["branch"].startswith(PREFIX + "20261205"))
        lines = (self.dir / "runs.jsonl").read_text().splitlines()
        self.assertEqual(json.loads(lines[-1])["runId"], self.items()["D-0003"]["createdRun"])

        code, trend = self.cli("render", "trend")
        self.assertEqual(code, 0)
        self.assertEqual(row["scan"]["mode"], "none")  # drain does not scan
        self.assertIn("| 2026-12-05 | drain | none | 0 | 0 | 0 | 0 | 1 | 0 | - | - | - |", trend)
        self.assertIn("| Sites reduced by consolidation (adopted) |", trend)  # a 0 on the pr-open run must not read as no effect
        code, body = self.cli("render", "pr")
        self.assertIn("| D-0003 | high | new duplication | `src/b.py:1` | 3 → 1 | abc1234 |", body)
        code, issue = self.cli("render", "issue", "D-0001")
        self.assertIn("touches the public API", issue)
        self.assertIn("not planned", issue)
        self.assertIn("maintenance:approved", issue)


def make_kept(kept_id, **fields):
    record = {"id": kept_id, "title": f"decision {kept_id}", "lens": None,
              "locations": ["src/a.py:1", "src/b.py:1"], "reason": "only one side has a branch",
              "status": "active", "decidedRun": "2026-12-04", "decidedCommit": None,
              "expiredRun": None, "expiredReason": None}
    record.update(fields)
    return record


class KeptJudgmentTest(LedgerTestCase):
    """Decisions not to consolidate (K-) stay in the ledger for matching new proposals and for expiry."""

    def keep(self, *extra, title="page skeleton", locations="src/a.py:1,src/b.py:1",
             reason="only one side has a branch"):
        return self.cli_json("keep", "--title", title, "--locations", locations, "--reason", reason, *extra)

    def write_lines(self, path, count, prefix="x"):
        (self.work / path).write_text("".join(f"{prefix}{n} = {n}\n" for n in range(count)))

    def test_keep_records_the_judgment_at_the_base_commit(self):
        base = self.head()
        self.preflight()

        self.assertEqual(self.keep("--lens", "2"), {"id": "K-0001"})

        record = self.read_ledger()["kept"][0]
        self.assertEqual((record["status"], record["lens"]), ("active", 2))
        self.assertEqual(record["decidedCommit"], base)
        self.assertTrue(record["decidedRun"].startswith("2026-12-05-"))
        self.assertEqual(record["locations"], ["src/a.py:1", "src/b.py:1"])
        self.assertEqual(self.read_ledger()["nextKeptId"], 2)
        # the same decision is not added twice
        self.assertEqual(self.keep(), {"id": "K-0001", "existing": True})
        self.assertEqual(len(self.read_ledger()["kept"]), 1)

    def test_keep_on_a_work_branch_uses_the_base_commit(self):
        # deciding on a work branch without preflight must not anchor to a branch commit that a squash drops
        base = self.head()
        self.git("checkout", "-q", "-b", "chore/judgments")
        (self.work / "src/c.py").write_text("c = 1\n")
        self.commit_all("work on the branch")

        self.keep()

        self.assertEqual(self.read_ledger()["kept"][0]["decidedCommit"], base)

    def test_keep_rejects_missing_files_and_empty_reasons(self):
        before = (self.dir / "ledger.json").read_text()
        for args in (["--title", "t", "--locations", "src/gone.py:1,src/a.py:1", "--reason", "r"],
                     ["--title", "t", "--locations", "src/a.py:1", "--reason", " "],
                     ["--title", " ", "--locations", "src/a.py:1", "--reason", "r"],
                     ["--title", "t", "--locations", " , ", "--reason", "r"]):
            with self.subTest(args=args):
                code, _ = self.cli("keep", *args)
                self.assertEqual(code, 2)
        self.assertEqual((self.dir / "ledger.json").read_text(), before)

    def test_list_shows_items_and_judgments_with_reasons(self):
        self.update_ledger(nextId=3, items=[
            make_item("D-0001", locations=["src/a.py:1", "src/b.py:3"]),
            make_item("D-0002", status="declined", reason="a human turned it down")])
        self.keep()

        code, out = self.cli("list", "--format", "compact")

        self.assertEqual(code, 0)
        self.assertEqual(out.splitlines(), [
            "D-0001\topen\thigh\tduplication D-0001\tsrc/a.py:1, src/b.py:3\t",
            "D-0002\tdeclined\thigh\tduplication D-0002\tsrc/a.py:1\ta human turned it down",
            "K-0001\tactive\t-\tpage skeleton\tsrc/a.py:1, src/b.py:1\tonly one side has a branch",
        ])
        _, out = self.cli("list", "--kind", "kept", "--status", "active", "--format", "compact")
        self.assertEqual([line.split("\t")[0] for line in out.splitlines()], ["K-0001"])
        _, out = self.cli("list", "--kind", "items", "--format", "compact")
        self.assertNotIn("K-0001", out)
        # decisions have no priority, so filtering by priority leaves them out
        self.assertEqual([r["id"] for r in self.cli_json("list", "--priority", "high")], ["D-0001", "D-0002"])

    def test_judgment_expires_when_its_file_is_rewritten(self):
        self.write_lines("src/a.py", 20)
        self.commit_all("a grows")
        self.keep()
        self.keep(title="duplication inside b", locations="src/b.py:1,src/b.py:9")
        self.commit_all("judgments")
        lines = (self.work / "src/a.py").read_text().splitlines()
        lines[3:5] = ["a3 = 33", "a4 = 44"]
        (self.work / "src/a.py").write_text("\n".join(lines) + "\n")
        self.commit_all("a small edit")

        self.assertEqual(self.preflight()["reconcile"]["expired"], [])

        self.write_lines("src/a.py", 20, prefix="y")
        self.commit_all("a rewritten")
        result = self.preflight()

        self.assertEqual(result["reconcile"]["expired"], ["K-0001"])
        kept = {k["id"]: k for k in self.read_ledger()["kept"]}
        self.assertEqual(kept["K-0001"]["status"], "expired")
        self.assertEqual(kept["K-0001"]["expiredRun"], result["runId"])
        self.assertIn("src/a.py", kept["K-0001"]["expiredReason"])
        self.assertEqual(kept["K-0002"]["status"], "active")
        self.commit_all("record the expiry")
        self.assertEqual(self.preflight()["reconcile"]["expired"], [])

    def test_missing_file_expires_and_unknown_commit_is_left_alone(self):
        self.update_ledger(nextKeptId=3, kept=[
            make_kept("K-0001", decidedCommit=self.head()),
            make_kept("K-0002", decidedCommit="0" * 40)])  # a shallow clone lacks the commit of the decision
        self.git("rm", "-q", "src/b.py")
        self.commit_all("b removed")

        result = self.preflight()

        self.assertEqual(result["reconcile"]["expired"], ["K-0001"])
        kept = {k["id"]: k for k in self.read_ledger()["kept"]}
        self.assertIn("src/b.py", kept["K-0001"]["expiredReason"])
        self.assertEqual(kept["K-0002"]["status"], "active")

    def test_set_expires_and_renews_a_judgment(self):
        self.keep()
        for args in (["--status", "expired"], ["--priority", "high"], ["--status", "open"]):
            with self.subTest(args=args):
                code, _ = self.cli("set", "K-0001", *args)
                self.assertEqual(code, 2)

        record = self.cli_json("set", "K-0001", "--status", "expired", "--reason", "a human asked to consolidate")
        self.assertEqual((record["status"], record["expiredReason"]), ("expired", "a human asked to consolidate"))
        self.commit_all("expired by hand")
        record = self.cli_json("set", "K-0001", "--status", "active", "--reason", "the branch remains after another look")

        self.assertEqual((record["status"], record["reason"]), ("active", "the branch remains after another look"))
        self.assertEqual(record["decidedCommit"], self.head())
        self.assertIsNone(record["expiredReason"])

    def test_closed_pr_judgments_are_imported(self):
        branch = PREFIX + "20261204"
        pr_ledger = self.read_ledger()
        pr_ledger["kept"].append(make_kept("K-0001", title="page skeleton", decidedCommit=self.head()))
        pr_ledger["nextKeptId"] = 2
        sha = self.push_pr_branch(7, branch, pr_ledger, extra_file="src/c.py")
        self.set_gh(prs=[{"number": 7, "state": "CLOSED", "headRefName": branch, "headRefOid": sha,
                          "isCrossRepository": False}])

        result = self.preflight()

        self.assertEqual(result["reconcile"]["imported"], ["K-0001"])
        ledger = self.read_ledger()
        self.assertEqual([k["title"] for k in ledger["kept"]], ["page skeleton"])
        self.assertEqual((ledger["nextKeptId"], ledger["declinedStreak"]), (2, 0))

    def test_schema_1_ledger_is_read_as_schema_2(self):
        ledger = self.read_ledger()
        ledger["schema"] = 1
        del ledger["kept"], ledger["nextKeptId"]
        self.write_ledger(ledger)
        self.commit_all("a schema 1 ledger")

        self.assertEqual(self.cli_json("validate"), {"ok": True, "errors": []})
        self.assertEqual(self.keep(), {"id": "K-0001"})
        saved = self.read_ledger()
        self.assertEqual(saved["schema"], 2)
        self.assertEqual(list(saved), list(dedupe_ledger.empty_ledger()))

    def test_deployed_template_config_still_validates(self):
        # a deployed config.json is never overwritten, so it must still pass after the ledger schema goes up
        template = Path(SCRIPT).parents[1] / "templates/config.json"
        config = json.loads(template.read_text())
        config["gates"] = [{"name": "test", "command": "true"}]
        (self.dir / "config.json").write_text(json.dumps(config, ensure_ascii=False, indent=2) + "\n")

        self.assertEqual(self.cli_json("validate"), {"ok": True, "errors": []})

    def test_newer_schema_is_refused(self):
        self.update_ledger(schema=3)
        code, out = self.cli("validate")
        self.assertEqual(code, 1)
        self.assertTrue(any("ledger.schema" in e for e in json.loads(out)["errors"]))


class UndecidedClonesTest(LedgerTestCase):
    """Count the jscpd pairs the ledger has not handled yet, and turn them into seeds."""

    def measure(self, *args):
        with mock.patch.dict(os.environ, {"DEDUPE_NPX": str(self.npx)}):
            return self.cli_json("measure", *args)

    def test_judged_pairs_are_left_out_of_undecided_and_seeds(self):
        # the fake jscpd returns 3 pairs: a<->b (48tok), x<->a (100tok), x<->y (300tok)
        self.update_ledger(nextId=3, nextKeptId=3, items=[
            make_item("D-0001", status="declined", reason="a human turned it down",
                      cloneKeys=[dedupe_ledger.clone_key(["src/a.py:1", "src/b.py:3"], "one")],
                      locations=["src/a.py:1", "./src/b.py:3"]),
            make_item("D-0002", status="stale", locations=["lib/x.py:10", "src/a.py:20"])],
            kept=[make_kept("K-0001", locations=["lib/x.py:1", "lib/y.py:1"],
                            cloneKeys=[dedupe_ledger.clone_key(["lib/x.py:1", "lib/y.py:1"], "three")]),
                  make_kept("K-0002", status="expired", locations=["lib/x.py:10", "src/a.py:20"])])
        self.commit_all("judgments")
        self.preflight()

        result = self.measure("--label", "before")

        # stale items and expired decisions count the same as not handled
        self.assertEqual((result["clones"], result["undecided"]), (3, 1))
        self.assertEqual(result["seeds"], ["lib/x.py:10 <=> src/a.py:20 (12L/100tok)"])
        row = self.cli_json("record-run", "--mode", "full", "--gates", "pass")
        self.assertEqual(row["scan"]["mode"], "full")  # an unattended full run is full even without set-scan
        self.assertEqual(row["jscpd"]["before"], {"clones": 3, "undecided": 1, "duplicatedLines": 51})
        _, trend = self.cli("render", "trend")
        self.assertIn("| 3 | 1 | 51 |", trend)
        _, body = self.cli("render", "pr")
        self.assertIn("| before | 3 | 1 | 51 |", body)

    def test_judging_a_pair_lowers_only_the_undecided_count(self):
        self.preflight()
        self.assertEqual(self.measure("--label", "before")["undecided"], 3)
        self.update_ledger(nextKeptId=2, kept=[make_kept("K-0001", locations=["lib/x.py:1", "lib/y.py:1"],
                            cloneKeys=[dedupe_ledger.clone_key(["lib/x.py:1", "lib/y.py:1"], "three")])])

        result = self.measure("--label", "after")

        self.assertEqual((result["clones"], result["undecided"]), (3, 2))
        self.assertNotIn("lib/x.py:1 <=> lib/y.py:1 (30L/300tok)", result["seeds"])

    def test_reintroduced_clone_is_visible_and_linked_without_rewriting_adoption(self):
        self.preflight()
        self.measure("--label", "before")
        args = ("add", "--title", "rule", "--lens", "2", "--priority", "high", "--locations",
                "src/a.py:1,src/b.py:3", "--plan", "share", "--impact", "two")
        self.cli_json(*args)
        self.assertEqual(self.measure("--label", "after")["undecided"], 2)
        self.cli_json("set", "D-0001", "--status", "pr-open", "--target", "src/a.py#rule",
                      "--commit", self.head(), "--branch", "topic", "--sites-before", "2", "--sites-after", "1")
        self.commit_all("adopted")
        self.preflight()
        self.assertEqual(self.measure("--label", "before")["undecided"], 3)
        self.cli_json(*args, "--recurrence-of", "D-0001")
        self.assertEqual(self.items()["D-0001"]["status"], "done")
        self.assertEqual(self.items()["D-0002"]["recurrenceOf"], "D-0001")
        row = self.cli_json("record-run", "--mode", "full", "--gates", "pass")
        self.assertEqual(row["outcomes"]["newRecurrences"], 1)
        self.assertEqual(row["outcomes"]["byLens"]["2"]["sitesReduced"], 1)

    def test_different_fragments_and_legacy_records_cannot_mask_a_new_clone(self):
        self.update_ledger(nextId=2, items=[make_item("D-0001", locations=["src/a.py:1", "src/b.py:3"])],
                           nextKeptId=2, kept=[make_kept("K-0001", cloneKeys=[
                               dedupe_ledger.clone_key(["src/a.py:1", "src/b.py:3"], "old")])])
        self.assertEqual(self.measure("--label", "before")["undecided"], 3)
        self.assertNotEqual(dedupe_ledger.clone_key(["a:1", "a:2"], "x"),
                            dedupe_ledger.clone_key(["a:1", "a:3"], "x"))


class SitesTest(LedgerTestCase):
    """Site counts before and after consolidation per implemented item, and the adopted total."""

    def test_pr_open_needs_valid_site_counts(self):
        self.update_ledger(nextId=2, items=[make_item("D-0001")])
        before = (self.dir / "ledger.json").read_text()
        base = ["set", "D-0001", "--status", "pr-open", "--target", "src/a.py#rule", "--commit", "abc1234", "--branch", "refactor/x"]
        for extra in ([], ["--sites-before", "3"], ["--sites-before", "2", "--sites-after", "2"],
                      ["--sites-before", "1", "--sites-after", "0"],
                      ["--sites-before", "3", "--sites-after", "-1"]):
            with self.subTest(extra=extra):
                code, _ = self.cli(*base, *extra)
                self.assertEqual(code, 2)
        self.assertEqual((self.dir / "ledger.json").read_text(), before)

        item = self.cli_json(*base, "--sites-before", "4", "--sites-after", "1")

        self.assertEqual((item["sitesBefore"], item["sitesAfter"]), (4, 1))
        self.assertEqual(self.cli_json("validate"), {"ok": True, "errors": []})

    def test_adopted_items_add_up_in_the_trend(self):
        self.update_ledger(nextId=4, items=[
            make_item("D-0001", status="pr-open", branch="refactor/a", commit="abc1234",
                      sitesBefore=3, sitesAfter=1),
            make_item("D-0002", status="done"),  # an item adopted before site counts were recorded
            make_item("D-0003", status="declined", reason="a human turned it down", sitesBefore=5, sitesAfter=1)])
        self.commit_all("merged")
        self.preflight()

        row = self.cli_json("record-run", "--mode", "drain", "--gates", "pass")

        self.assertEqual(row["totals"]["sitesReduced"], 2)
        # site counts can be added later to an item that had none
        self.commit_all("first run")
        self.preflight()
        self.cli_json("set", "D-0002", "--sites-before", "2", "--sites-after", "1")
        row = self.cli_json("record-run", "--mode", "drain", "--gates", "pass")
        self.assertEqual(row["totals"]["sitesReduced"], 3)
        _, trend = self.cli("render", "trend")
        self.assertIn("| 2026-12-05 | drain | none | 0 | 0 | 2 | 3 | 1 | 0 | - | - | - |", trend)


class WithdrawnTest(LedgerTestCase):
    """Items the agent withdrew on verification are counted apart from human rejections (declined)."""

    def test_withdrawn_is_counted_apart_from_declined(self):
        self.update_ledger(nextId=4, items=[
            make_item("D-0001", priority="low"),
            make_item("D-0002", status="declined", reason="a human turned it down in the table"),
            make_item("D-0003", status="needs-decision", reason="touches the public API")])
        self.commit_all("items")
        base = self.head()
        self.preflight()
        code, _ = self.cli("set", "D-0001", "--status", "withdrawn")
        self.assertEqual(code, 2)  # a reason is required
        code, _ = self.cli("set", "D-0003", "--status", "withdrawn", "--reason", "r")
        self.assertEqual(code, 2)  # the agent does not withdraw an item awaiting a human

        item = self.cli_json("set", "D-0001", "--status", "withdrawn",
                             "--reason", "consolidating needs a flag argument")

        self.assertEqual((item["status"], item["decidedCommit"]), ("withdrawn", base))
        self.assertEqual(self.cli_json("pick"), [])
        row = self.cli_json("record-run", "--mode", "manual", "--gates", "pass", "--scan-mode", "none")
        self.assertEqual(row["totals"]["declined"], 1)
        self.assertEqual(row["totals"]["withdrawn"], 1)
        self.assertEqual(row["items"]["withdrawn"], 1)
        _, trend = self.cli("render", "trend")
        self.assertIn("| 2026-12-05 | manual | none | 0 | 0 | 0 | 0 | 1 | 1 | - | - | - |", trend)
        _, body = self.cli("render", "pr")
        self.assertIn("| D-0001 | low | duplication D-0001 | consolidating needs a flag argument |", body)

        item = self.cli_json("set", "D-0001", "--status", "open")
        self.assertEqual((item["status"], item["decidedCommit"], item["reason"]), ("open", None, None))

    def test_withdrawn_item_goes_stale_when_its_file_is_rewritten(self):
        self.update_ledger(nextId=3, items=[
            make_item("D-0001", status="withdrawn", reason="no grounds", decidedCommit=self.head()),
            make_item("D-0002", status="declined", reason="a human turned it down", locations=["src/a.py:1"])])
        self.commit_all("items")
        (self.work / "src/a.py").write_text("".join(f"y{n} = {n}\n" for n in range(10)))
        self.commit_all("a rewritten")

        result = self.preflight()

        self.assertEqual(result["reconcile"]["expired"], ["D-0001"])
        items = self.items()
        self.assertEqual(items["D-0001"]["status"], "stale")
        self.assertIn("after the withdrawal", items["D-0001"]["reason"])
        self.assertEqual(items["D-0002"]["status"], "declined")  # a human rejection never expires

    def test_old_trend_rows_show_dashes_for_new_columns(self):
        (self.dir / "runs.jsonl").write_text(json.dumps({
            "runId": "2026-12-04", "mode": "manual", "backlog": {"high": 0, "medium": 0},
            "totals": {"done": 2, "declined": 3}, "jscpd": {"before": {"clones": 210, "duplicatedLines": 2329}}},
            ensure_ascii=False) + "\n")
        _, trend = self.cli("render", "trend")
        self.assertIn("| 2026-12-04 | manual | - | 0 | 0 | 2 | - | 3 | - | 210 | - | 2329 |", trend)


class MigrateTest(LedgerTestCase):
    """Rewrite a schema 1 ledger and reclassify withdrawals that were recorded as declined."""

    def schema_1_ledger(self):
        ledger = self.read_ledger()
        ledger["schema"] = 1
        del ledger["kept"], ledger["nextKeptId"]
        ledger["nextId"] = 6
        ledger["items"] = [
            make_item("D-0001", status="done"),
            make_item("D-0002", status="declined", reason="no grounds to consolidate", priority="low"),
            make_item("D-0003", status="declined", reason="no grounds to consolidate", priority="low"),
            make_item("D-0004", status="declined", reason="PR #7 was closed without merging", pr=7),
            make_item("D-0005"),
        ]
        self.write_ledger(ledger)
        self.commit_all("a schema 1 ledger")

    def test_migrate_rewrites_schema_and_reclassifies(self):
        self.schema_1_ledger()

        result = self.cli_json("migrate", "--withdrawn", "D-0002,D-0003")

        self.assertEqual(result, {"schema": 2, "schemaOnDisk": 1, "withdrawn": ["D-0002", "D-0003"],
                                  "ledgerChanged": True})
        ledger = self.read_ledger()
        self.assertEqual((ledger["schema"], ledger["kept"], ledger["nextKeptId"]), (2, [], 1))
        items = self.items()
        self.assertEqual(items["D-0002"]["status"], "withdrawn")
        self.assertEqual(items["D-0002"]["reason"], "no grounds to consolidate")
        self.assertEqual(items["D-0002"]["decidedCommit"], self.head())
        self.assertEqual(items["D-0004"]["status"], "declined")
        # a second run changes nothing
        before = (self.dir / "ledger.json").read_text()
        again = self.cli_json("migrate", "--withdrawn", "D-0002,D-0003")
        self.assertEqual((again["withdrawn"], again["ledgerChanged"]), ([], False))
        self.assertEqual((self.dir / "ledger.json").read_text(), before)

    def test_migrate_refuses_human_declines_and_other_statuses(self):
        self.schema_1_ledger()
        before = (self.dir / "ledger.json").read_text()
        for ids in ("D-0002,D-0004", "D-0005", "D-0009"):
            with self.subTest(ids=ids):
                code, _ = self.cli("migrate", "--withdrawn", ids)
                self.assertEqual(code, 2)
        self.assertEqual((self.dir / "ledger.json").read_text(), before)

    def test_migrate_without_ids_only_rewrites_schema(self):
        self.schema_1_ledger()
        result = self.cli_json("migrate")
        self.assertEqual((result["withdrawn"], result["ledgerChanged"]), ([], True))
        self.assertEqual(self.read_ledger()["schema"], 2)


class OutsideTest(LedgerTestCase):
    def test_record_adoption_after_source_files_disappear(self):
        self.update_ledger(nextId=2, items=[make_item("D-0001", priority="low")])
        self.git("rm", "src/a.py")
        self.commit_all("move to b")
        sha = self.head()
        args = ("set", "D-0001", "--status", "pr-open", "--branch", "outside", "--sites-before", "2",
                "--sites-after", "1", "--target", "src/b.py#rule", "--outside-pr", "12")
        self.assertEqual(self.cli(*args, "--commit", sha)[0], 2)
        self.git("checkout", "-qb", "record")
        self.assertEqual(self.preflight("--manual")["reconcile"]["stale"], ["D-0001"])
        self.assertEqual(self.cli(*args, "--commit", "badsha")[0], 2)
        self.assertEqual(self.cli_json(*args, "--commit", sha)["pr"], 12)
        self.commit_all("record")
        self.git("checkout", "-q", "main")
        self.git("merge", "-q", "record")
        self.assertEqual(self.preflight()["reconcile"]["done"], ["D-0001"])
        self.cli_json("set", "D-0001", "--review", "maintained", "--reason", "call sites delegate")
        self.assertEqual(self.items()["D-0001"]["reason"], "outside PR #12")
        self.assertEqual(self.items()["D-0001"]["reviews"][0]["outcome"], "maintained")


class ManualRunTest(LedgerTestCase):
    """Manual runs (using the skill interactively) leave the same records on a worktree's work branch."""

    def test_manual_preflight_runs_on_work_branch(self):
        self.update_ledger(nextId=2, items=[
            make_item("D-0001", status="pr-open", branch="refactor/dedupe-a", commit="abc1234")])
        self.commit_all("merged manual work")
        base = self.head()
        self.git("checkout", "-q", "-b", "refactor/dedupe-b")

        result = self.preflight("--manual")

        self.assertTrue(result["manual"])
        self.assertEqual(result["branch"], "refactor/dedupe-b")
        self.assertEqual(result["base"], {"branch": "main", "sha": base})
        self.assertEqual(result["reconcile"]["done"], ["D-0001"])
        self.assertEqual(self.items()["D-0001"]["status"], "done")

    def test_manual_preflight_refuses_changed_ledger(self):
        # reconciling after setting pr-open on the work branch would mistake an unmerged item for adopted
        self.git("checkout", "-q", "-b", "refactor/dedupe-b")
        self.update_ledger(nextId=2, items=[
            make_item("D-0001", status="pr-open", branch="refactor/dedupe-b", commit="abc1234")])
        self.commit_all("work in progress")

        code, _ = self.cli("preflight", "--manual")

        self.assertEqual(code, 1)
        self.assertIn("ledger differs from the base branch", self.last_stderr)
        self.assertEqual(self.items()["D-0001"]["status"], "pr-open")

    def test_manual_preflight_refuses_branch_behind_base(self):
        (self.work / "src/c.py").write_text("c = 1\n")
        self.commit_all("base moved")
        self.git("checkout", "-q", "-b", "refactor/old", "HEAD~1")

        code, _ = self.cli("preflight", "--manual")

        self.assertEqual(code, 1)
        self.assertIn("is not cut from the latest", self.last_stderr)

    def test_record_run_manual_has_no_duration(self):
        self.git("checkout", "-q", "-b", "refactor/dedupe-b")
        self.preflight("--manual")

        row = self.cli_json("record-run", "--mode", "manual", "--gates", "pass", "--scan-mode", "scoped",
                            now=at(300))

        self.assertIsNone(row["durationMin"])
        self.assertEqual(row["mode"], "manual")
        self.assertEqual(row["scan"]["mode"], "scoped")
        self.assertEqual(row["branch"], "refactor/dedupe-b")
        code, trend = self.cli("render", "trend")
        self.assertIn("| 2026-12-05 | manual | scoped |", trend)

    def test_manual_run_implements_needs_decision_item_with_human_approval(self):
        # On 2026-12-05, in a TypeScript monorepo of about 73,000 lines, a needs-decision item that a
        # human approved in the table could not be moved to pr-open
        self.update_ledger(nextId=2, items=[
            make_item("D-0001", status="needs-decision", reason="touches the public API")])
        self.commit_all("items")
        self.git("checkout", "-q", "-b", "refactor/dedupe-b")
        self.preflight("--manual")
        args = ("set", "D-0001", "--status", "pr-open", "--target", "src/a.py#rule", "--commit", "abc1234",
                "--branch", "refactor/dedupe-b", "--sites-before", "2", "--sites-after", "1")

        code, _ = self.cli(*args)
        self.assertEqual(code, 2)  # the human approval goes into the reason
        item = self.cli_json(*args, "--reason", "approved in the table: keep the public API type names")

        self.assertEqual(item["status"], "pr-open")
        self.assertEqual(item["reason"], "approved in the table: keep the public API type names")

    def test_nightly_run_refuses_needs_decision_to_pr_open(self):
        self.update_ledger(nextId=2, items=[
            make_item("D-0001", status="needs-decision", reason="touches the public API")])
        self.commit_all("items")
        self.preflight()

        code, _ = self.cli("set", "D-0001", "--status", "pr-open", "--target", "src/a.py#rule", "--commit", "abc1234",
                           "--branch", PREFIX + "20261205", "--sites-before", "2", "--sites-after", "1",
                           "--reason", "assumed approved")

        self.assertEqual(code, 2)
        self.assertIn("an unattended run does not", self.last_stderr)
        self.assertEqual(self.items()["D-0001"]["status"], "needs-decision")

    def test_record_run_manual_takes_scan_kind_from_set_scan(self):
        # On 2026-12-05, in a TypeScript monorepo of about 73,000 lines, scan.mode was recorded as null
        # even after set-scan --mode full
        self.git("checkout", "-q", "-b", "refactor/dedupe-b")
        base = self.preflight("--manual")["base"]["sha"]
        self.cli_json("set-scan", "--mode", "full", "--commit", base)

        row = self.cli_json("record-run", "--mode", "manual", "--gates", "pass")

        self.assertEqual(row["scan"]["mode"], "full")
        _, trend = self.cli("render", "trend")
        self.assertIn("| 2026-12-05 | manual | full |", trend)

    def test_record_run_manual_requires_scan_kind(self):
        self.git("checkout", "-q", "-b", "refactor/dedupe-b")
        self.preflight("--manual")

        code, _ = self.cli("record-run", "--mode", "manual", "--gates", "pass")

        self.assertEqual(code, 2)
        self.assertIn("--scan-mode", self.last_stderr)
        self.assertFalse((self.dir / "runs.jsonl").exists())

    def test_record_run_refuses_scan_kind_contradicting_set_scan(self):
        self.git("checkout", "-q", "-b", "refactor/dedupe-b")
        base = self.preflight("--manual")["base"]["sha"]
        self.cli_json("set-scan", "--mode", "incremental", "--commit", base)

        code, _ = self.cli("record-run", "--mode", "manual", "--gates", "pass", "--scan-mode", "full")

        self.assertEqual(code, 2)
        self.assertIn("disagrees with", self.last_stderr)
        row = self.cli_json("record-run", "--mode", "manual", "--gates", "pass", "--scan-mode", "incremental")
        self.assertEqual(row["scan"]["mode"], "incremental")


if __name__ == "__main__":
    unittest.main()
