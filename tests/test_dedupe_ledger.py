"""Check the dedupe-refactor ledger script against throwaway git repositories.

Each test creates a bare origin and a working checkout in a temporary directory and replaces npx
with a fake script. No hosting service, no real user's ~/.claude, no network.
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
assert spec and spec.loader
dedupe_ledger = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = dedupe_ledger
spec.loader.exec_module(dedupe_ledger)

PREFIX = "refactor/dedupe-"
NOW = "2026-12-05T03:00:00+09:00"
RECENT_FULL_SCAN = "2026-12-01T03:00:00+09:00"
LEDGER_DIR = ".maintenance/dedupe"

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
        "id": item_id,
        "title": f"duplication {item_id}",
        "lens": 1,
        "priority": "high",
        "status": "open",
        "locations": ["src/a.py:1"],
        "plan": "consolidate them",
        "impact": "2 sites in src",
        "createdRun": "2026-12-01",
        "updatedRun": "2026-12-01",
        "branch": None,
        "commit": None,
        "pr": None,
        "issue": None,
        "reason": None,
    }
    item.update(fields)
    return item


def make_finding(finding_id, **fields):
    finding = {
        "id": finding_id,
        "title": f"finding {finding_id}",
        "location": "src/a.py:2",
        "note": "the boundary value looks wrong",
        "status": "open",
        "issue": None,
        "createdRun": "2026-12-01",
    }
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
        npx = self.tmp / "bin/npx"
        npx.parent.mkdir()
        npx.write_text(f"#!{sys.executable}\n" + FAKE_NPX)
        npx.chmod(0o755)
        self.npx = npx
        env = mock.patch.dict(
            os.environ,
            {
                "GIT_CONFIG_GLOBAL": str(self.tmp / "gitconfig"),
                "GIT_CONFIG_NOSYSTEM": "1",
                "DEDUPE_NPX": str(self.tmp / "bin/missing-npx"),
                "FAKE_NPX_ARGS": str(self.tmp / "npx-args.json"),
            },
        )
        env.start()
        self.addCleanup(env.stop)
        state_dir = self.tmp / "state"
        state_dir.mkdir()
        patcher = mock.patch.object(dedupe_ledger, "state_dir", lambda: str(state_dir))
        patcher.start()
        self.addCleanup(patcher.stop)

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
        for key, value in overrides.items():
            if isinstance(value, dict):
                config[key].update(value)
            else:
                config[key] = value
        (self.dir / "config.json").write_text(
            json.dumps(config, ensure_ascii=False, indent=2) + "\n"
        )

    def base_ledger(self, **fields):
        ledger = dedupe_ledger.empty_ledger()
        ledger["scan"]["lastFullScanAt"] = RECENT_FULL_SCAN
        ledger.update(fields)
        return ledger

    def write_ledger(self, ledger):
        (self.dir / "ledger.json").write_text(
            json.dumps(ledger, ensure_ascii=False, indent=2) + "\n"
        )

    def read_ledger(self):
        return json.loads((self.dir / "ledger.json").read_text())

    def update_ledger(self, **fields):
        ledger = self.read_ledger()
        ledger.update(fields)
        self.write_ledger(ledger)
        return ledger

    def items(self):
        return {item["id"]: item for item in self.read_ledger()["items"]}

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
        if self.git("branch", "--show-current") == "main":
            self.git("switch", "-qc", "audit-" + self.head()[:10])
        return self.cli_json("preflight", *args, now=now)

    def implement(self):
        (self.work / "src/a.py").write_text("a = 42\n")
        self.git("add", "src/a.py")
        self.git("commit", "-qm", "share rule")
        return self.head()

    def land_run(self):
        """Finish a test run, then advance the disposable base for the next run."""
        if dedupe_ledger.Context(str(self.dir), NOW).fresh_state():
            self.cli_json("record-run", "--scan-mode", "none", "--gates", "unverified")
        if self.git("status", "--porcelain"):
            self.commit_all("run")
        topic = self.git("branch", "--show-current")
        self.git("switch", "-q", "main")
        self.git("merge", "-q", topic)


class ReconcileTest(LedgerTestCase):
    def test_pr_open_on_base_becomes_done(self):
        self.update_ledger(
            nextId=2,
            items=[
                make_item("D-0001", status="pr-open", branch=PREFIX + "20261204", commit="abc1234")
            ],
        )
        self.commit_all("merged work branch")

        result = self.preflight()

        self.assertEqual(result["reconcile"]["done"], ["D-0001"])
        self.assertEqual(self.items()["D-0001"]["status"], "done")

    def test_missing_locations_become_stale(self):
        self.update_ledger(
            nextId=3,
            items=[
                make_item("D-0001", locations=["src/gone.py:3"]),
                make_item("D-0002", locations=["src/gone.py:1", "src/a.py:2"]),
            ],
        )
        self.commit_all("items")

        result = self.preflight()

        self.assertEqual(result["reconcile"]["stale"], ["D-0001"])
        self.assertEqual(self.items()["D-0001"]["status"], "stale")
        self.assertEqual(self.items()["D-0002"]["status"], "open")


class ScanAdviceTest(LedgerTestCase):
    """preflight reports what a scan should cover; the person decides."""

    def test_mode_full_when_never_scanned(self):
        self.write_ledger(dedupe_ledger.empty_ledger())
        self.commit_all("fresh ledger")

        result = self.preflight()

        self.assertTrue(result["scan"]["fullDue"])
        self.assertEqual(result["scan"]["reasons"], ["no full scan on record"])
        self.assertNotIn("mode", result)

    def test_mode_full_when_interval_elapsed(self):
        ledger = self.read_ledger()
        ledger["scan"]["lastFullScanAt"] = "2026-11-04T03:00:00+09:00"
        self.write_ledger(ledger)
        self.commit_all("old scan")

        self.assertTrue(self.preflight()["scan"]["fullDue"])

    def test_mode_incremental_on_changed_files(self):
        (self.work / "src/b.py").write_text("b = 2\n")
        self.commit_all("a change")

        result = self.preflight()

        self.assertFalse(result["scan"]["fullDue"])
        self.assertEqual(result["scan"]["changedFiles"], 1)
        self.assertEqual(Path(result["scan"]["changedFilesPath"]).read_text(), "src/b.py\n")

    def test_mode_noop_when_nothing_to_do(self):
        self.update_ledger(nextId=2, items=[make_item("D-0001", priority="low")])
        self.commit_all("a low item only")

        result = self.preflight()

        self.assertEqual((result["scan"]["fullDue"], result["scan"]["changedFiles"]), (False, 0))
        self.assertEqual(result["backlog"]["low"], 1)

    def test_excluded_paths_do_not_count_as_changed(self):
        for path in ("node_modules/x/index.js", "web/node_modules/y/index.js"):
            (self.work / path).parent.mkdir(parents=True)
            (self.work / path).write_text("module.exports = 1\n")
        self.update_ledger(nextId=2, items=[make_item("D-0001", priority="low")])
        self.commit_all("vendored and ledger changes")

        result = self.preflight()

        self.assertEqual(result["scan"]["changedFiles"], 0)

    def test_globstar_matches_any_depth(self):
        patterns = ["**/node_modules/**", "dist/**"]
        self.assertTrue(dedupe_ledger.is_excluded("node_modules/a.js", patterns))
        self.assertTrue(dedupe_ledger.is_excluded("a/b/node_modules/c/d.js", patterns))
        self.assertTrue(dedupe_ledger.is_excluded("dist/x/y.js", patterns))
        self.assertFalse(dedupe_ledger.is_excluded("src/node_modules_like.js", patterns))


class ItemCommandTest(LedgerTestCase):
    def test_add_and_list(self):
        # the title is non-ASCII on purpose: it must survive the ledger and the list output as is
        self.assertEqual(
            self.cli_json(
                "add",
                "--title",
                "日付整形の重複",
                "--lens",
                "2",
                "--priority",
                "medium",
                "--locations",
                "src/a.py:1, src/b.py:3",
                "--plan",
                "move it into util",
                "--impact",
                "2 sites",
            ),
            {"id": "D-0001"},
        )
        self.assertEqual(
            self.cli_json(
                "add-finding",
                "--title",
                "boundary",
                "--location",
                "src/a.py:9",
                "--note",
                "suspected off-by-one",
            ),
            {"id": "F-0001"},
        )
        item = self.items()["D-0001"]
        self.assertEqual(item["locations"], ["src/a.py:1", "src/b.py:3"])
        self.assertEqual(item["createdRun"], "2026-12-05")
        code, out = self.cli("list", "--status", "open", "--format", "compact")
        self.assertEqual(code, 0)
        self.assertEqual(out, "D-0001\topen\tmedium\t日付整形の重複\tsrc/a.py:1, src/b.py:3\t\n")
        code, _ = self.cli(
            "add",
            "--title",
            "t",
            "--lens",
            "1",
            "--priority",
            "high",
            "--locations",
            "src/a.py:1",
            "--plan",
            "p",
            "--impact",
            "i",
            "--status",
            "needs-decision",
        )
        self.assertEqual(code, 2)

    def test_invalid_transition_exits_2(self):
        self.update_ledger(
            nextId=3, items=[make_item("D-0001", status="done"), make_item("D-0002")]
        )
        before = (self.dir / "ledger.json").read_text()

        for args in (
            ["D-0001", "--status", "open"],
            ["D-0002", "--status", "pr-open", "--commit", "abc1234"],
            ["D-0002", "--status", "needs-decision"],
            ["D-0002", "--status", "done"],
            ["D-0009", "--status", "open"],
        ):
            with self.subTest(args=args):
                code, _ = self.cli("set", *args)
                self.assertEqual(code, 2)
        self.assertEqual((self.dir / "ledger.json").read_text(), before)

        self.commit_all("backlog")
        self.preflight()
        item = self.cli_json(
            "set",
            "D-0002",
            "--status",
            "pr-open",
            "--target",
            "src/a.py#rule",
            "--commit",
            self.implement(),
            "--sites-before",
            "3",
            "--sites-after",
            "1",
        )
        self.assertEqual(item["status"], "pr-open")
        item = self.cli_json("set", "D-0002", "--status", "open")
        self.assertEqual((item["branch"], item["commit"]), (None, None))
        self.assertEqual((item["sitesBefore"], item["sitesAfter"]), (None, None))

    def test_set_scan_records_full_scan_time(self):
        scan = self.cli_json("set-scan", "--mode", "full", "--commit", "abc1234")
        self.assertEqual(scan["lastFullScanAt"], "2026-12-05T03:00:00+09:00")
        self.assertEqual(scan["lastScanCommit"], "abc1234")
        scan = self.cli_json("set-scan", "--mode", "incremental", "--commit", "def5678")
        self.assertEqual(
            (scan["lastScanCommit"], scan["lastFullScanCommit"]), ("def5678", "abc1234")
        )

    def test_validate_reports_bad_shapes(self):
        self.assertEqual(self.cli_json("validate"), {"ok": True, "errors": []})
        self.write_config(scan={"fullIntervalDays": 0})
        self.update_ledger(items=[make_item("D-0001", status="maybe")])
        code, out = self.cli("validate")
        self.assertEqual(code, 1)
        errors = json.loads(out)["errors"]
        self.assertTrue(any("fullIntervalDays" in e for e in errors))
        self.assertTrue(any("status" in e for e in errors))
        self.assertTrue(any("nextId" in e for e in errors))


class RunCommandTest(LedgerTestCase):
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

        self.assertEqual(
            (result["clones"], result["undecided"], result["duplicatedLines"]), (3, 3, 51)
        )
        self.assertNotIn("percentage", json.dumps(result))
        self.assertEqual(
            result["seeds"],
            ["lib/x.py:10 <=> src/a.py:20 (12L/100tok)", "src/a.py:1 <=> src/b.py:3 (9L/48tok)"],
        )
        self.assertTrue(result["recorded"])
        args = json.loads((self.tmp / "npx-args.json").read_text())
        self.assertEqual(args[:3], ["--yes", "jscpd@5.4.3", "--silent"])
        self.assertIn(str(self.dir / "jscpd.json"), args)


def make_kept(kept_id, **fields):
    record = {
        "id": kept_id,
        "title": f"decision {kept_id}",
        "lens": None,
        "locations": ["src/a.py:1", "src/b.py:1"],
        "reason": "only one side has a branch",
        "status": "active",
        "decidedRun": "2026-12-04",
        "decidedCommit": None,
        "expiredRun": None,
        "expiredReason": None,
    }
    record.update(fields)
    return record


class KeptJudgmentTest(LedgerTestCase):
    """Decisions not to consolidate (K-) stay in the ledger for matching new proposals and for expiry."""

    def keep(
        self,
        *extra,
        title="page skeleton",
        locations="src/a.py:1,src/b.py:1",
        reason="only one side has a branch",
    ):
        return self.cli_json(
            "keep", "--title", title, "--locations", locations, "--reason", reason, *extra
        )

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
        for args in (
            ["--title", "t", "--locations", "src/gone.py:1,src/a.py:1", "--reason", "r"],
            ["--title", "t", "--locations", "src/a.py:1", "--reason", " "],
            ["--title", " ", "--locations", "src/a.py:1", "--reason", "r"],
            ["--title", "t", "--locations", " , ", "--reason", "r"],
        ):
            with self.subTest(args=args):
                code, _ = self.cli("keep", *args)
                self.assertEqual(code, 2)
        self.assertEqual((self.dir / "ledger.json").read_text(), before)

    def test_list_shows_items_and_judgments_with_reasons(self):
        self.update_ledger(
            nextId=3,
            items=[
                make_item("D-0001", locations=["src/a.py:1", "src/b.py:3"]),
                make_item("D-0002", status="declined", reason="a human turned it down"),
            ],
        )
        self.keep()

        code, out = self.cli("list", "--format", "compact")

        self.assertEqual(code, 0)
        self.assertEqual(
            out.splitlines(),
            [
                "D-0001\topen\thigh\tduplication D-0001\tsrc/a.py:1, src/b.py:3\t",
                "D-0002\tdeclined\thigh\tduplication D-0002\tsrc/a.py:1\ta human turned it down",
                "K-0001\tactive\t-\tpage skeleton\tsrc/a.py:1, src/b.py:1\tonly one side has a branch",
            ],
        )
        _, out = self.cli("list", "--kind", "kept", "--status", "active", "--format", "compact")
        self.assertEqual([line.split("\t")[0] for line in out.splitlines()], ["K-0001"])
        _, out = self.cli("list", "--kind", "items", "--format", "compact")
        self.assertNotIn("K-0001", out)
        # decisions have no priority, so filtering by priority leaves them out
        self.assertEqual(
            [r["id"] for r in self.cli_json("list", "--priority", "high")], ["D-0001", "D-0002"]
        )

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

        self.land_run()
        self.write_lines("src/a.py", 20, prefix="y")
        self.commit_all("a rewritten")
        result = self.preflight()

        self.assertEqual(result["reconcile"]["expired"], ["K-0001"])
        kept = {k["id"]: k for k in self.read_ledger()["kept"]}
        self.assertEqual(kept["K-0001"]["status"], "expired")
        self.assertEqual(kept["K-0001"]["expiredRun"], result["runId"])
        self.assertIn("src/a.py", kept["K-0001"]["expiredReason"])
        self.assertEqual(kept["K-0002"]["status"], "active")
        self.land_run()
        self.assertEqual(self.preflight()["reconcile"]["expired"], [])

    def test_missing_file_expires_and_unknown_commit_is_left_alone(self):
        self.update_ledger(
            nextKeptId=3,
            kept=[
                make_kept("K-0001", decidedCommit=self.head()),
                make_kept("K-0002", decidedCommit="0" * 40),
            ],
        )  # a shallow clone lacks the commit of the decision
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

        record = self.cli_json(
            "set", "K-0001", "--status", "expired", "--reason", "a human asked to consolidate"
        )
        self.assertEqual(
            (record["status"], record["expiredReason"]), ("expired", "a human asked to consolidate")
        )
        self.commit_all("expired by hand")
        record = self.cli_json(
            "set",
            "K-0001",
            "--status",
            "active",
            "--reason",
            "the branch remains after another look",
        )

        self.assertEqual(
            (record["status"], record["reason"]),
            ("active", "the branch remains after another look"),
        )
        self.assertEqual(record["decidedCommit"], self.head())
        self.assertIsNone(record["expiredReason"])

    def test_schema_1_ledger_is_read_as_the_current_schema(self):
        ledger = self.read_ledger()
        ledger["schema"] = 1
        del ledger["kept"], ledger["nextKeptId"]
        self.write_ledger(ledger)
        self.commit_all("a schema 1 ledger")

        self.assertEqual(self.cli_json("validate"), {"ok": True, "errors": []})
        self.assertEqual(self.keep(), {"id": "K-0001"})
        saved = self.read_ledger()
        self.assertEqual(saved["schema"], 3)
        self.assertEqual(list(saved), list(dedupe_ledger.empty_ledger()))

    def test_deployed_template_config_still_validates(self):
        # a deployed config.json is never overwritten, so it must still pass after the ledger schema goes up
        template = Path(SCRIPT).parents[1] / "templates/config.json"
        config = json.loads(template.read_text())
        (self.dir / "config.json").write_text(
            json.dumps(config, ensure_ascii=False, indent=2) + "\n"
        )

        self.assertEqual(self.cli_json("validate"), {"ok": True, "errors": []})

    def test_newer_schema_is_refused(self):
        self.update_ledger(schema=4)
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
        self.update_ledger(
            nextId=3,
            nextKeptId=3,
            items=[
                make_item(
                    "D-0001",
                    status="declined",
                    reason="a human turned it down",
                    cloneKeys=[dedupe_ledger.clone_key(["src/a.py", "src/b.py"], "one")],
                    locations=["src/a.py:1", "./src/b.py:3"],
                ),
                make_item("D-0002", status="stale", locations=["lib/x.py:10", "src/a.py:20"]),
            ],
            kept=[
                make_kept(
                    "K-0001",
                    locations=["lib/x.py:1", "lib/y.py:1"],
                    cloneKeys=[dedupe_ledger.clone_key(["lib/y.py", "lib/x.py"], "three")],
                ),
                make_kept("K-0002", status="expired", locations=["lib/x.py:10", "src/a.py:20"]),
            ],
        )
        self.commit_all("judgments")
        self.preflight()

        result = self.measure("--label", "before")

        # stale items and expired decisions count the same as not handled
        self.assertEqual((result["clones"], result["undecided"]), (3, 1))
        self.assertEqual(result["seeds"], ["lib/x.py:10 <=> src/a.py:20 (12L/100tok)"])
        row = self.cli_json("record-run", "--gates", "pass", "--scan-mode", "full")
        self.assertEqual(row["cloneMatching"], "fragment-occurrences-v3")
        self.assertEqual(
            row["jscpd"]["before"], {"clones": 3, "undecided": 1, "duplicatedLines": 51}
        )
        _, trend = self.cli("render", "trend")
        self.assertIn("| 3 | 1 | 51 |", trend)

    def test_judging_a_pair_lowers_only_the_undecided_count(self):
        self.preflight()
        self.assertEqual(self.measure("--label", "before")["undecided"], 3)
        # the recorded line numbers are out of date on purpose: a line shift must not undo a decision
        self.update_ledger(
            nextKeptId=2,
            kept=[
                make_kept(
                    "K-0001",
                    locations=["lib/x.py:40", "lib/y.py:7"],
                    cloneKeys=[dedupe_ledger.clone_key(["lib/x.py", "lib/y.py"], "three")],
                )
            ],
        )

        result = self.measure("--label", "after")

        self.assertEqual((result["clones"], result["undecided"]), (3, 2))
        self.assertNotIn("lib/x.py:1 <=> lib/y.py:1 (30L/300tok)", result["seeds"])

    def test_reintroduced_clone_is_visible_and_linked_without_rewriting_adoption(self):
        self.preflight()
        self.measure("--label", "before")
        args = (
            "add",
            "--title",
            "rule",
            "--lens",
            "2",
            "--priority",
            "high",
            "--locations",
            "src/a.py:1,src/b.py:3",
            "--plan",
            "share",
            "--impact",
            "two",
        )
        self.cli_json(*args)
        self.assertEqual(self.measure("--label", "after")["undecided"], 2)
        self.cli_json(
            "set",
            "D-0001",
            "--status",
            "pr-open",
            "--target",
            "src/a.py#rule",
            "--commit",
            self.implement(),
            "--sites-before",
            "2",
            "--sites-after",
            "1",
        )
        self.land_run()
        self.preflight()
        self.assertEqual(self.measure("--label", "before")["undecided"], 3)
        self.cli_json(*args, "--recurrence-of", "D-0001")
        self.assertEqual(self.items()["D-0001"]["status"], "done")
        self.assertEqual(self.items()["D-0002"]["recurrenceOf"], "D-0001")
        row = self.cli_json("record-run", "--gates", "pass", "--scan-mode", "full")
        self.assertEqual(row["outcomes"]["newRecurrences"], 1)
        self.assertEqual((row["totals"]["recurrences"], row["totals"]["unreviewed"]), (1, 1))
        self.assertEqual(row["outcomes"]["byLens"]["2"]["sitesReduced"], 1)

    @unittest.skipUnless(os.getenv("DEDUPE_REAL_JSCPD"), "optional real jscpd 5.4.3 integration")
    def test_real_detector_fixture_and_repeated_fragment(self):
        import shutil

        project = SCRIPT.parents[3] / "evaluation/project"
        shutil.copytree(project, self.work, dirs_exist_ok=True)
        shutil.copyfile(SCRIPT.parents[1] / "templates/jscpd.json", self.dir / "jscpd.json")
        self.commit_all("fixture")
        self.preflight()
        with mock.patch.dict(os.environ, {"DEDUPE_NPX": os.environ["DEDUPE_REAL_JSCPD"]}):
            measured = self.cli_json("measure", "--label", "before")
            self.assertEqual((measured["clones"], measured["duplicatedLines"]), (1, 15), measured)
            body = (self.work / "reports.py").read_text().split("def weekly")[0]
            (self.work / "reports.py").unlink()

            def block(n):
                return body.replace("daily_summary", f"fn{n}").replace(
                    '"""Summaries sent to accounting."""', f"sentinel{n} = {n}"
                )

            (self.work / "a.py").write_text(block(0))
            (self.work / "b.py").write_text(block(1) + "\n" + block(2))
            measured = self.cli_json("measure", "--label", "before")
            self.assertEqual(measured["undecided"], 2, measured)
            locations = measured["seeds"][0].split(" (")[0].replace(" <=> ", ",")
            self.cli_json(
                "keep", "--title", "one pair", "--locations", locations, "--reason", "separate"
            )
            result = self.cli_json("measure", "--label", "after")
            self.assertEqual((result["clones"], result["undecided"]), (2, 1), result)
            self.assertEqual(result["seeds"], measured["seeds"][1:])

    def test_one_keep_does_not_hide_a_third_site_or_ambiguous_line_shift(self):
        self.preflight()
        self.measure("--label", "before")
        self.cli_json(
            "keep",
            "--title",
            "independent",
            "--locations",
            "src/a.py:1,src/b.py:3",
            "--reason",
            "separate owners",
        )
        sample = '{"firstFile": {"name": "src/a.py", "start": 1}, "secondFile": {"name": "src/b.py", "start": 25}, "fragment": "one", "tokens": 70},'
        report = FAKE_NPX.replace('"duplicates": [', '"duplicates": [' + sample).replace(
            '"clones": 3', '"clones": 4'
        )
        self.npx.write_text(f"#!{sys.executable}\n" + report)
        result = self.measure("--label", "after")
        self.assertEqual((result["clones"], result["undecided"]), (4, 3))
        self.assertTrue(any("src/b.py:25 " in seed for seed in result["seeds"]))
        self.assertFalse(any("src/b.py:3 " in seed for seed in result["seeds"]))
        self.npx.write_text(self.npx.read_text().replace('"start": 3}', '"start": 4}'))
        self.assertEqual(self.measure("--label", "after")["undecided"], 4)

    def test_repeated_fragment_inside_one_file_needs_exact_evidence(self):
        pair = ["a:1", "a:20", "key"]
        second = ["a:1", "a:40", "key"]
        ledger = self.base_ledger(items=[make_item("D-0001", cloneKeys=["key"], clonePairs=[pair])])
        self.assertEqual(dedupe_ledger.judged_clones(ledger, [pair, second]), {tuple(pair)})
        self.assertEqual(dedupe_ledger.judged_clones(ledger, [pair, pair]), set())

    def test_rebind_current_seeds_preserves_prior_decisions(self):
        locations = ["src/a.py:8", "src/b.py:90"]
        self.update_ledger(
            nextId=2,
            items=[make_item("D-0001", locations=locations, status="declined", reason="no")],
            nextKeptId=2,
            kept=[make_kept("K-0001", locations=locations, cloneKeys=["legacy"])],
        )
        self.commit_all("legacy decisions")
        self.preflight()
        args = ("--locations", "src/a.py:1,src/b.py:3", "--reason", "verified same rule")
        self.assertEqual(self.cli("rebind", "D-0001", *args)[0], 2)
        self.assertEqual(self.measure("--label", "before")["undecided"], 3)
        self.assertEqual(
            self.cli("rebind", "D-0001", "--locations", "src/a.py:1", "--reason", "r")[0], 2
        )
        for ident in ("D-0001", "K-0001"):
            record = self.cli_json("rebind", ident, *args)
            self.assertEqual(record["locations"], locations)
            self.assertEqual(len(record["clonePairs"]), 1)
        self.assertEqual(self.items()["D-0001"]["reason"], "no")
        self.assertEqual(record["cloneRebindings"][0]["previousKeys"], ["legacy"])
        self.assertEqual(self.measure("--label", "after")["undecided"], 2)

    def test_different_fragments_and_legacy_records_cannot_mask_a_new_clone(self):
        self.update_ledger(
            nextId=2,
            items=[make_item("D-0001", locations=["src/a.py:1", "src/b.py:3"])],
            nextKeptId=2,
            kept=[
                make_kept(
                    "K-0001", cloneKeys=[dedupe_ledger.clone_key(["src/a.py", "src/b.py"], "old")]
                )
            ],
        )
        self.assertEqual(self.measure("--label", "before")["undecided"], 3)
        self.assertNotEqual(
            dedupe_ledger.clone_key(["a", "b"], "x"), dedupe_ledger.clone_key(["a", "c"], "x")
        )
        self.assertEqual(
            dedupe_ledger.clone_key(["a", "b"], "x"), dedupe_ledger.clone_key(["b", "a"], "x")
        )


class SitesTest(LedgerTestCase):
    """Site counts before and after consolidation per implemented item, and the adopted total."""

    def test_pr_open_needs_valid_site_counts(self):
        self.update_ledger(nextId=2, items=[make_item("D-0001")])
        self.commit_all("backlog")
        self.preflight()
        before = (self.dir / "ledger.json").read_text()
        base = [
            "set",
            "D-0001",
            "--status",
            "pr-open",
            "--target",
            "src/a.py#rule",
            "--commit",
            self.implement(),
        ]
        for extra in (
            [],
            ["--sites-before", "3"],
            ["--sites-before", "2", "--sites-after", "2"],
            ["--sites-before", "1", "--sites-after", "0"],
            ["--sites-before", "3", "--sites-after", "-1"],
        ):
            with self.subTest(extra=extra):
                code, _ = self.cli(*base, *extra)
                self.assertEqual(code, 2)
        self.assertEqual((self.dir / "ledger.json").read_text(), before)

        item = self.cli_json(*base, "--sites-before", "4", "--sites-after", "1")

        self.assertEqual((item["sitesBefore"], item["sitesAfter"]), (4, 1))
        self.assertEqual(self.cli_json("validate"), {"ok": True, "errors": []})

    def test_adopted_items_add_up_in_the_trend(self):
        self.update_ledger(
            nextId=4,
            items=[
                make_item(
                    "D-0001",
                    status="pr-open",
                    branch="refactor/a",
                    commit="abc1234",
                    sitesBefore=3,
                    sitesAfter=1,
                ),
                make_item(
                    "D-0002", status="done"
                ),  # an item adopted before site counts were recorded
                make_item(
                    "D-0003",
                    status="declined",
                    reason="a human turned it down",
                    sitesBefore=5,
                    sitesAfter=1,
                ),
            ],
        )
        self.commit_all("merged")
        self.preflight()

        row = self.cli_json("record-run", "--gates", "pass", "--scan-mode", "none")

        self.assertEqual(row["totals"]["sitesReduced"], 2)
        # site counts can be added later to an item that had none
        self.land_run()
        self.preflight()
        self.cli_json("set", "D-0002", "--sites-before", "2", "--sites-after", "1")
        row = self.cli_json("record-run", "--gates", "pass", "--scan-mode", "none")
        self.assertEqual(row["totals"]["sitesReduced"], 3)
        _, trend = self.cli("render", "trend")
        # adopted 2, 3 sites, neither adoption looked at again, no recurrence, 1 declined, 0 withdrawn
        self.assertIn(
            "| 2026-12-05 | manual | none | 0 | 0 | 2 | 3 | 2 | 0 | 1 | 0 | - | - | - |", trend
        )
        self.assertIn(
            "| Sites reduced, cumulative (adopted) | Adoptions not reviewed | Recurrences |", trend
        )


class WithdrawnTest(LedgerTestCase):
    """Items the agent withdrew on verification are counted apart from human rejections (declined)."""

    def test_withdrawn_is_counted_apart_from_declined(self):
        self.update_ledger(
            nextId=4,
            items=[
                make_item("D-0001", priority="low"),
                make_item(
                    "D-0002", status="declined", reason="a human turned it down in the table"
                ),
                make_item("D-0003", status="needs-decision", reason="touches the public API"),
            ],
        )
        self.commit_all("items")
        base = self.head()
        self.preflight()
        code, _ = self.cli("set", "D-0001", "--status", "withdrawn")
        self.assertEqual(code, 2)  # a reason is required
        code, _ = self.cli("set", "D-0003", "--status", "withdrawn", "--reason", "r")
        self.assertEqual(code, 2)  # the agent does not withdraw an item awaiting a human

        item = self.cli_json(
            "set",
            "D-0001",
            "--status",
            "withdrawn",
            "--reason",
            "consolidating needs a flag argument",
        )

        self.assertEqual((item["status"], item["decidedCommit"]), ("withdrawn", base))
        row = self.cli_json(
            "record-run", "--mode", "manual", "--gates", "pass", "--scan-mode", "none"
        )
        self.assertEqual(row["totals"]["declined"], 1)
        self.assertEqual(row["totals"]["withdrawn"], 1)
        self.assertEqual(row["items"]["withdrawn"], 1)
        _, trend = self.cli("render", "trend")
        self.assertIn(
            "| 2026-12-05 | manual | none | 0 | 0 | 0 | 0 | 0 | 0 | 1 | 1 | - | - | - |", trend
        )

        item = self.cli_json("set", "D-0001", "--status", "open")
        self.assertEqual(
            (item["status"], item["decidedCommit"], item["reason"]), ("open", None, None)
        )

    def test_withdrawn_item_goes_stale_when_its_file_is_rewritten(self):
        self.update_ledger(
            nextId=3,
            items=[
                make_item(
                    "D-0001", status="withdrawn", reason="no grounds", decidedCommit=self.head()
                ),
                make_item(
                    "D-0002",
                    status="declined",
                    reason="a human turned it down",
                    locations=["src/a.py:1"],
                ),
            ],
        )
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
        (self.dir / "runs.jsonl").write_text(
            json.dumps(
                {
                    "runId": "2026-12-04",
                    "mode": "manual",
                    "backlog": {"high": 0, "medium": 0},
                    "totals": {"done": 2, "declined": 3},
                    "jscpd": {"before": {"clones": 210, "duplicatedLines": 2329}},
                },
                ensure_ascii=False,
            )
            + "\n"
        )
        _, trend = self.cli("render", "trend")
        self.assertIn(
            "| 2026-12-04 | manual | - | 0 | 0 | 2 | - | - | - | 3 | - | 210 | - | 2329 |", trend
        )


class MigrateTest(LedgerTestCase):
    """Rewrite a schema 1 ledger and reclassify withdrawals that were recorded as declined."""

    def schema_1_ledger(self):
        ledger = self.read_ledger()
        ledger["schema"] = 1
        del ledger["kept"], ledger["nextKeptId"]
        ledger["nextId"] = 6
        ledger["items"] = [
            make_item("D-0001", status="done"),
            make_item(
                "D-0002", status="declined", reason="no grounds to consolidate", priority="low"
            ),
            make_item(
                "D-0003", status="declined", reason="no grounds to consolidate", priority="low"
            ),
            make_item("D-0004", status="declined", reason="PR #7 was closed without merging", pr=7),
            make_item("D-0005"),
        ]
        self.write_ledger(ledger)
        self.commit_all("a schema 1 ledger")

    def test_migrate_rewrites_schema_and_reclassifies(self):
        self.schema_1_ledger()

        result = self.cli_json("migrate", "--withdrawn", "D-0002,D-0003")

        self.assertEqual(
            result,
            {
                "schema": 3,
                "schemaOnDisk": 1,
                "withdrawn": ["D-0002", "D-0003"],
                "ledgerChanged": True,
            },
        )
        ledger = self.read_ledger()
        self.assertEqual((ledger["schema"], ledger["kept"], ledger["nextKeptId"]), (3, [], 1))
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
        self.assertEqual(self.read_ledger()["schema"], 3)


class OutsideTest(LedgerTestCase):
    def test_disappearance_does_not_remove_approval_requirement(self):
        self.update_ledger(
            nextId=2, items=[make_item("D-0001", status="needs-decision", reason="public API")]
        )
        self.git("rm", "src/a.py")
        self.commit_all("move to b")
        self.preflight()
        args = (
            "set",
            "D-0001",
            "--status",
            "pr-open",
            "--outside-pr",
            "9",
            "--commit",
            self.head(),
            "--sites-before",
            "2",
            "--sites-after",
            "1",
            "--target",
            "src/b.py#rule",
        )
        self.assertEqual(self.cli(*args)[0], 2)
        item = self.cli_json(*args, "--reason", "approved same API")
        self.assertEqual(item["reason"], "approved same API")

    def test_record_adoption_after_source_files_disappear(self):
        self.update_ledger(nextId=2, items=[make_item("D-0001", priority="low")])
        self.git("rm", "src/a.py")
        self.commit_all("move to b")
        sha = self.head()
        args = (
            "set",
            "D-0001",
            "--status",
            "pr-open",
            "--branch",
            "record",
            "--sites-before",
            "2",
            "--sites-after",
            "1",
            "--target",
            "src/b.py#rule",
            "--outside-pr",
            "12",
        )
        self.assertEqual(self.cli(*args, "--commit", sha)[0], 2)
        self.git("checkout", "-qb", "record")
        self.assertEqual(self.preflight("--manual")["reconcile"]["stale"], ["D-0001"])
        self.assertEqual(self.cli(*args, "--commit", "badsha")[0], 2)
        self.assertEqual(self.cli_json(*args, "--commit", sha)["pr"], 12)
        self.land_run()
        self.assertEqual(self.preflight()["reconcile"]["done"], ["D-0001"])
        self.cli_json("set", "D-0001", "--review", "maintained", "--reason", "call sites delegate")
        self.assertEqual(self.items()["D-0001"]["reason"], "outside PR #12")
        self.assertEqual(self.items()["D-0001"]["reviews"][0]["outcome"], "maintained")


class ManualRunTest(LedgerTestCase):
    """A run starts with preflight on a work branch and ends with one row in runs.jsonl."""

    def test_manual_preflight_runs_on_work_branch(self):
        self.update_ledger(
            nextId=2,
            items=[
                make_item("D-0001", status="pr-open", branch="refactor/dedupe-a", commit="abc1234")
            ],
        )
        self.commit_all("merged manual work")
        base = self.head()
        self.git("checkout", "-q", "-b", "refactor/dedupe-b")

        result = self.preflight("--manual")

        self.assertEqual(result["branch"], "refactor/dedupe-b")
        self.assertEqual(result["base"], {"branch": "main", "sha": base})
        self.assertEqual(result["reconcile"]["done"], ["D-0001"])
        self.assertEqual(self.items()["D-0001"]["status"], "done")

    def test_manual_preflight_refuses_changed_ledger(self):
        # reconciling after setting pr-open on the work branch would mistake an unmerged item for adopted
        self.git("checkout", "-q", "-b", "refactor/dedupe-b")
        self.update_ledger(
            nextId=2,
            items=[
                make_item("D-0001", status="pr-open", branch="refactor/dedupe-b", commit="abc1234")
            ],
        )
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

    def test_record_run_names_the_branch_and_scan_range(self):
        self.git("checkout", "-q", "-b", "refactor/dedupe-b")
        self.preflight("--manual")

        row = self.cli_json(
            "record-run",
            "--mode",
            "manual",
            "--gates",
            "pass",
            "--scan-mode",
            "scoped",
            now=at(300),
        )

        self.assertNotIn("durationMin", row)  # waiting for approval is not working time
        self.assertEqual(row["mode"], "manual")
        self.assertEqual(row["scan"]["mode"], "scoped")
        self.assertEqual(row["branch"], "refactor/dedupe-b")
        _, trend = self.cli("render", "trend")
        self.assertIn("| 2026-12-05 | manual | scoped |", trend)

    def test_manual_run_implements_needs_decision_item_with_human_approval(self):
        # On 2026-12-05, in a TypeScript monorepo of about 73,000 lines, a needs-decision item that a
        # human approved in the table could not be moved to pr-open
        self.update_ledger(
            nextId=2,
            items=[make_item("D-0001", status="needs-decision", reason="touches the public API")],
        )
        self.commit_all("items")
        self.git("checkout", "-q", "-b", "refactor/dedupe-b")
        self.preflight("--manual")
        args = (
            "set",
            "D-0001",
            "--status",
            "pr-open",
            "--target",
            "src/a.py#rule",
            "--commit",
            self.implement(),
            "--branch",
            "refactor/dedupe-b",
            "--sites-before",
            "2",
            "--sites-after",
            "1",
        )

        code, _ = self.cli(*args)
        self.assertEqual(code, 2)  # the human approval goes into the reason
        item = self.cli_json(
            *args, "--reason", "approved in the table: keep the public API type names"
        )

        self.assertEqual(item["status"], "pr-open")
        self.assertEqual(item["reason"], "approved in the table: keep the public API type names")

    def test_only_reconciliation_adopts_and_implementation_needs_real_code(self):
        self.update_ledger(
            nextId=3,
            items=[
                make_item("D-0001", status="needs-decision"),
                make_item("D-0002", status="pr-open"),
            ],
        )
        for item in ("D-0001", "D-0002"):
            self.assertEqual(self.cli("set", item, "--status", "done")[0], 2)
        self.commit_all("items")
        start = self.preflight()
        self.commit_all("only reconciliation")
        ledger_only = self.head()
        sha = self.implement()
        args = (
            "set",
            "D-0001",
            "--status",
            "pr-open",
            "--target",
            "src/a.py#a",
            "--sites-before",
            "2",
            "--sites-after",
            "1",
            "--commit",
        )
        for invalid in ("nope", "abcd1234", start["base"]["sha"], ledger_only):
            self.assertEqual(self.cli(*args, invalid, "--reason", "approved")[0], 2)
        self.assertEqual(self.cli(*args, sha, "--reason", "   ")[0], 2)
        self.assertEqual(self.cli(*args, sha, "--reason", "approved", "--branch", "other")[0], 2)
        self.cli_json(*args, sha, "--reason", "approved")
        self.assertEqual(self.cli("set", "D-0001", "--commit", "nope")[0], 2)
        self.assertEqual(self.cli("set", "D-0001", "--status", "done")[0], 2)
        self.assertEqual(self.cli("set", "D-0001", "--status", "declined", "--reason", "  ")[0], 2)
        self.land_run()
        self.git("switch", "-qc", "other")
        item = self.cli_json("set", "D-0001", "--status", "pr-open")
        self.assertEqual(item["branch"], start["branch"])

    def test_outside_approval_preserves_the_human_decision(self):
        self.update_ledger(nextId=2, items=[make_item("D-0001", status="needs-decision")])
        self.commit_all("hold")
        self.preflight()
        args = (
            "set",
            "D-0001",
            "--status",
            "pr-open",
            "--target",
            "src/a.py#a",
            "--outside-pr",
            "8",
            "--sites-before",
            "2",
            "--sites-after",
            "1",
            "--commit",
            self.head(),
        )
        self.assertEqual(self.cli(*args)[0], 2)
        item = self.cli_json(*args, "--reason", "approved unchanged API")
        self.assertEqual((item["pr"], item["reason"]), (8, "approved unchanged API"))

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

        code, _ = self.cli(
            "record-run", "--mode", "manual", "--gates", "pass", "--scan-mode", "full"
        )

        self.assertEqual(code, 2)
        self.assertIn("disagrees with", self.last_stderr)
        row = self.cli_json(
            "record-run", "--mode", "manual", "--gates", "pass", "--scan-mode", "incremental"
        )
        self.assertEqual(row["scan"]["mode"], "incremental")


class RunStateTest(LedgerTestCase):
    """The run state lasts as long as the run, and a lost one can be reopened."""

    def start(self, branch="refactor/dedupe-b"):
        self.git("checkout", "-q", "-b", branch)
        return self.preflight()

    def test_run_can_be_recorded_days_after_preflight(self):
        # The state used to end after 24 hours, while a person was still deciding on the table;
        # the run could then be neither recorded nor restarted
        run = self.start()
        self.cli_json(
            "add",
            "--title",
            "rule",
            "--lens",
            "2",
            "--priority",
            "high",
            "--locations",
            "src/a.py:1,src/b.py:1",
            "--plan",
            "share",
            "--impact",
            "two",
            now=at(60 * 24 * 3),
        )
        self.commit_all("inventory")

        row = self.cli_json(
            "record-run", "--gates", "unverified", "--scan-mode", "full", now=at(60 * 24 * 4)
        )

        self.assertEqual((row["runId"], row["items"]["new"]), (run["runId"], 1))
        self.assertEqual(self.items()["D-0001"]["createdRun"], run["runId"])

    def test_recorded_run_is_closed(self):
        self.start()
        self.cli_json("record-run", "--gates", "pass", "--scan-mode", "none")

        self.assertEqual(self.cli("record-run", "--gates", "pass", "--scan-mode", "none")[0], 1)
        self.assertEqual(len((self.dir / "runs.jsonl").read_text().splitlines()), 1)
        # a record added afterwards is not attributed to the closed run
        self.cli_json("add-finding", "--title", "late", "--location", "src/a.py:1", "--note", "n")
        self.assertEqual(self.read_ledger()["findings"][0]["createdRun"], "2026-12-05")

    def test_state_of_another_branch_is_not_used(self):
        self.start()
        self.git("checkout", "-q", "-b", "refactor/other")

        self.assertEqual(self.cli("record-run", "--gates", "pass", "--scan-mode", "none")[0], 1)
        self.assertIn("preflight --continue", self.last_stderr)

    def test_lost_state_is_reopened_without_reconciling(self):
        self.update_ledger(nextId=2, items=[make_item("D-0001")])
        self.commit_all("backlog")
        base = self.head()
        run = self.start()
        (self.work / "src/a.py").write_text("a = 3\n")
        self.commit_all("share the rule")
        self.cli_json(
            "set",
            "D-0001",
            "--status",
            "pr-open",
            "--target",
            "src/a.py#a",
            "--commit",
            self.head(),
            "--sites-before",
            "2",
            "--sites-after",
            "1",
        )
        self.commit_all("record")
        dedupe_ledger.Context(
            str(self.dir), NOW
        ).state_path.unlink()  # another machine, a fresh clone

        self.assertEqual(self.cli("record-run", "--gates", "pass", "--scan-mode", "none")[0], 1)
        self.assertNotEqual(self.cli("preflight")[0], 0)
        self.assertIn("preflight --continue", self.last_stderr)
        again = self.preflight("--continue")

        self.assertTrue(again["continued"])
        self.assertEqual(again["base"]["sha"], base)
        self.assertEqual(again["reconcile"]["done"], [])
        self.assertEqual(self.items()["D-0001"]["status"], "pr-open")  # not mistaken for adopted
        self.assertEqual(again["runId"], run["runId"])
        row = self.cli_json("record-run", "--gates", "pass", "--scan-mode", "none")
        self.assertEqual(row["branch"], "refactor/dedupe-b")
        self.assertEqual(row["items"]["implemented"], 1)
        self.commit_all("close the recovered run")
        self.assertEqual(self.cli("preflight", "--continue")[0], 2)
        self.git("checkout", "-q", "main")
        self.assertEqual(self.cli("preflight", "--continue")[0], 2)

    def test_missing_ledger_never_recreates_or_reuses_ids(self):
        self.start()
        path = self.dir / "ledger.json"
        path.unlink()
        for cmd in [("validate",), ("preflight",), ("preflight", "--continue"), ("migrate",)]:
            self.assertEqual(self.cli(*cmd)[0], 1)
            self.assertIn("restore", self.last_stderr)
            self.assertFalse(path.exists())

    def test_clean_start_requires_attached_topic_and_clean_checkout(self):
        self.assertEqual(self.cli("preflight")[0], 2)
        self.git("switch", "--detach", "-q")
        for args in ([], ["--continue"]):
            self.assertEqual(self.cli("preflight", *args)[0], 2)
        self.git("switch", "-qc", "topic")
        (self.work / "untracked").touch()
        self.assertEqual(self.cli("preflight")[0], 1)
        self.assertIn("uncommitted", self.last_stderr)

    def test_checkpoint_survives_lost_state_and_cannot_be_recorded_twice(self):
        self.update_ledger(nextId=2, items=[make_item("D-0001", status="pr-open")])
        self.commit_all("prior adoption")
        run = self.start()
        self.cli_json(
            "add",
            "--title",
            "new",
            "--lens",
            "1",
            "--priority",
            "low",
            "--locations",
            "src/a.py:1",
            "--plan",
            "p",
            "--impact",
            "i",
        )
        self.cli_json("keep", "--title", "k", "--locations", "src/a.py:1", "--reason", "r")
        self.cli_json("set-scan", "--mode", "full", "--commit", run["base"]["sha"])
        state = dedupe_ledger.Context(str(self.dir), NOW).state_path
        old = state.read_bytes()
        self.assertEqual(self.preflight("--continue")["runId"], run["runId"])
        self.assertEqual(old, state.read_bytes())
        state.unlink()
        self.assertEqual(self.preflight("--continue")["reconcile"]["done"], ["D-0001"])
        row = self.cli_json("record-run", "--gates", "pass")
        self.assertTrue(row["recovered"])
        self.assertEqual(row["runId"], run["runId"])
        self.assertEqual(row["scan"]["mode"], "full")
        self.assertEqual(
            row["items"],
            dict(
                new=1,
                implemented=0,
                reverted=0,
                needsDecisionNew=0,
                withdrawn=0,
                kept=1,
                sitesReduced=0,
            ),
        )
        self.assertEqual(row["reconcile"], dict(done=1, stale=0, expired=0))
        self.assertIsNone(row["jscpd"]["before"])
        self.assertNotIn("pendingRun", self.read_ledger())
        self.commit_all("finished")
        self.assertEqual(self.cli("preflight", "--continue")[0], 2)
        self.assertEqual(len((self.dir / "runs.jsonl").read_text().splitlines()), 1)

    def test_reconcile_and_same_day_counts_are_per_run(self):
        self.update_ledger(nextId=2, items=[make_item("D-0001", status="pr-open")])
        self.commit_all("prior adoption")
        self.git("switch", "-qc", "topic")
        self.assertEqual(self.cli("preflight", "--continue")[0], 2)
        first = self.preflight()
        self.cli_json(
            "add",
            "--title",
            "new",
            "--lens",
            "1",
            "--priority",
            "low",
            "--locations",
            "src/a.py:1",
            "--plan",
            "p",
            "--impact",
            "i",
        )
        self.land_run()
        second = self.preflight()
        self.assertNotEqual(first["runId"], second["runId"])
        self.assertFalse(second["ledgerChanged"])
        self.assertEqual(second["reconcile"]["done"], [])
        row = self.cli_json("record-run", "--scan-mode", "none", "--gates", "pass")
        self.assertEqual(row["items"]["new"], 0)

    def test_other_branch_cannot_overwrite_state_or_resume_it(self):
        first = self.start()
        self.git("switch", "-qc", "second")
        for args in ([], ["--continue"]):
            self.assertNotEqual(self.cli("preflight", *args)[0], 0)
        self.git("switch", "-q", first["branch"])
        self.assertEqual(self.preflight("--continue")["runId"], first["runId"])

    def test_new_clone_of_topic_can_resume_using_tracking_ref(self):
        first = self.start()
        self.cli_json("keep", "--title", "k", "--locations", "src/a.py:1", "--reason", "r")
        self.commit_all("checkpoint")
        clone = self.tmp / "clone"
        self.git("clone", "-qb", first["branch"], ".", str(clone))
        self.work, self.dir = clone, clone / LEDGER_DIR
        self.assertEqual(self.git("branch", "--list", "main"), "")
        self.assertEqual(self.preflight("--continue")["runId"], first["runId"])
        row = self.cli_json("record-run", "--gates", "unverified", "--scan-mode", "scoped")
        self.assertEqual(row["items"]["kept"], 1)

    def test_old_state_does_not_crash_or_silently_misattribute_edits(self):
        self.start()
        path = dedupe_ledger.Context(str(self.dir), NOW).state_path
        data = json.loads(path.read_text())
        del data["scanHead"]
        path.write_text(json.dumps(data))
        self.assertEqual(self.cli("preflight", "--continue")[0], 1)
        self.assertIn("older script", self.last_stderr)
        self.assertNotEqual(self.preflight("--restart")["runId"], data["runId"])

    def test_missing_recorded_history_blocks_recovery_and_recording(self):
        path = self.dir / "runs.jsonl"
        path.write_text('{"runId":"prior"}\n')
        self.commit_all("earlier run")
        self.start()
        path.unlink()
        self.assertEqual(self.cli("preflight", "--continue")[0], 1)
        self.assertEqual(self.cli("record-run", "--scan-mode", "none", "--gates", "pass")[0], 1)
        self.assertFalse(path.exists())

    def test_relative_state_override_is_refused(self):
        with mock.patch.object(dedupe_ledger, "state_dir", lambda: ".state"):
            self.git("switch", "-qc", "topic")
            self.assertEqual(self.cli("preflight")[0], 1)
            self.assertIn("absolute", self.last_stderr)

    def test_state_lives_in_the_git_directory_of_the_checkout(self):
        # not in a temp directory shared with other users of the machine, and one per worktree
        with mock.patch.object(dedupe_ledger, "state_dir", lambda: None):
            self.start()
            path = dedupe_ledger.Context(str(self.dir), NOW).state_path
            self.assertEqual(path, self.work / ".git/dedupe-run.json")
            self.assertTrue(path.exists())
            self.assertEqual(self.git("status", "--porcelain"), "")
            other = self.tmp / "other"
            self.git("worktree", "add", "-q", "-b", "refactor/elsewhere", str(other), "main")
            elsewhere = dedupe_ledger.Context(str(other / LEDGER_DIR), NOW).state_path
            self.assertNotEqual(elsewhere, path)
            self.assertIn(self.work / ".git", elsewhere.parents)


class CorrectionTest(LedgerTestCase):
    """An adoption that did not hold is corrected in the ledger instead of staying counted."""

    def adopted(self):
        self.update_ledger(
            nextId=2,
            items=[
                make_item(
                    "D-0001",
                    status="pr-open",
                    branch="refactor/a",
                    commit="abc1234",
                    target="src/a.py#rule",
                    sitesBefore=3,
                    sitesAfter=1,
                    locations=["src/a.py:1", "src/b.py:1"],
                )
            ],
        )
        self.commit_all("merged, but the reviewer reverted this item inside the PR")
        self.git("checkout", "-q", "-b", "refactor/fix")
        self.assertEqual(self.preflight()["reconcile"]["done"], ["D-0001"])

    def test_adoption_that_did_not_hold_goes_back_to_open(self):
        self.adopted()
        self.assertEqual(self.cli("set", "D-0001", "--status", "open")[0], 2)
        self.assertIn("--reason", self.last_stderr)

        item = self.cli_json(
            "set", "D-0001", "--status", "open", "--reason", "reverted inside the PR before merge"
        )

        self.assertEqual((item["status"], item["commit"], item["branch"]), ("open", None, None))
        self.assertEqual((item["sitesBefore"], item["sitesAfter"]), (None, None))
        self.assertNotIn("target", item)
        self.assertEqual(item["reopened"][0]["commit"], "abc1234")
        self.assertEqual(
            (item["reopened"][0]["sitesBefore"], item["reopened"][0]["sitesAfter"]), (3, 1)
        )
        self.assertEqual(self.cli_json("validate"), {"ok": True, "errors": []})
        row = self.cli_json("record-run", "--gates", "pass", "--scan-mode", "none")
        self.assertEqual((row["totals"]["done"], row["totals"]["sitesReduced"]), (0, 0))
        self.assertEqual(row["backlog"]["high"], 1)

    def test_reopening_is_refused_when_a_recurrence_already_tracks_it(self):
        self.adopted()
        self.cli_json(
            "add",
            "--title",
            "rule again",
            "--lens",
            "2",
            "--priority",
            "high",
            "--locations",
            "src/a.py:1,src/b.py:1",
            "--plan",
            "share",
            "--impact",
            "two",
            "--recurrence-of",
            "D-0001",
        )
        before = (self.dir / "ledger.json").read_text()

        code, _ = self.cli("set", "D-0001", "--status", "open", "--reason", "it came back")

        self.assertEqual(code, 2)
        self.assertIn("recurrence", self.last_stderr)
        self.assertEqual((self.dir / "ledger.json").read_text(), before)

    def test_correction_preserves_adoption_and_review_without_leaking_pr(self):
        self.adopted()
        ledger = self.read_ledger()
        ledger["items"][0].update(pr=12, reason="approved API")
        self.write_ledger(ledger)
        self.cli_json("set", "D-0001", "--review", "maintained", "--reason", "callers checked")
        item = self.cli_json("set", "D-0001", "--status", "open", "--reason", "never merged")
        self.assertIsNone(item["pr"])
        self.assertNotIn("reviews", item)
        history = item["reopened"][0]
        self.assertEqual(
            (history["pr"], history["target"], history["branch"]),
            (12, "src/a.py#rule", "refactor/a"),
        )
        self.assertEqual(history["previousReason"], "approved API")
        self.assertEqual(history["reviews"][0]["reason"], "callers checked")
        item = self.cli_json("set", "D-0001", "--status", "declined", "--reason", "rejected")
        self.assertEqual(item["reopened"][0]["reason"], "never merged")

    def test_mistaken_recurrence_can_be_corrected_even_after_decline(self):
        self.adopted()
        self.cli_json(
            "add",
            "--title",
            "rule",
            "--lens",
            "2",
            "--priority",
            "low",
            "--locations",
            "src/a.py:1",
            "--plan",
            "p",
            "--impact",
            "i",
            "--recurrence-of",
            "D-0001",
        )
        self.cli_json("set", "D-0002", "--status", "declined", "--reason", "duplicate report")
        self.assertEqual(self.cli("unlink-recurrence", "D-0002", "--reason", " ")[0], 2)
        item = self.cli_json("unlink-recurrence", "D-0002", "--reason", "never adopted")
        self.assertIsNone(item["recurrenceOf"])
        self.assertEqual(item["removedRecurrences"][0]["recurrenceOf"], "D-0001")
        self.assertEqual(item["reason"], "duplicate report")
        self.cli_json("set", "D-0001", "--status", "open", "--reason", "never adopted")
        row = self.cli_json("record-run", "--gates", "pass", "--scan-mode", "none")
        self.assertEqual((row["totals"]["done"], row["totals"]["recurrences"]), (0, 0))

    def test_pr_open_branch_defaults_to_the_work_branch(self):
        self.update_ledger(nextId=2, items=[make_item("D-0001")])
        self.commit_all("backlog")
        self.git("checkout", "-q", "-b", "refactor/dedupe-b")
        self.preflight()

        item = self.cli_json(
            "set",
            "D-0001",
            "--status",
            "pr-open",
            "--target",
            "src/a.py#a",
            "--commit",
            self.implement(),
            "--sites-before",
            "2",
            "--sites-after",
            "1",
        )

        self.assertEqual(item["branch"], "refactor/dedupe-b")


class OutsideErrorTest(LedgerTestCase):
    """Each reason `--outside-pr` is refused says which one it was."""

    ARGS = (
        "set",
        "D-0001",
        "--status",
        "pr-open",
        "--sites-before",
        "2",
        "--sites-after",
        "1",
        "--target",
        "src/b.py#rule",
        "--outside-pr",
        "12",
    )

    def test_each_refusal_names_its_cause(self):
        self.update_ledger(nextId=2, items=[make_item("D-0001")])
        self.commit_all("backlog")
        sha = self.head()

        def refused(*args):
            self.assertEqual(self.cli(*args)[0], 2)
            return self.last_stderr

        self.assertIn("run preflight", refused(*self.ARGS, "--commit", sha))
        self.assertEqual(self.cli("preflight")[0], 2)
        self.assertIn("base branch", self.last_stderr)
        self.git("checkout", "-q", "-b", "record")
        self.preflight()
        self.assertIn("must be the SHA", refused(*self.ARGS, "--commit", "main"))
        (self.work / "src/c.py").write_text("c = 1\n")
        self.commit_all("not merged")
        self.assertIn("as of preflight", refused(*self.ARGS, "--commit", self.head()))
        item = self.cli_json(*self.ARGS, "--commit", sha)
        self.assertEqual((item["pr"], item["branch"]), (12, "record"))


class TrendTest(LedgerTestCase):
    def test_counts_under_an_earlier_matching_rule_are_marked(self):
        rows = [
            {
                "runId": "2026-12-04",
                "mode": "manual",
                "jscpd": {"before": {"clones": 9, "undecided": 4}},
            },
            {
                "runId": "2026-12-05",
                "mode": "manual",
                "cloneMatching": dedupe_ledger.CLONE_MATCHING,
                "jscpd": {"before": {"clones": 9, "undecided": 2}},
            },
        ]
        (self.dir / "runs.jsonl").write_text("".join(json.dumps(row) + "\n" for row in rows))

        _, trend = self.cli("render", "trend")

        self.assertIn("| 9 | 4 † | - |", trend)
        self.assertIn("| 9 | 2 | - |", trend)
        self.assertIn("† counted under an earlier matching rule", trend)

    def test_reviews_and_recurrences_qualify_the_cumulative_total(self):
        self.update_ledger(
            nextId=4,
            items=[
                make_item(
                    "D-0001",
                    status="done",
                    sitesBefore=3,
                    sitesAfter=1,
                    reviews=[
                        {"run": "2026-12-02", "outcome": "maintained", "reason": "r", "commit": "c"}
                    ],
                ),
                make_item("D-0002", status="done", sitesBefore=2, sitesAfter=1),
                make_item("D-0003", recurrenceOf="D-0002"),
            ],
        )
        self.commit_all("history")
        self.git("checkout", "-q", "-b", "refactor/dedupe-b")
        self.preflight()

        row = self.cli_json("record-run", "--gates", "pass", "--scan-mode", "none")

        self.assertEqual(
            row["totals"]["sitesReduced"], 3
        )  # past work; the recurrence does not lower it
        self.assertEqual((row["totals"]["unreviewed"], row["totals"]["recurrences"]), (1, 1))
        self.assertEqual(row["outcomes"]["latestReview"], {"maintained": 1, "retired": 0})
        _, trend = self.cli("render", "trend")
        self.assertIn("| 2 | 3 | 1 | 1 | 0 | 0 |", trend)

    def test_issue_body_leaves_the_ledger_to_maintainers(self):
        self.update_ledger(
            nextId=2,
            nextFindingId=2,
            items=[make_item("D-0001", status="needs-decision", reason="touches the public API")],
            findings=[make_finding("F-0001")],
        )

        _, issue = self.cli("render", "issue", "D-0001")
        self.assertIn("touches the public API", issue)
        self.assertIn("code and tests only", issue)
        self.assertIn("target file and symbol", issue)
        self.assertIn("after verifying the diff", issue)
        self.assertNotIn("ledger.py", issue)
        self.assertNotIn("label", issue)
        _, finding = self.cli("render", "issue", "F-0001")
        self.assertIn("Leave .maintenance/dedupe/ unchanged", finding)
        self.assertNotIn("ledger.py", finding)
        with self.assertRaises(SystemExit):
            self.cli("render", "pr")


class RetiredTest(LedgerTestCase):
    """What unattended runs left behind in a deployment does not break the commands that remain."""

    def test_old_config_keys_and_ledger_bookkeeping_are_dropped(self):
        config = json.loads((self.dir / "config.json").read_text())
        config.update(
            gates=[{"name": "test", "command": "true"}],
            restricted=["src/auth"],
            caps={"itemsPerRun": 3, "maxAttempts": 2},
            issues={"mode": "auto"},
            branchPrefix="claude/nightly-dedupe-",
        )
        (self.dir / "config.json").write_text(json.dumps(config))
        ledger = self.read_ledger()
        ledger.update(
            schema=2,
            reconciledPrs=[7],
            declinedStreak=2,
            items=[make_item("D-0001", attempts=2)],
            nextId=2,
        )
        self.write_ledger(ledger)
        self.commit_all("an older deployment")
        self.git("checkout", "-q", "-b", "refactor/dedupe-b")

        self.assertEqual(self.cli_json("validate"), {"ok": True, "errors": []})
        result = self.preflight("--manual", "--no-gh")  # the flags older instructions passed

        self.assertTrue(result["ledgerChanged"])
        saved = self.read_ledger()
        self.assertEqual(saved["schema"], 3)
        self.assertNotIn("reconciledPrs", saved)
        self.assertNotIn("declinedStreak", saved)
        self.assertEqual(saved["items"][0]["status"], "open")
        for command in ("pick", "budget", "delivery", "resume", "issue-candidates"):
            with self.subTest(command), self.assertRaises(SystemExit):
                self.cli(command)


if __name__ == "__main__":
    unittest.main()
