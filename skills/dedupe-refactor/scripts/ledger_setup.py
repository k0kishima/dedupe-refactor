#!/usr/bin/env python3
"""ledger_setup.py - put the dedupe ledger and its tools into a target repository.

Run it at the root of the target repository (`--repo PATH` points elsewhere):

    python3 <skill-dir>/scripts/ledger_setup.py --check-only   # only show what was detected
    python3 <skill-dir>/scripts/ledger_setup.py [--base main]
    python3 <skill-dir>/scripts/ledger_setup.py --update [--force]  # replace the generic files only

What it puts there (all inside `.maintenance/dedupe/`, under the repository's Git, so that decisions
travel with the code and are reviewed like it):

  Generic files (copied from the skill; `--update` replaces them)
    ledger.py     <- scripts/dedupe_ledger.py
    procedure.md  <- SKILL.md body with the ledger procedure included
    README.md     <- templates/deployed-readme.md
    LICENSE       <- LICENSE
    vendor.json   where the copies came from: public URL, version, commit, date, license, and the
                  SHA-256 of the generic files
  Repository-specific files (created only when missing, never overwritten)
    config.json   templates/config.json with the base branch filled in
    jscpd.json    templates/jscpd.json
    ledger.json   an empty ledger
    runs.jsonl    empty

Why the procedure and the script are copied: someone who has the repository but not the skill (an
outside contributor, an agent in a fresh clone) can still read the criteria and record a decision,
and every run in the repository uses the same version of both. A copy can be reviewed in a PR.
`--update` refuses to overwrite a generic file whose SHA-256 differs from vendor.json (edited by
hand; `--force` overwrites), so that local edits are not lost silently.

`--update` also removes generic files that an earlier version deployed and this one no longer ships
(`runbook.md`, the procedure for unattended runs, removed on 2026-12-28). Leaving it would keep
instructions for commands that no longer exist next to the ledger. The same rule applies: an edited
copy is kept unless `--force` is given. The name was `nightly_setup.py` until then.

Why vendor.json has a public URL, a version, a commit and a license (schema 2): whoever finds the
copies must be able to trace them, and a name or commit of a private repository leads nowhere from
outside. The version is read from the VERSION file, not from a Git tag, because a skill installed from
a zip or through a symlink may have no tags to read. `commit` is null outside a Git checkout.
`--update` also accepts a schema 1 vendor.json, which records only the first three files.

Why LICENSE is copied: MIT requires the copyright and permission notice to accompany copies. The target
may be under another license (an AGPL repository can hold MIT files), so the notice travels with the
files and vendor.json lists exactly which files it covers.

Why README.md is a generic file: a guide that each repository has to write itself does not get written.
GitHub shows a directory's README.md below its file list, so it is the first thing read by someone who
opens `.maintenance/dedupe/`.

Why jscpd.json is pinned: jscpd is a secondary measure that sees only textual duplication (lens 1), and
only absolute counts are recorded; no duplication ratio or threshold is used. The settings and the
version (`measure` in config.json) live in the repository so that figures from different runs can be
compared. They could not be if the settings changed from run to run.

If `.prettierignore` or `.eslintignore` exists, a `.maintenance/` line is added to it, because the JSON
this script writes may not match the formatter's style and would fail the repository's lint. Missing
ignore files are not created.

Running it again changes neither content nor mtime (a file with the same content is not written).

What it does not do (shown at the end as the remaining steps): commit or push.
"""

from __future__ import annotations

import argparse
import copy
import datetime
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys

# Recorded in vendor.json so that a copy can be traced from the repository that holds it
SOURCE_URL = "https://github.com/k0kishima/dedupe-refactor"
VENDOR_SCHEMA = 2
VENDOR_LICENSE = "MIT"
DEFAULT_SKILL_DIR = Path(__file__).resolve().parent.parent
TARGET_REL = Path(".maintenance/dedupe")
# Name in the target -> source in the skill. The order is that of the output and of vendor.json.
GENERIC_SOURCES = {
    "ledger.py": "scripts/dedupe_ledger.py",
    "procedure.md": "SKILL.md",
    "README.md": "templates/deployed-readme.md",
    "LICENSE": "LICENSE",
}
# Generic files earlier versions deployed and this one does not ship. --update removes them
RETIRED_GENERIC = ("runbook.md",)
VENDOR_FILE = "vendor.json"
VERSION_FILE = "VERSION"
# Shown whenever generic files are not overwritten. A translation is the likeliest legitimate edit, and
# --force would replace it with the English original
REFUSAL_HINT = (
    "nothing was overwritten. A translated copy also counts as edited: "
    "check the differences first, then rerun with --force to overwrite"
)
IGNORE_FILES = [".prettierignore", ".eslintignore"]
IGNORE_LINE = ".maintenance/"
# Spellings that count as already ignoring `.maintenance/`
IGNORE_EQUIVALENTS = {
    ".maintenance",
    ".maintenance/",
    "/.maintenance",
    "/.maintenance/",
    ".maintenance/**",
    "/.maintenance/**",
}
# Same shape as dedupe_ledger.empty_ledger() (a test checks that they match). This script imports no
# sibling file so that it runs standalone, hence the copy
EMPTY_LEDGER = {
    "schema": 3,
    "kind": "dedupe",
    "nextId": 1,
    "nextFindingId": 1,
    "nextKeptId": 1,
    "scan": {"lastFullScanAt": None, "lastFullScanCommit": None, "lastScanCommit": None},
    "items": [],
    "findings": [],
    "kept": [],
}


def note(kind: str, msg: str) -> None:
    print(f"  [{kind}] {msg}")


def dump_json(data) -> str:
    return json.dumps(data, indent=2, ensure_ascii=False) + "\n"


def sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def git(cwd: Path, *args: str) -> str | None:
    try:
        r = subprocess.run(["git", "-C", str(cwd), *args], capture_output=True, text=True)
    except OSError:
        return None
    return r.stdout.strip() if r.returncode == 0 else None


def strip_frontmatter(text: str) -> str:
    """Drop only the leading `---` line through the next `---` line. Rules (`---`) in the body stay."""
    lines = text.splitlines(keepends=True)
    if not lines or lines[0].rstrip("\r\n") != "---":
        return text
    for i in range(1, len(lines)):
        if lines[i].rstrip("\r\n") == "---":
            rest = lines[i + 1 :]
            while rest and not rest[0].strip():
                rest = rest[1:]
            return "".join(rest)
    return text


def generic_contents(skill_dir: Path) -> dict[str, str]:
    out = {}
    missing = []
    for name, src in GENERIC_SOURCES.items():
        p = skill_dir / src
        if not p.is_file():
            missing.append(str(p))
            continue
        text = p.read_text(encoding="utf-8")
        if name == "procedure.md":
            text = strip_frontmatter(text)
            # The installed skill loads details on demand. A deployed checkout has
            # no skill directory, so keep the same instructions in one local file.
            link = "[ledger procedure](references/ledger.md)"
            if link in text:
                reference = skill_dir / "references/ledger.md"
                if not reference.is_file():
                    raise SystemExit(f"missing ledger procedure: {reference}")
                text = text.replace(link, "ledger procedure below")
                text = text.rstrip() + "\n\n" + reference.read_text(encoding="utf-8")
        out[name] = text
    if missing:
        raise SystemExit(f"skill files not found: {missing}")
    return out


def write_if_changed(dst: Path, content: str) -> bool:
    """Do not write when the content is the same (keeps the mtime). Return True when written."""
    if dst.is_file() and dst.read_bytes() == content.encode("utf-8"):
        note("same", str(dst))
        return False
    dst.parent.mkdir(parents=True, exist_ok=True)
    dst.write_bytes(content.encode("utf-8"))
    note("write", str(dst))
    return True


def create_if_missing(dst: Path, content: str) -> None:
    if dst.exists():
        note("keep", f"{dst} exists (left as it is)")
        return
    dst.parent.mkdir(parents=True, exist_ok=True)
    dst.write_bytes(content.encode("utf-8"))
    note("write", str(dst))


def read_json(p: Path):
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def detect_base_branch(root: Path) -> str | None:
    ref = git(root, "symbolic-ref", "--short", "refs/remotes/origin/HEAD")
    if ref and "/" in ref:
        return ref.split("/", 1)[1]
    # Setup normally runs on a topic branch. Never assume that branch is the merge target.
    current = git(root, "branch", "--show-current")
    candidates = [
        name
        for name in ("main", "master")
        if current == name or git(root, "rev-parse", "--verify", f"refs/heads/{name}")
    ]
    return candidates[0] if len(candidates) == 1 else None


def ignore_status(root: Path) -> dict[str, bool | None]:
    """File name -> whether it ignores `.maintenance/` (None when the file does not exist)."""
    out: dict[str, bool | None] = {}
    for name in IGNORE_FILES:
        p = root / name
        if not p.is_file():
            out[name] = None
            continue
        lines = {ln.strip() for ln in p.read_text(encoding="utf-8").splitlines()}
        out[name] = bool(lines & IGNORE_EQUIVALENTS)
    return out


def run_checks(root: Path, is_git: bool, base: str | None) -> str | None:
    print("== checks")
    note(
        "ok" if is_git else "ng",
        f"Git repository: {root}" if is_git else f"not a Git repository: {root}",
    )
    base = base or (detect_base_branch(root) if is_git else None)
    note("ok" if base else "warn", f"base branch: {base or 'unknown (supply --base)'}")
    for tool in ["python3", "npx"]:
        note(
            "ok" if shutil.which(tool) else "warn",
            f"{tool}: {'found' if shutil.which(tool) else 'not found'}",
        )
    deployed = (root / TARGET_REL / VENDOR_FILE).is_file()
    note(
        "info",
        f"{TARGET_REL}: {'already deployed (use --update for the generic files)' if deployed else 'not deployed yet'}",
    )
    for name, has in ignore_status(root).items():
        if has is None:
            note("info", f"{name}: absent (not created)")
        elif has:
            note("ok", f"{name}: already ignores {IGNORE_LINE}")
        else:
            note("info", f"{name}: will get a {IGNORE_LINE} line")
    return base


def render_config(skill_dir: Path, base: str | None) -> str:
    data = read_json(skill_dir / "templates" / "config.json")
    if not isinstance(data, dict):
        raise SystemExit(f"{skill_dir / 'templates' / 'config.json'} is not a JSON object")
    data = copy.deepcopy(data)
    data["baseBranch"] = base or "main"
    return dump_json(data)


def skill_version(skill_dir: Path) -> str:
    p = skill_dir / VERSION_FILE
    version = p.read_text(encoding="utf-8").strip() if p.is_file() else ""
    if not version:
        raise SystemExit(f"{p} is missing or empty; the copies could not be traced to a version")
    return version


def vendor_record(skill_dir: Path, contents: dict[str, str]) -> dict:
    """Where the copies come from. Everything needed to trace them without access to this checkout."""
    return {
        "schema": VENDOR_SCHEMA,
        "source": SOURCE_URL,
        "version": skill_version(skill_dir),
        "commit": git(skill_dir, "rev-parse", "HEAD"),
        "date": datetime.date.today().isoformat(),
        "license": VENDOR_LICENSE,
        "files": {name: sha256(text) for name, text in contents.items()},
    }


def write_vendor(target: Path, record: dict) -> None:
    """Do not write when only the date differs (so that running again does not change the mtime)."""
    path = target / VENDOR_FILE
    old = read_json(path)
    if isinstance(old, dict):
        strip = lambda d: {k: v for k, v in d.items() if k != "date"}  # noqa: E731
        if strip(old) == strip(record):
            note("same", str(path))
            return
    write_if_changed(path, dump_json(record))


def add_ignore_lines(root: Path) -> None:
    for name, has in ignore_status(root).items():
        p = root / name
        if has is None:
            note("info", f"{name} absent; not created")
            continue
        if has:
            note("same", f"{p} already ignores {IGNORE_LINE}")
            continue
        text = p.read_text(encoding="utf-8")
        if text and not text.endswith("\n"):
            text += "\n"
        p.write_bytes((text + IGNORE_LINE + "\n").encode("utf-8"))
        note("write", f"{p}: added {IGNORE_LINE}")


def deploy(root: Path, skill_dir: Path, base: str | None, force: bool) -> int:
    target = root / TARGET_REL
    contents = generic_contents(skill_dir)
    record = vendor_record(skill_dir, contents)  # fails before anything is written
    print("== files")
    if (target / VENDOR_FILE).is_file():
        # Already deployed. Replacing generic files is left to --update, which checks for hand edits
        note("keep", f"generic files and {VENDOR_FILE} left as they are (use --update)")
    else:
        conflicts = [
            n
            for n, c in contents.items()
            if (target / n).exists() and (target / n).read_bytes() != c.encode("utf-8")
        ]
        if conflicts and not force:
            print(
                f"error: {conflicts} already exist in {target} without {VENDOR_FILE}; "
                f"{REFUSAL_HINT}",
                file=sys.stderr,
            )
            return 1
        for name, text in contents.items():
            write_if_changed(target / name, text)
        write_vendor(target, record)
    create_if_missing(target / "config.json", render_config(skill_dir, base))
    create_if_missing(
        target / "jscpd.json", (skill_dir / "templates" / "jscpd.json").read_text(encoding="utf-8")
    )
    create_if_missing(target / "ledger.json", dump_json(EMPTY_LEDGER))
    create_if_missing(target / "runs.jsonl", "")
    print("== ignore files")
    add_ignore_lines(root)
    return 0


def edited_files(target: Path, contents: dict[str, str], recorded: dict[str, str]) -> list[str]:
    """Generic files in the target whose current text would be lost by an update.

    A file that matches its recorded SHA-256 is an untouched copy, and one that already equals the new
    version loses nothing. Anything else is refused, including a file the record does not mention: a
    schema 1 record knows only three files, so a README.md found next to it was put there by hand.
    """
    edited = []
    for name, new in contents.items():
        p = target / name
        if not p.is_file():
            continue
        current = p.read_text(encoding="utf-8", errors="replace")
        if current != new and sha256(current) != recorded.get(name):
            edited.append(name)
    return edited


def retired_files(target: Path, recorded: dict[str, str]) -> tuple[list[str], list[str]]:
    """Retired generic files still in the target: (untouched copies, edited or unrecorded ones)."""
    untouched, edited = [], []
    for name in RETIRED_GENERIC:
        p = target / name
        if not p.is_file():
            continue
        current = p.read_text(encoding="utf-8", errors="replace")
        (untouched if sha256(current) == recorded.get(name) else edited).append(name)
    return untouched, edited


def update(root: Path, skill_dir: Path, force: bool, check_only: bool = False) -> int:
    """Replace the generic files and vendor.json, and remove the retired ones.

    Accepts a vendor.json of schema 1 or 2."""
    target = root / TARGET_REL
    vendor = read_json(target / VENDOR_FILE)
    if not isinstance(vendor, dict):
        print(
            f"error: {target / VENDOR_FILE} not found; deploy first (run without --update)",
            file=sys.stderr,
        )
        return 1
    contents = generic_contents(skill_dir)
    record = vendor_record(skill_dir, contents)  # fails before anything is written
    # Shown even when the update is then refused: it matters for deciding whether to use --force
    if vendor.get("source") != SOURCE_URL:
        note(
            "info",
            f"source differs: {vendor.get('source') or 'unknown'} (recorded) -> {SOURCE_URL} (this skill)",
        )
    recorded = vendor.get("files") or {}
    retired, retired_edited = retired_files(target, recorded)
    edited = edited_files(target, contents, recorded) + retired_edited
    if edited and not force:
        print(
            f"error: {edited} in {target} differ from {VENDOR_FILE} or are not recorded in it "
            f"(edited or added by hand?); {REFUSAL_HINT}",
            file=sys.stderr,
        )
        return 1
    if check_only:
        print("== update preview (no writes)")
        for name, text in contents.items():
            path = target / name
            if not path.is_file() or path.read_bytes() != text.encode("utf-8"):
                note("replace" if path.exists() else "create", name)
        for name in retired + retired_edited:
            note("remove", f"{name} (no longer shipped)")
        note("check", "vendor.json will be refreshed if needed")
        return 0
    print("== files")
    for name, text in contents.items():
        write_if_changed(target / name, text)
    for name in retired + retired_edited:
        (target / name).unlink()
        note("remove", f"{target / name} (no longer shipped)")
    write_vendor(target, record)
    print("  config.json, jscpd.json, ledger.json and runs.jsonl left as they are")
    return 0


def print_next_steps(root: Path) -> None:
    cfg = read_json(root / TARGET_REL / "config.json") or {}
    print("== next steps (this script does not commit or push)")
    print(f"""\
  1. Read {TARGET_REL}/config.json: baseBranch and scan.exclude.
  2. Commit {TARGET_REL}/ (and the ignore files if changed) on a branch and land it on {cfg.get("baseBranch", "main")}.
  3. Link {TARGET_REL}/README.md from the repository's CONTRIBUTING or README, so that outside
     contributors find how to take part.""")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    ap.add_argument("--base", help="target base branch for a new deployment")
    ap.add_argument("--repo", help="target repository (default: the current directory)")
    ap.add_argument(
        "--skill-dir", help="dedupe-refactor skill directory (default: the parent of scripts/)"
    )
    ap.add_argument(
        "--gates", help=argparse.SUPPRESS
    )  # accepted and ignored; gates left with unattended runs
    ap.add_argument(
        "--check-only", action="store_true", help="show the checks and exit without writing"
    )
    ap.add_argument(
        "--update", action="store_true", help="replace the generic files and vendor.json only"
    )
    ap.add_argument(
        "--force", action="store_true", help="overwrite generic files edited or added by hand"
    )
    a = ap.parse_args(argv)

    skill_dir = Path(a.skill_dir).resolve() if a.skill_dir else DEFAULT_SKILL_DIR
    start = Path(a.repo or ".").resolve()
    top = git(start, "rev-parse", "--show-toplevel")
    is_git = top is not None
    root = Path(top).resolve() if top else start

    target = root / TARGET_REL
    if (target / VENDOR_FILE).is_file():
        # Re-running setup must never turn a deletion into a plausible empty history.
        for name in ("ledger.json", "runs.jsonl"):
            if not (target / name).is_file():
                print(
                    f"error: restore missing {name} before updating this deployment",
                    file=sys.stderr,
                )
                return 1
    if a.update:
        if not is_git:
            print(f"error: {root} is not a Git repository", file=sys.stderr)
            return 1
        return update(root, skill_dir, a.force, a.check_only)

    base = run_checks(root, is_git, a.base)
    if is_git and not (root / TARGET_REL / "config.json").exists():
        if (
            not base
            or base.startswith("-")
            or git(root, "check-ref-format", "--branch", base) != base
        ):
            print("error: supply a valid target branch with --base", file=sys.stderr)
            return 1
    if a.check_only:
        return 0
    if not is_git:
        print(
            f"error: {root} is not a Git repository (the ledger lives in its history)",
            file=sys.stderr,
        )
        return 1
    rc = deploy(root, skill_dir, base, a.force)
    if rc == 0:
        print_next_steps(root)
    return rc


if __name__ == "__main__":
    if sys.version_info < (3, 9):  # noqa: UP036 - gives a clear message on an older Python
        raise SystemExit("python3 >= 3.9 is required")
    sys.exit(main())
