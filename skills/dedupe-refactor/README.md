# Using dedupe-refactor

A guide for people. The procedures that agents follow are defined in [SKILL.md](SKILL.md) (manual
runs and setup) and [nightly.md](nightly.md) (unattended runs), and the ledger's format and
commands are defined in the docstring of `scripts/dedupe_ledger.py`. They are not repeated here.

## What it is for

It takes inventory of duplication across a whole codebase, presents a prioritized table, and then
fixes only what you approved, on a branch, one commit per item. It is not for reviewing diffs.

You can run it once interactively, or place a ledger in the target repository and run it unattended
every night. The unattended loop is meant to shrink the backlog night by night and to stop by
itself once the backlog no longer shrinks.

## Before you start

- Manual runs: nothing to prepare. If jscpd is available (fetched with `npx`), it is used to look
  for candidates; without it the skill still works. In a repository that has `.maintenance/dedupe/`,
  a manual run leaves the same records in the ledger as an unattended run
- Unattended runs: deploy `.maintenance/dedupe/` to the target repository. For example, ask:

  ```text
  I want to run deduplication on this repository every night
  ```

  The agent places the copies with the setup script and goes through `config.json` with you.
  You need an environment where scheduled runs can be registered (such as scheduled cloud runs),
  and the test, lint and type-check commands used as gates must work in the target repository

## Where you approve

- **The inventory table of a manual run**: the run stops at the table, and you choose which items
  may be implemented
- **The contents of `config.json`** (at setup): you decide the gates, the exclusions and
  `restricted` (places that must not be fixed automatically). This is what determines what an
  unattended run fixes on its own
- **Review of the deployment commit**: the copies and the settings go into the base branch through
  review, not directly
- **Registering the scheduled run**: it changes an external setting, so the agent asks for
  permission before registering it
- **The draft PR every morning**: an unattended run treats high and medium priority as approved,
  implements them, and goes as far as creating a draft PR. You decide whether to merge or close it
- **`needs-decision` items and issues**: things that were not fixed automatically because they
  would change behavior, touch dependencies or schemas, failed twice, and so on. Closing the issue
  is itself the verdict that goes back into the ledger. If such an item appears in the table of a
  manual run and you approve it there, that run implements it
- **Decisions not to consolidate**: listed at the end of the inventory table (for unattended runs,
  under "Decisions not to consolidate recorded in this run" in the PR body). They stay in the ledger
  as `K-0001` and so on, and later scans do not raise the same candidates. Overturn one you disagree
  with using
  `python3 .maintenance/dedupe/ledger.py set <K-ID> --status expired --reason "<reason>"`.
  A decision expires by itself when the files at its locations are substantially rewritten, and the
  next scan reviews it

## What is left behind, and where

- Manual runs: only the commits on the work branch. Nothing is pushed and no PR is created. In a
  repository that has a ledger, the last commit contains the ledger update and the run record (one
  line in `runs.jsonl`). The record reaches the base branch only when you merge the work branch
- Unattended runs: the following stay in `.maintenance/dedupe/` of the target repository, under Git

  | File | Contents |
  | --- | --- |
  | `ledger.json` | Items (duplication), findings and their statuses, decisions not to consolidate, and the scan record |
  | `runs.jsonl` | One line of figures per run (the source of the trend table) |
  | `config.json` / `jscpd.json` | Settings. Not overwritten after deployment |
  | `ledger.py` / `procedure.md` / `runbook.md` / `README.md` / `LICENSE` | Copies from <https://github.com/k0kishima/dedupe-refactor>. Replaced on update, so do not edit them in the target repository |
  | `vendor.json` | Where the copies came from: source URL, version, commit, date, license, and the SHA-256 of each copy |

  Besides these, each night leaves a work branch (`claude/nightly-dedupe-<date>`) and a draft PR,
  and issues if the settings enable them

## Receiving outside contributions

People who cannot push to the repository can contribute deduplications too. The rules are the same
as in the `README.md` placed in `.maintenance/dedupe/`:

- An outside PR contains code only. It does not change any file in `.maintenance/dedupe/`
- The PR description states the item's ID (or that it is not in the ledger) and the number of
  locations before and after consolidation
- The way in is `open` items with low priority, which unattended runs never implement. High and
  medium items may be implemented by the next unattended run first

  ```sh
  python3 .maintenance/dedupe/ledger.py list --kind items --status open --priority low --format table
  ```

The ledger is left to the maintainers for two reasons. Everyone would be rewriting the same sequence
of IDs and the ends of the same arrays, so the contributor would be left to resolve the conflicts.
And unattended runs read the plans in the ledger and implement them, so only people whose changes
are already trusted should write there.

**After merging an outside PR**, record it on a work branch cut from the latest base branch:

1. `python3 .maintenance/dedupe/ledger.py preflight --manual`
2. If the item is not in the ledger, add it first with `ledger.py add`. Then run
   `python3 .maintenance/dedupe/ledger.py set <ID> --status pr-open --commit <SHA> --branch <branch> --sites-before N --sites-after M --reason "outside PR #N"`.
   Check the numbers of locations in the PR description against the code
3. `python3 .maintenance/dedupe/ledger.py record-run --mode manual --gates pass --scan-mode none`
   (`pass` means the gates passed on the merged code)
4. Commit `ledger.json` and `runs.jsonl` and merge the branch. Once the line has reached the base
   branch, the next run counts the item as adopted

**When you turn a contribution down**, record it only if you are rejecting the idea itself:
`python3 .maintenance/dedupe/ledger.py set <ID> --status declined --reason "<reason>"`, committed and
merged in the same way. The item is not proposed again after that. If only that implementation was
not good enough, leave the item `open`. Neither case adds to the count of consecutive declines that
suspends the loop, because that count is about the direction of the nightly proposals.

**PRs from forks are not reconciled.** Anyone can choose a branch name, so a fork PR whose branch
name matches the nightly prefix (`branchPrefix` in `config.json`) neither blocks nor suspends the
loop, and nothing in it is imported into the ledger. Open ones are only listed as `ignoredPrs` in
the output of `preflight`, and the unattended run mentions them in its final report.

## Reading the results

- **Judge the effect by "Sites reduced by consolidation (adopted)"**. It is a column of the trend
  table in the final report of an unattended run (`ledger.py render trend` prints it too): the
  running total, over adopted items, of the difference in the number of locations before and after
  consolidation (2 for 3 → 1). Resolutions that jscpd cannot see, such as reimplementations of the
  same rule or duplicated calling conventions, add up here too. An item counts once it is adopted
  (merged), so it does not appear in the row of the run that implemented it; the number goes up from
  the row of the next run that confirms the adoption
- **The backlog (high + medium priority) is what remains of the candidates the scans found**. If it
  is going down, the loop is making progress. It is not the amount of duplication left in the code
  (duplication the scans have not found is not counted). Read it together with the adopted and
  declined totals
  - The declined total counts only what a human turned down (closed a nightly PR, closed an issue as
    not planned, or rejected in the table). Many declines are a signal to review the exclusions or
    `restricted`
  - The withdrawn total is the number the agent dropped after approval or in the check before
    implementation because there were "no grounds for consolidation". Many of them are a signal that
    the check before listing items in the table is too shallow
  - If an old ledger recorded withdrawals as declines, reassign those items by running
    `python3 .maintenance/dedupe/ledger.py migrate --withdrawn <ID,...>` on a work branch. The rows
    of the trend table hold the values at the time they were recorded and are not rewritten later,
    so rows from before the reassignment still count the withdrawals as declines
  - Rows whose mode is `manual` are manual runs. Their duration is not recorded because it includes
    waiting for approval
- **The "Scan" column is the range that run looked at**. `full` is the whole repository,
  `incremental` the diff since the previous scan, `scoped` a specified directory or similar, and
  `none` a run that implemented remaining items without scanning. The number of newly found items
  varies greatly with the range, so do not compare runs that looked at everything with the others.
  `-` marks rows from before this column was recorded
- **`blocked` night after night** means the previous nightly PR is waiting for review. Merge or close
  it, and the loop runs again from the next night
- **`suspended`** means two nightly PRs in a row were declined and the loop stopped. Check the
  reasons and revise the settings, then run `python3 .maintenance/dedupe/ledger.py resume` on a work
  branch and merge that commit to start it again
- **How to decline**: close the nightly PR without merging it, or close the issue as not planned.
  Items of a PR whose ledger did not reach the base are recorded as declined and are not proposed
  again. Adoption is determined by the ledger reaching the base branch, even when you merged
  locally, so the state shown on the PR does not matter
- **The jscpd figures (clones and duplicated lines) are a secondary metric**. The settings are pinned
  so that nights can be compared, but jscpd sees only copy-paste duplication (lens 1). Resolving
  reimplementations of the same rule, types that grew in parallel and so on (lenses 2–5) does not
  show in the figures. It is not a failure if they do not move
- **Undecided clones** are the jscpd pairs covered by neither an item nor a decision not to
  consolidate in the ledger. Clones you chose to keep on purpose (route boilerplate, expected values
  in tests, and so on) stay in the ledger as decisions, so an increase in this number is a signal
  that a new copy came in. Pairs are matched by file, so a new copy between two files that were
  already judged does not show in the number
- **In a public repository, issues become public events under the owner's name**. To avoid that, set
  `issues.mode` in `config.json` to `off`
- `noop` means there is no backlog and nothing to scan. You do not need to do anything
