## Running in a repository that has a ledger

The interactive procedure (stop at the phase 1 table and wait for approval, no push and no PR)
does not change. On top of it, leave the reconcile, measurements and run record below, so that
every run shows up in the trend table on the same yardstick. `ledger.py` is short for
`python3 .maintenance/dedupe/ledger.py`.

1. **Reconcile on the work branch**: cut a work branch from the latest base branch
   (`baseBranch` in `config.json`; use this branch for step 1 of phase 2), and before changing
   anything run `ledger.py preflight`. Items whose `pr-open` row reached the base become `done`,
   and the run record starts. If the ledger was rewritten (`ledgerChanged`), include that change
   in the commit of step 6
   - It is refused once the ledger has changed on the work branch. Reconcile treats `pr-open`
     items in this ledger as having reached the base, so unmerged items would be mistaken for
     adopted ones
   - Use an attached work branch. Verify the local base is up to date. If absent,
     the script uses the origin tracking ref. It does not fetch. Another active run
     in this checkout blocks a new start. See recovery below.
   - `scan.fullDue` and `scan.reasons` are advice. Default to a full scan. On 2026-12-05 a second
     full scan found eight items outside the 39 changed files and their directories.
     For an explicit diff request use `scan.changedFilesPath` only when `scan.since` is
     available. Otherwise ask for a comparison base or report the missing history.
   - On failure stop writes and explain the gap. A read-only inventory can still help,
     but implementing without known decisions can repeat rejected work.
2. **Measure** with `ledger.py measure --label before` instead of phase 0. Add
   `--changed-since <scan.since>` for a diff on both measurements. Use returned seeds
   inside scope. A detector pair is left out of the seeds only when a live record was tied to it
   when it was made. A unique file pair and fragment may move. Repeated matches require
   exact recorded endpoints. Review ambiguous pairs and any third site. Adopted items
   never suppress a pair. A resurfacing legacy seed is not proof of recurrence.
3. **Review history** with `ledger.py list --format compact`. Give agents known records.
   Suppress identical declined or withdrawn candidates and active K decisions. Reuse open
   IDs and keep pending decisions separate. Revisit stale items and expired decisions.
   Renew the latter with `set <K-ID> --status active` only after rechecking the grounds.
   A third use or changed contract warrants revisiting an earlier two-site exclusion.
   Inspect past adoptions when their callers or target change. On full scans sample past
   adoptions, especially high-risk ones. Report coverage. A `done` item is history.
   During inventory only plan the following writes. Wait for the user's response to
   the table before recording them. For a verified recurrence use a fresh `add --recurrence-of <D-ID>` with the usual fields.
   For a checked adoption use `set <D-ID> --review maintained|retired --reason "<evidence>"`
   (retired means the underlying feature was removed). Leave unchecked cases unknown.
   Never infer success from missing files, silence or a detector count.
   For an existing live D or K record with missing or outdated evidence, verify all
   current pair endpoints against the original decision. After the human response,
   use `ledger.py rebind <ID> --locations "path:line,path:line" --reason "<evidence>"`.
   Supply all matching endpoints from this run's before measurement in the original
   files. This replaces the binding, preserves the verdict and archives the old evidence.
   Never rebind a new occurrence just to lower the count.
4. **Add to the ledger**: after presenting the inventory table, add only items not yet in the
   ledger with `ledger.py add --title ... --lens <1-5> --priority ... --locations "path:line,path:line"
   --plan ... --impact ...`. Include the rule and evidence. Add `--status needs-decision --reason ...`
   for work that needs a decision beyond this table (architecture, a public contract, uncertain
   equivalence). Record each "decided not to consolidate" item at the end of the
   table one by one with `ledger.py keep --title ... --locations "path:line,path:line"
   --reason "<why not to consolidate>"` (to overturn a decision, use
   `ledger.py set <K-ID> --status expired --reason "<why it was overturned>"`). Do not record
   locations you have not checked. Recording decisions to lower a metric invalidates it.
   Add findings other than duplication (suspected bugs etc.) with `ledger.py add-finding`.
   Mark an item the human explicitly declined in the table with
   `ledger.py set <ID> --status declined --reason "<the human's reason>"`. Items that were
   merely not chosen stay `open`: nothing implements them until someone approves them

5. **Record the implementation**: record approved and implemented items with
   `ledger.py set <ID> --status pr-open --commit <SHA> --target "path#symbol"
   --sites-before <locations before consolidation> --sites-after <locations after consolidation>`.
   `--branch` is the branch that carries the ledger row to the base and defaults to the current
   one. Use the actual implementation commit on this branch after the base. A ledger-only
   change cannot serve as evidence. Only reconciliation makes the item `done`.
   Apply the phase 1 counting convention to the actual diff. Record an unresolved failed
   implementation with `set <ID> --status needs-decision --reason "<failure>"`.
   When you implement a `needs-decision` (awaiting a human decision) item that was approved in
   the table, add `--reason "approved by a human in the table: <what was decided>"` to the same
   `set` (it is refused without it. Do not route it through `open`: that would leave no record
   of the approval).
   Mark an open item that you dropped in the check before implementation, after approval, because
   there turned out to be no grounds for consolidation, with
   `ledger.py set <ID> --status withdrawn --reason "<the failed point and the grounds>"`. Use
   `declined` only when a human declined it. The cumulative declined count in the trend table is
   read as "a signal to review the exclusions", so mixing in items you dropped
   after your own check would give a false signal
   After implementing, run `ledger.py measure --label after`. For a run that scanned the whole
   repository, run `ledger.py set-scan --mode full --commit <base.sha returned by preflight>`; for
   a run that scanned only the diff, run it the same way with `--mode incremental` (so the next
   run does not repeat an inventory of the same range). A run narrowed to a directory or
   similar scope does not advance the scan cursor. For incomplete coverage use `scoped`
   and report gaps. Never mark a partial inventory as a full scan.
6. **Record the run and commit**: `ledger.py record-run --gates <value>
   --agents <number of scan agents> --reverted <number of reverted items> --notes "<note>"`.
   Use `unverified` when checks did not run. Otherwise `--gates` is `pass` when everything passed, `baseline-same` when there are failures but the
   same as the baseline, and `fail` when new failures remain. The scan range is recorded from
   the `set-scan` in step 5. For a run where you did not run `set-scan`, add
   `--scan-mode scoped` (the scope was narrowed) or `--scan-mode none` (nothing was scanned and
   only the remaining items were implemented) (it is refused without one, so that the "Scan"
   column of the trend table can tell these apart from full-scan runs). `record-run` closes the
   run, so run it last. Put the updates of
   `ledger.json` and `runs.jsonl` into one commit at the end, and attach the
   `ledger.py render trend` table to the completion report. Commit even when no item was
   approved (the added items and the record remain)

Because the ledger line travels with the code, the next reconcile determines adoption by the
`pr-open` line reaching the base branch, regardless of the merge method (merge commit, squash or
local merge). If the work branch is not merged, the record does not reach the base either.

### Recovering a run

Use `ledger.py preflight --continue` on the same branch to reuse an open run. No time limit
applies. The Git directory holds local state. If you override it, give `DEDUPE_STATE_DIR`
a private absolute path outside the checkout. Ledger edits carry a temporary `pendingRun`
checkpoint. Transfer those edits with the branch to recover the same run ID, scan mode
and reconciliation after a clone. Missing measurements remain unknown. Do not reconstruct
a before measurement from changed code. A missing checkpoint and lost local state cannot
identify a run. Stop and recover the original edits. Never recreate missing data with setup.

Only use `preflight --restart` on a clean branch after confirming unfinished local state
can be discarded. It cannot adopt or resume pending edits. Commit both data files after
`record-run` clears the checkpoint. Never merge a pending checkpoint.

### When a reviewer rejects part of the work

The ledger row and the code must leave the branch together.

- **Before the merge**: revert that item's commit on the branch, then
  `ledger.py set <ID> --status declined --reason "<the reviewer's reason>"` (or `--status open`
  when it is only postponed), and commit the ledger with the revert
- **After the merge**, when the row became `done` without its code: on a new work branch, after
  `ledger.py preflight`, run `ledger.py set <ID> --status open --reason "<what happened>"`. The
  site counts leave the totals and the earlier adoption stays in the item's `reopened` history.
  Follow with `--status declined --reason ...` when the reviewer turned the item down.
  A linked recurrence blocks reopening. If the link itself was a mistake, first run
  `ledger.py unlink-recurrence <child-ID> --reason "<evidence>"`. A rejection alone
  does not invalidate the link.
- A copy that came back after a real adoption is not this case: record it as a new item with
  `add --recurrence-of <D-ID>`

### Reading the trend table

`ledger.py render trend` shows past work and what is known about it now; say so when you report it.

- **Sites reduced, cumulative** adds up adoptions. A copy that came back does not lower it
- **Adoptions not reviewed** is how many adoptions nobody looked at again (`set --review`).
  Unknown, not success
- **Recurrences** is how many items record a returning copy of an earlier adoption
- **Undecided clones** counts detector pairs with no live record. A `†` marks a row counted
  under an earlier matching rule; do not compare it with unmarked rows
