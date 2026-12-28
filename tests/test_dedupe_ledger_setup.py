"""Check the dedupe ledger setup script against a temporary repository and a fake skill directory."""

import contextlib
import hashlib
import importlib.util
import io
import json
from pathlib import Path
import re
import shlex
import subprocess
import sys
import tempfile
import unittest

SCRIPT = Path(__file__).resolve().parents[1] / "skills/dedupe-refactor/scripts/ledger_setup.py"
REAL_SKILL = SCRIPT.parent.parent
REAL_TEMPLATES = REAL_SKILL / "templates"
spec = importlib.util.spec_from_file_location("ledger_setup", SCRIPT)
assert spec and spec.loader
ledger_setup = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = ledger_setup
spec.loader.exec_module(ledger_setup)
LEDGER_SCRIPT = SCRIPT.parent / "dedupe_ledger.py"
ledger_spec = importlib.util.spec_from_file_location("dedupe_ledger_for_setup", LEDGER_SCRIPT)
assert ledger_spec and ledger_spec.loader
dedupe_ledger = importlib.util.module_from_spec(ledger_spec)
sys.modules[ledger_spec.name] = dedupe_ledger
ledger_spec.loader.exec_module(dedupe_ledger)

SKILL_MD = """\
---
name: dedupe-refactor
description: >
  fake
---

# Dedupe

first half

---

second half – end
"""
GENERIC = ["ledger.py", "procedure.md", "README.md", "LICENSE"]
SCHEMA_1_GENERIC = ["ledger.py", "procedure.md", "runbook.md"]
FILES = [
    *GENERIC,
    "vendor.json",
    "config.json",
    "jscpd.json",
    "ledger.json",
    "runs.jsonl",
]


def git(cwd: Path, *args: str) -> None:
    subprocess.run(["git", "-C", str(cwd), *args], check=True, capture_output=True)


class LedgerSetupTest(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base = Path(tmp.name).resolve()
        self.repo = base / "repo"
        self.repo.mkdir()
        git(self.repo, "init", "-q", "-b", "main")
        self.skill = base / "skill"
        (self.skill / "scripts").mkdir(parents=True)
        (self.skill / "templates").mkdir()
        for name in ["config.json", "jscpd.json"]:
            (self.skill / "templates" / name).write_bytes((REAL_TEMPLATES / name).read_bytes())
        (self.skill / "SKILL.md").write_text(SKILL_MD, encoding="utf-8")
        (self.skill / "scripts" / "dedupe_ledger.py").write_text("print('v1')\n", encoding="utf-8")
        (self.skill / "templates" / "deployed-readme.md").write_text(
            "# guide v1\n", encoding="utf-8"
        )
        (self.skill / "LICENSE").write_text("MIT License\n", encoding="utf-8")
        (self.skill / "VERSION").write_text("1.2.3\n", encoding="utf-8")
        self.target = self.repo / ".maintenance" / "dedupe"

    def run_setup(self, *args: str) -> tuple[int, str, str]:
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = ledger_setup.main(
                ["--repo", str(self.repo), "--skill-dir", str(self.skill), *args]
            )
        return rc, out.getvalue(), err.getvalue()

    def snapshot(self) -> dict:
        return {
            str(p.relative_to(self.repo)): (p.read_bytes(), p.stat().st_mtime_ns)
            for p in sorted(self.repo.rglob("*"))
            if p.is_file() and ".git" not in p.relative_to(self.repo).parts
        }

    def config(self) -> dict:
        return json.loads((self.target / "config.json").read_text(encoding="utf-8"))

    def vendor(self) -> dict:
        return json.loads((self.target / "vendor.json").read_text(encoding="utf-8"))

    def make_schema_1_deployment(self) -> None:
        """Turn the target into what an older skill left: three generic files and a schema 1 record.

        One of the three is runbook.md, the procedure for unattended runs, which is no longer shipped.
        """
        self.run_setup()
        for name in set(GENERIC) - set(SCHEMA_1_GENERIC):
            (self.target / name).unlink()
        for name in SCHEMA_1_GENERIC:
            (self.target / name).write_text(f"old {name}\n", encoding="utf-8")
        record = {
            "schema": 1,
            "source": "old-private-source",
            "commit": "0" * 40,
            "date": "2026-01-01",
            "files": {
                n: hashlib.sha256(f"old {n}\n".encode()).hexdigest() for n in SCHEMA_1_GENERIC
            },
        }
        (self.target / "vendor.json").write_text(
            json.dumps(record, indent=2) + "\n", encoding="utf-8"
        )

    def test_first_deploy_creates_the_generic_and_repository_files(self) -> None:
        rc, out, _ = self.run_setup()
        self.assertEqual(rc, 0)
        self.assertEqual(sorted(p.name for p in self.target.iterdir()), sorted(FILES))
        ledger = json.loads((self.target / "ledger.json").read_text(encoding="utf-8"))
        self.assertEqual(ledger["items"], [])
        self.assertEqual(ledger["nextId"], 1)
        self.assertEqual((self.target / "runs.jsonl").read_text(), "")
        self.assertEqual(self.config()["baseBranch"], "main")
        self.assertEqual(
            self.config()["scan"]["exclude"],
            json.loads((REAL_TEMPLATES / "jscpd.json").read_text())["ignore"],
        )
        self.assertEqual(sorted(self.config()), ["baseBranch", "measure", "scan", "schema"])
        self.assertNotIn("gh ", out)
        self.assertNotIn("label", out)
        self.assertEqual(dedupe_ledger.validate_config(self.config(), self.config()), [])

    def test_rerun_changes_neither_content_nor_mtime(self) -> None:
        (self.repo / ".prettierignore").write_text("dist\n", encoding="utf-8")
        self.run_setup()
        before = self.snapshot()
        rc, _, _ = self.run_setup()
        self.assertEqual(rc, 0)
        self.assertEqual(self.snapshot(), before)

    def test_rerun_never_reinitializes_missing_history(self):
        self.run_setup()
        for name in ("ledger.json", "runs.jsonl"):
            path = self.target / name
            contents = path.read_bytes()
            path.unlink()
            before = self.snapshot()
            for args in ([], ["--update", "--force"], ["--check-only"]):
                rc, _, err = self.run_setup(*args)
                self.assertEqual(rc, 1)
                self.assertIn(name, err)
                self.assertEqual(self.snapshot(), before)
            path.write_bytes(contents)

    def test_repeated_update_changes_neither_content_nor_mtime(self) -> None:
        self.run_setup()
        before = self.snapshot()
        rc, out, _ = self.run_setup("--update")
        self.assertEqual(rc, 0)
        self.assertEqual(self.snapshot(), before)
        self.assertNotIn("source differs", out)

    def test_vendor_is_not_rewritten_when_only_the_date_differs(self) -> None:
        self.run_setup()
        path = self.target / "vendor.json"
        path.write_text(
            json.dumps({**self.vendor(), "date": "2026-01-01"}, indent=2) + "\n", encoding="utf-8"
        )
        before = self.snapshot()
        self.run_setup("--update")
        self.assertEqual(self.snapshot(), before)

    def test_first_deploy_puts_the_guide_and_the_license_next_to_the_copies(self) -> None:
        _, out, _ = self.run_setup()
        self.assertEqual((self.target / "README.md").read_text(encoding="utf-8"), "# guide v1\n")
        self.assertEqual((self.target / "LICENSE").read_text(encoding="utf-8"), "MIT License\n")
        self.assertIn("Link .maintenance/dedupe/README.md", out)

    def test_vendor_traces_the_copies_to_a_public_source_version_and_license(self) -> None:
        self.run_setup()
        vendor = self.vendor()
        self.assertEqual(
            list(vendor), ["schema", "source", "version", "commit", "date", "license", "files"]
        )
        self.assertEqual(vendor["schema"], 2)
        self.assertEqual(vendor["source"], "https://github.com/k0kishima/dedupe-refactor")
        self.assertEqual(vendor["version"], "1.2.3")
        self.assertIsNone(vendor["commit"])  # the fake skill dir is not a Git checkout
        self.assertRegex(vendor["date"], r"^\d{4}-\d{2}-\d{2}$")
        self.assertEqual(vendor["license"], "MIT")
        self.assertEqual(
            vendor["files"],
            {
                name: hashlib.sha256((self.target / name).read_bytes()).hexdigest()
                for name in GENERIC
            },
        )

    def test_vendor_records_the_commit_of_the_skill_checkout(self) -> None:
        git(self.skill, "init", "-q")
        git(
            self.skill,
            "-c",
            "user.name=t",
            "-c",
            "user.email=t@example.com",
            "-c",
            "commit.gpgsign=false",
            "commit",
            "-q",
            "--allow-empty",
            "-m",
            "skill",
        )
        self.run_setup()
        self.assertEqual(self.vendor()["commit"], ledger_setup.git(self.skill, "rev-parse", "HEAD"))
        self.assertRegex(self.vendor()["commit"], r"^[0-9a-f]{40}$")

    def test_missing_version_stops_before_anything_is_written(self) -> None:
        (self.skill / "VERSION").unlink()
        with self.assertRaises(SystemExit) as caught:
            self.run_setup()
        self.assertIn("VERSION", str(caught.exception))
        self.assertFalse(self.target.exists())

    def test_update_moves_an_untouched_schema_1_deployment_to_schema_2_without_force(self) -> None:
        self.make_schema_1_deployment()
        rc, out, _ = self.run_setup("--update")
        self.assertEqual(rc, 0)
        self.assertEqual(sorted(p.name for p in self.target.iterdir()), sorted(FILES))
        self.assertEqual((self.target / "ledger.py").read_text(encoding="utf-8"), "print('v1')\n")
        self.assertEqual(self.vendor()["schema"], 2)
        self.assertEqual(list(self.vendor()["files"]), GENERIC)
        notices = [ln for ln in out.splitlines() if "source differs" in ln]
        self.assertEqual(len(notices), 1)
        self.assertIn("old-private-source", notices[0])
        self.assertIn(ledger_setup.SOURCE_URL, notices[0])

    def test_update_refuses_a_translated_schema_1_copy_unless_forced(self) -> None:
        self.make_schema_1_deployment()
        (self.target / "procedure.md").write_text("# D\u00e9doublonnage\n", encoding="utf-8")
        before = self.snapshot()
        rc, _, err = self.run_setup("--update")
        self.assertEqual(rc, 1)
        self.assertIn("procedure.md", err)
        self.assertIn("translated", err)
        self.assertIn("--force", err)
        self.assertEqual(self.snapshot(), before)
        rc, _, _ = self.run_setup("--update", "--force")
        self.assertEqual(rc, 0)
        self.assertTrue(
            (self.target / "procedure.md").read_text(encoding="utf-8").startswith("# Dedupe\n")
        )
        self.assertEqual(self.vendor()["schema"], 2)

    def test_update_refuses_a_readme_the_record_does_not_know_unless_it_is_the_new_one(
        self,
    ) -> None:
        self.make_schema_1_deployment()
        readme = self.target / "README.md"
        readme.write_bytes(b"our own notes \xff\n")  # not UTF-8: still refused, not a crash
        rc, _, err = self.run_setup("--update")
        self.assertEqual(rc, 1)
        self.assertIn("README.md", err)
        self.assertEqual(readme.read_bytes(), b"our own notes \xff\n")
        self.assertEqual(self.vendor()["schema"], 1)
        readme.write_text("# guide v1\n", encoding="utf-8")
        rc, _, _ = self.run_setup("--update")
        self.assertEqual(rc, 0)

    def test_first_deploy_refuses_to_overwrite_an_existing_readme_unless_forced(self) -> None:
        self.target.mkdir(parents=True)
        (self.target / "README.md").write_text("our own notes\n", encoding="utf-8")
        rc, _, err = self.run_setup()
        self.assertEqual(rc, 1)
        self.assertIn("README.md", err)
        self.assertEqual([p.name for p in self.target.iterdir()], ["README.md"])
        rc, _, _ = self.run_setup("--force")
        self.assertEqual(rc, 0)
        self.assertEqual((self.target / "README.md").read_text(encoding="utf-8"), "# guide v1\n")

    def test_edited_config_survives_rerun_and_update(self) -> None:
        self.run_setup()
        edited = self.config()
        edited["scan"]["fullIntervalDays"] = 7
        text = json.dumps(edited, indent=2, ensure_ascii=False) + "\n"
        (self.target / "config.json").write_text(text, encoding="utf-8")
        self.run_setup()
        self.assertEqual((self.target / "config.json").read_text(encoding="utf-8"), text)
        rc, _, _ = self.run_setup("--update")
        self.assertEqual(rc, 0)
        self.assertEqual((self.target / "config.json").read_text(encoding="utf-8"), text)

    def test_update_replaces_generic_files_and_vendor(self) -> None:
        self.run_setup()
        (self.skill / "templates" / "deployed-readme.md").write_text(
            "# guide v2\n", encoding="utf-8"
        )
        rc, _, _ = self.run_setup()  # a plain rerun leaves the generic files alone
        self.assertEqual((self.target / "README.md").read_text(), "# guide v1\n")
        rc, _, _ = self.run_setup("--update")
        self.assertEqual(rc, 0)
        self.assertEqual((self.target / "README.md").read_text(), "# guide v2\n")
        self.assertEqual(
            self.vendor()["files"]["README.md"], hashlib.sha256(b"# guide v2\n").hexdigest()
        )

    def test_update_removes_the_retired_runbook(self) -> None:
        # the procedure for unattended runs would otherwise stay next to a ledger script that no
        # longer has its commands
        self.make_schema_1_deployment()
        rc, out, _ = self.run_setup("--update", "--check-only")
        self.assertEqual(rc, 0)
        self.assertIn("runbook.md (no longer shipped)", out)
        self.assertTrue((self.target / "runbook.md").exists())
        rc, _, _ = self.run_setup("--update")
        self.assertEqual(rc, 0)
        self.assertFalse((self.target / "runbook.md").exists())
        self.assertNotIn("runbook.md", self.vendor()["files"])

    def test_update_keeps_an_edited_runbook_unless_forced(self) -> None:
        self.make_schema_1_deployment()
        (self.target / "runbook.md").write_text("our own night procedure\n", encoding="utf-8")
        before = self.snapshot()
        rc, _, err = self.run_setup("--update")
        self.assertEqual(rc, 1)
        self.assertIn("runbook.md", err)
        self.assertEqual(self.snapshot(), before)
        rc, _, _ = self.run_setup("--update", "--force")
        self.assertEqual(rc, 0)
        self.assertFalse((self.target / "runbook.md").exists())

    def test_update_refuses_hand_edited_generic_file_unless_forced(self) -> None:
        self.run_setup()
        (self.target / "ledger.py").write_text("print('local fix')\n", encoding="utf-8")
        (self.skill / "templates" / "deployed-readme.md").write_text(
            "# guide v2\n", encoding="utf-8"
        )
        rc, _, err = self.run_setup("--update")
        self.assertEqual(rc, 1)
        self.assertIn("ledger.py", err)
        self.assertEqual((self.target / "ledger.py").read_text(), "print('local fix')\n")
        self.assertEqual((self.target / "README.md").read_text(), "# guide v1\n")
        rc, _, _ = self.run_setup("--update", "--force")
        self.assertEqual(rc, 0)
        self.assertEqual((self.target / "ledger.py").read_text(), "print('v1')\n")

    def test_deployed_procedure_includes_the_standalone_ledger_steps(self):
        text = ledger_setup.generic_contents(REAL_SKILL)["procedure.md"]
        reference = (REAL_SKILL / "references/ledger.md").read_text()
        self.assertIn(reference, text)
        self.assertEqual(text.count("## Running in a repository that has a ledger"), 1)
        self.assertNotIn("references/ledger.md", text)
        for command in ("preflight --continue", "rebind", "unlink-recurrence", "record-run"):
            self.assertIn(command, text)

    def test_procedure_drops_only_the_leading_frontmatter(self) -> None:
        self.run_setup()
        text = (self.target / "procedure.md").read_text(encoding="utf-8")
        self.assertTrue(text.startswith("# Dedupe\n"))
        self.assertNotIn("name: dedupe-refactor", text)
        self.assertIn("\n---\n", text)
        self.assertIn("second half – end", text)

    def test_ignore_line_added_only_to_existing_files_and_once(self) -> None:
        (self.repo / ".prettierignore").write_text("dist", encoding="utf-8")
        self.run_setup()
        self.run_setup()
        self.assertEqual((self.repo / ".prettierignore").read_text(), "dist\n.maintenance/\n")
        self.assertFalse((self.repo / ".eslintignore").exists())

    def test_old_gates_option_is_accepted_and_ignored(self) -> None:
        self.assertEqual(self.run_setup("--gates", "make check, make test")[0], 0)
        self.assertNotIn("gates", self.config())

    def test_empty_ledger_matches_the_ledger_script(self) -> None:
        # The setup script keeps its own copy to run standalone; it must not drift from the ledger script
        self.assertEqual(ledger_setup.EMPTY_LEDGER, dedupe_ledger.empty_ledger())

    def test_shipped_version_and_license_are_usable(self) -> None:
        self.assertRegex(ledger_setup.skill_version(REAL_SKILL), r"^\d+\.\d+\.\d+$")
        text = (REAL_SKILL / "LICENSE").read_text(encoding="utf-8")
        self.assertTrue(text.startswith("MIT License\n"))
        self.assertIn(
            "The above copyright notice and this permission notice shall be included", text
        )

    def test_guide_shows_only_commands_the_ledger_script_accepts(self) -> None:
        text = (REAL_TEMPLATES / "deployed-readme.md").read_text(encoding="utf-8")
        self.assertLessEqual(len(text.splitlines()), 80)
        lines = [
            ln for block in re.findall(r"```sh\n(.*?)```", text, re.S) for ln in block.splitlines()
        ]
        lines += re.findall(r"`(ledger\.py set [^`]+)`", text)
        parser = dedupe_ledger.build_parser()
        commands = []
        for line in lines:
            args = re.sub(r"<[^>]+>", "1", line.split("ledger.py ", 1)[1])
            commands.append(
                parser.parse_args(shlex.split(args)).command
            )  # exits on an unknown option
        self.assertEqual(commands, ["list", "preflight", "set", "record-run", "set", "set"])

    def test_documents_name_only_commands_the_ledger_script_has(self) -> None:
        # the procedure, the guides and the script are edited separately; a removed command that a
        # document still tells the agent to run fails only when someone follows it
        parser = dedupe_ledger.build_parser()
        known = set(next(a for a in parser._actions if a.dest == "command").choices)
        for path in (
            REAL_SKILL / "SKILL.md",
            REAL_SKILL / "references/ledger.md",
            REAL_SKILL / "README.md",
            REAL_TEMPLATES / "deployed-readme.md",
            REAL_SKILL.parents[1] / "README.md",
        ):
            text = path.read_text(encoding="utf-8")
            named = set(re.findall(r"(?:`|dedupe/)ledger\.py ([a-z][a-z-]+)", text))
            with self.subTest(path.name):
                self.assertTrue(named)
                self.assertEqual(named - known, set())
                self.assertNotIn("nightly.md", text)
                self.assertNotIn("nightly_setup.py --", text)

    def test_update_preview_never_writes_even_with_force(self) -> None:
        self.make_schema_1_deployment()
        (self.target / "ledger.py").write_text("custom")
        old = self.snapshot()
        self.assertEqual(self.run_setup("--update", "--check-only")[0], 1)
        rc, out, _ = self.run_setup("--update", "--check-only", "--force")
        self.assertEqual(rc, 0)
        self.assertIn("ledger.py", out)
        self.assertEqual(self.snapshot(), old)

    def test_topic_branch_needs_an_unambiguous_base(self) -> None:
        git(self.repo, "checkout", "-qb", "setup/topic")
        self.assertEqual(self.run_setup()[0], 1)
        self.assertFalse(self.target.exists())
        self.assertEqual(self.run_setup("--base", "trunk")[0], 0)
        self.assertEqual(self.config()["baseBranch"], "trunk")

    def test_check_only_writes_nothing(self) -> None:
        rc, out, _ = self.run_setup("--check-only")
        self.assertEqual(rc, 0)
        self.assertIn("base branch: main", out)
        self.assertFalse(self.target.exists())


if __name__ == "__main__":
    unittest.main()
