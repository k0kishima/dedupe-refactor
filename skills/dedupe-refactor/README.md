# Using dedupe-refactor

A guide for people. The procedure that agents follow is defined in [SKILL.md](SKILL.md), and the
ledger's format and commands are defined in the docstring of `scripts/dedupe_ledger.py`. They are
not repeated here.

## What it is for

Start with a read-only inventory, choose an item, then review the resulting local commit.
The skill focuses on rules that must change together. A run can miss useful candidates,
and a rejected abstraction can be as valuable as a successful one.

Every run is started by a person and stops for approval. There is no unattended mode (see
[the design notes](../../docs/design.md) for why it was removed).

## Before you start

- A one-off scan needs no ledger. Ask for a read-only audit to avoid writing
  reconciliation results in a repository that already has one.
- For repeated work deploy the copies on a work branch with `scripts/ledger_setup.py`,
  confirm `baseBranch` and the exclusions, and get review.
- Preview upgrades with `ledger_setup.py --update --check-only`. Compare local edits
  with the new files. Only after reviewing and saving local customizations, preview with
  `--force` too and remove `--check-only` to replace the copies. Compare the four data and
  settings files byte for byte and run `ledger.py validate`. Older rows are preserved.
  Use matching scripts and procedures together.

### Upgrading a deployment that had unattended runs

1. Stop the scheduled run first, wherever it is registered. This skill never registered or
   removed it for you, and the commands its prompt calls no longer exist
2. Merge or close the open nightly PRs. A ledger in a closed PR is no longer read back: record a
   rejection yourself with `ledger.py set <ID> --status declined --reason "<why>"`
3. Run `ledger_setup.py --update` on a work branch. It replaces the copies and removes
   `runbook.md` (an edited one is kept unless `--force` is given)
4. `config.json` is left as it is. The keys `gates`, `caps`, `restricted`, `issues` and
   `branchPrefix` are ignored now and can be deleted
5. The ledger is upgraded to schema 3 the next time a command writes it. `reconciledPrs` and
   `declinedStreak` are dropped, and `attempts` on old items is kept but unused. Items stay as
   they are: an `open` item is no longer implemented by anything until someone approves it
6. The two issue labels are no longer read. Keep or delete them as you like

## Where you approve

- **The inventory table**: the run stops at the table, and you choose which items may be
  implemented. Items you do not choose stay `open` and nothing implements them
- **The contents of `config.json`** (at setup): the base branch and the exclusions
- **Review of the deployment commit**: the copies and the settings go into the base branch through
  review, not directly
- **Review of the work branch**: nothing is pushed and no PR is created unless you ask. The ledger
  row of an item travels with its code, so merging the branch is what makes it adopted
- **`needs-decision` items**: things that need a decision beyond the table because they would
  change behavior, touch a public contract, or could not be shown equivalent. If such an item
  appears in a later table, explicit approval allows a recheck. Only behavior-preserving work
  proceeds
- **Decisions not to consolidate**: listed at the end of the inventory table. They stay in the
  ledger as `K-0001` and so on, and later scans do not raise the same candidates. Overturn one you
  disagree with using
  `python3 .maintenance/dedupe/ledger.py set <K-ID> --status expired --reason "<reason>"`.
  A decision expires by itself when the files at its locations are substantially rewritten, and the
  next scan reviews it

## What is left behind, and where

Only the commits on the work branch. In a repository that has a ledger, the last commit contains
the ledger update and the run record (one line in `runs.jsonl`). The record reaches the base branch
only when you merge the work branch. The files in `.maintenance/dedupe/`:

| File | Contents |
| --- | --- |
| `ledger.json` | Items (duplication), findings and their statuses, decisions not to consolidate, and the scan record |
| `runs.jsonl` | One line of figures per run (the source of the trend table) |
| `config.json` / `jscpd.json` | Settings. Not overwritten after deployment |
| `ledger.py` / `procedure.md` / `README.md` / `LICENSE` | Copies from <https://github.com/k0kishima/dedupe-refactor>. Replaced on update, so do not edit them in the target repository |
| `vendor.json` | Where the copies came from: source URL, version, commit, date, license, and the SHA-256 of each copy |

Between `preflight` and `record-run` the script keeps the state of the run in the Git directory of
the checkout (`dedupe-run.json`; each worktree has its own). It is not committed and has no time
limit, so a run can wait for your approval as long as it takes. If it is lost, for example because
you continue on another machine, `ledger.py preflight --continue` reopens the run on the same branch.

## Having approved work done on a schedule

The skill does not schedule anything, and it does not need to. Keep the approval with a person and
let whatever scheduled agent you already run do the work:

1. Take an item you approve from the ledger and print an issue body for it:
   `python3 .maintenance/dedupe/ledger.py render issue <ID>`
2. File the issue and mark it the way your scheduled agent expects (a label, an assignee)
3. The agent sends code and tests only, with the same evidence as an outside contributor.
   Keep all ledger changes with the maintainer so the two parties cannot record it twice
4. After merging, record it as in "Receiving outside contributions" below

The difference from an unattended mode is the order: the decision is made before the change, by a
person, and the ledger records that decision instead of a guess.

## Receiving outside contributions

People who cannot push to the repository can contribute deduplications too. The rules are the same
as in the `README.md` placed in `.maintenance/dedupe/`:

- An outside PR contains code only. It does not change any file in `.maintenance/dedupe/`
- The PR description states the item's ID (or that it is not in the ledger) and the number of
  independent implementations before and after consolidation (including the shared definition),
  the target file and symbol, why the sites must change together, and checks with results
- Look for small, tested low-priority items with an existing helper and no external services.
  Check open PRs first. Suggest a new candidate if the list is empty. High and medium items are
  the likeliest to be in progress already. Low priority says nothing about difficulty

  ```sh
  python3 .maintenance/dedupe/ledger.py list --kind items --status open --priority low --format table
  ```

The ledger is left to the maintainers for two reasons. Everyone would be rewriting the same sequence
of IDs and the ends of the same arrays, so the contributor would be left to resolve the conflicts.
And the ledger is the record of what the maintainers decided, so the people who merge write it.

**After merging an outside PR**, record it on a work branch cut from the latest base branch:

1. `python3 .maintenance/dedupe/ledger.py preflight`
2. If the item is not in the ledger, add it first with `ledger.py add`. Then run
   `python3 .maintenance/dedupe/ledger.py set <ID> --status pr-open --outside-pr <number> --commit <SHA> --target "path#symbol" --sites-before N --sites-after M`.
   Supply the merged commit reachable on base, including the new SHA after squash.
   For a held item include `--reason "<what the maintainer approved>"`. The PR number alone
   cannot explain the decision. Verify that the change preserves behavior.
   `--branch` names the branch that carries this ledger row to the base and defaults to the
   work branch you are on; it is not the contributor's branch.
   Check the diff and counts yourself. A former source can have disappeared. This
   operation accepts a stale item too. For a recurrence create a new item linked with
   `add --recurrence-of <old-ID>`. Preserve the original adoption
3. `python3 .maintenance/dedupe/ledger.py record-run --gates pass --scan-mode none`
   (use `pass` only for green checks, `baseline-same` for verified existing failures,
   `unverified` if checks did not run, and `fail` if new failures remain)
4. Commit `ledger.json` and `runs.jsonl` and merge the branch. Once the line has reached the base
   branch, the next run counts the item as adopted

When `--outside-pr` is refused, the message says which condition failed: no `preflight` on this
branch, running on the base branch, a `--commit` that is not a SHA, or a commit that was not on the
base when `preflight` ran (update the base, cut a new work branch and run `preflight` again).

**When you turn a contribution down**, record it only if you are rejecting the idea itself:
`python3 .maintenance/dedupe/ledger.py set <ID> --status declined --reason "<reason>"`, committed and
merged in the same way. The item is not proposed again after that. If only that implementation was
not good enough, leave the item `open`.

## Correcting the ledger

The ledger row and the code are meant to land together. When they do not:

- **A reviewer asks to drop one item from a PR.** Revert that item's commit on the branch and, in
  the same branch, run `ledger.py set <ID> --status declined --reason "<why>"` (or
  `--status open` if it is only postponed). The row then never reaches the base as adopted
- **The row already reached the base and became `done`, but the code did not.** On a new work
  branch, after `preflight`, run `ledger.py set <ID> --status open --reason "<what happened>"`.
  Its site counts leave the totals, and the earlier adoption is kept in the item's `reopened`
  history. It is refused when a recurrence item already points at it; work on that item instead
- **A copy came back after a real adoption.** That is a recurrence, not a correction: add a new
  item with `add --recurrence-of <old-ID>` and leave the old one as history

## Reading the results

Use `python3 .maintenance/dedupe/ledger.py render trend` for a short history. Read the
individual JSON lines for detail. Every new preflight uses a unique run ID. Dates in the
table may repeat. Legacy date-only IDs may inflate same-day discoveries. Audit additions
by comparing item IDs at the run base and the ledger commit before drawing conclusions.

- **Sites reduced, cumulative** sums before minus after over adopted items. It is past work,
  not the duplication that remains: reintroducing a copy does not lower it. Count independent
  owners of one rule. Include an existing shared target in both counts, a new definition only
  after. Ignore calls and imports. Legacy zero-after counts remain readable. Counts are reported
  by the implementer, so check the diff. Missing values contribute zero. Adoption appears on
  the next reconciliation.
- **Adoptions not reviewed** and **Recurrences** qualify that total. The first is the number of
  adopted items nobody has looked at again; they are unknown, not successes. Record a look with
  `set <ID> --review maintained --reason "..."`, or `retired` if the feature is gone. The second
  is the number of items recorded as a returning copy of an earlier adoption.
  `outcomes` in each run row has the breakdown by priority and lens.
- **Progress** includes the open backlog by priority, human declines and agent withdrawals.
  Compare discoveries only within equivalent scopes. A drained backlog can coexist with
  undiscovered duplication. Use `migrate --withdrawn <IDs>` only for verified old
  misclassifications. Historical run rows are immutable.
- **Detector evidence** covers text clones. A detector pair is tied to a record by its two
  files and a digest of the duplicated fragment (`cloneMatching: fragment-paths-v2`); line
  numbers are not part of it, so edits elsewhere in a file do not undo a decision. Legacy records
  without evidence can surface again. A done item cannot suppress a recurrence. Rows counted
  under the earlier rule are marked `†` in the trend table; compare undecided counts only between
  rows with the same rule and tool configuration. No seed list establishes absence of duplication.
- **Cost** varies with scope and agent support. Duration is not recorded, because it would mostly
  measure the wait for approval. Record actual token use externally when available.
