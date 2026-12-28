# Design history: the ledger, and the unattended runs it no longer has

> **Unattended runs were removed on 2026-12-28.** The sections up to "Reliability and follow-up"
> describe how they were designed and are kept as history; `nightly.md`, the run modes, the
> reconciliation of PRs and issues, the limits and the scheduled prompt they mention no longer
> exist. The reasons are in the last section,
> [Remove unattended runs](#remove-unattended-runs-2026-12-28). The current rules are in the
> [operating guide](../skills/dedupe-refactor/README.md).

This is a record of how dedupe-refactor got its ledger, ledger script and setup script, and of the
unattended procedure it had for a while. For how to use them, see
[skills/dedupe-refactor/README.md](../skills/dedupe-refactor/README.md). The procedure itself
is in `SKILL.md` in the same directory.

The skill was developed in another repository and moved here without its Git history. That history
contains the names of private projects, in commit messages and in old versions of the files.
Checking every blob of every commit would have cost more than the history is worth, so this
repository starts from a single commit, and the reasons live here and in the docstrings of the
scripts. Private projects are described below by size and kind. The dates and numbers are the
measured ones, because they are what the decisions rest on.

## What prompted this

In the early hours of 2026-12-04, dedupe-refactor ran as a scheduled cloud task, once in each of
two repositories. It implemented 8 items in one PR in the first repository and 2 items in one PR in
the second. The results showed that running it every day would not let us say that the code had
improved.

- The jscpd clone counts did not move: 1840 → 1840 and 572 → 572. The duplication that was removed
  was smaller than the detection threshold. The agent also chose the exclusion patterns on the spot
  in each run, so one night could not be compared with another
- The only pass condition was "no new failures in tests, lint and type checks". That confirms that
  nothing broke, not that anything improved
- Nothing was recorded across runs. Every night would start the inventory from zero (100,000 to
  180,000 tokens per lens agent) and propose again the items that had been passed over or declined
- Human decisions did not come back. The PR in the second repository was shown as closed on GitHub,
  but it had in fact been pulled and merged locally, and its commit was an ancestor of main.
  Looking only at the state of the PR gives the wrong answer about adoption
- There was no stopping condition. The runs would keep producing diffs after the duplication had
  dried up
- The manual skill is designed to stop at the inventory table and wait for approval. In an
  unattended scheduled run, that is where progress ends

The goal is an operation in which **the backlog goes down monotonically when it runs every day, and
which stops by itself when the backlog no longer goes down**, and which can be introduced into any
repository by the same procedure. For that, four things were added to dedupe-refactor: a ledger kept
in the repository, a deterministic script that reads and writes it, a procedure for unattended runs,
and a script that sets all of this up in a target repository.

## Where the ledger lives and how adoption is judged

The ledger lives in `.maintenance/dedupe/` of the target repository and is managed with Git. A cloud
environment makes a fresh clone every time, so state that spans runs can only be kept in the
repository or on GitHub. A file works the same way on hosts other than GitHub, and changes to the
ledger can be reviewed in a PR. Using issues as the ledger was rejected because it creates more
public events and is hard to read and write deterministically. Keeping the ledger outside the
repository was rejected because the cloud cannot reach it.

Ledger updates ride in the same PR as the implementation. When an item marked `pr-open` has arrived
in the ledger on the base branch, it is judged to have been adopted. Because the ledger rows are
carried together with the code, a merge commit, a squash and a local merge all give the same
result, and it works without gh. Judging by the state of the PR would mistake a local merge that
shows as closed, like the one above, for a rejection. Judging by commit ancestry fails with squash
merges.

If a PR was closed and its ledger never arrived, its items become `declined` and are not proposed
again. This is the only path that tells the next run about a human rejection. The ledger is read
from `refs/pull/N/head`, so this works even after the branch has been deleted.

## When it runs and how far it goes

It does not run while an unmerged nightly PR is open (`blocked`). This keeps reviews from piling up.
Since the ledger rides in the PR, stacking PRs would also cause conflicts and implement the same
item twice.

The script decides the kind of scan. There are four: `full`, on the first run and every 30 days;
`incremental`, which looks only at files changed since the previous scan; `drain`, which implements
the backlog without scanning; and `noop`, which does nothing. Most of the cost is the inventory of
the whole repository, and there is no reason to scan everything every night while a backlog exists.
If the agent decided, it would choose differently from night to night in the same situation, and the
result would not be reproducible.

An unattended run treats "high" and "medium" priority as approved and implements those items. "Low"
items are only kept in the ledger. A scheduled run cannot work if it stops to wait for approval (the
maintainer's decision). If "low" were automatic too, low-value consolidations would keep coming
after the backlog had dried up. The manual, interactive flow is unchanged and still stops for
approval. The only addition was that, in a repository with a ledger, it reads the ledger to avoid
proposing items again and writes its results there.

When two PRs in a row are declined, the runs stop with `suspended` until a human revises the config
and runs `resume`. Continuing to send proposals that are not adopted is the greatest waste.

Items that cannot be implemented automatically (they touch dependencies, schemas or public APIs,
they change behavior, or two attempts failed) become `needs-decision`, and become issues if the
config allows it. The outcome of the issue (not planned, completed or the approval label) goes back
into the ledger. This is the path for handing a human what could not be dealt with (the maintainer's
decision), and closing the issue is itself the verdict. At most 3 issues are created per run, and
none if `issues.mode` is `off`, because in a public repository each one is a public event under the
owner's name.

## Limits and cost

The limits are on proxies that the script can count: up to 8 items implemented per run, up to 90
minutes elapsed, the number of scan agents, up to 3 issues, and up to 2 attempts at the same item.
The cost itself has not been measured. Neither the agent nor the script can read token usage during
a run, so the runs are stopped by what can be counted.

## What counts as improvement

The primary metric was the number of remaining items in the ledger (high + medium), together with
the cumulative counts of adopted and declined items. jscpd is a secondary metric: its config and
version are pinned in the repository, and only the absolute numbers of clones and duplicated lines
are recorded. Duplication rates and thresholds are not used. jscpd sees only lens 1 (duplication
from copy and paste) and does not reflect what is resolved through lenses 2–5. This also keeps the
existing policy of phase 0 not to make the duplication rate a target. The config is pinned so that
one night can be compared with another.

The primary metric was revised on 2026-12-05; see "Count the effect directly" below.

## How the procedure is distributed

The procedure, the criteria and the script are copied into the target repository. `procedure.md` is
the body of `SKILL.md`, `runbook.md` is `nightly.md`, and `ledger.py` is a copy of the ledger script.
The commit they were copied from and their hashes are kept in `vendor.json`. The prompt on the
schedule side is a few lines that say to read the runbook and follow it. A cloud environment does
not have the `~/.claude/skills` of your own machine. If the prompt contained the full text, the
schedule would have to be recreated every time the skill was fixed. Copies can be reviewed, and they
do not depend on where the runs happen (cloud, local or CI).

## Record manual runs as well (added the same day)

In the first version, a manual run in a repository with a ledger only read the ledger to avoid
proposing items again and wrote its results there. It did not reconcile, measure or record the run
(`runs.jsonl`). From the decision not to change the flow that stops for approval, we had also
concluded that nothing should be recorded, without ever examining a reason for not recording. As a
result, fixes made by hand did not appear in the trend table, and the adoption of items set to
`pr-open` by hand was not settled until the next nightly reconciliation. If the scheduled runs were
stopped, it would never be settled.

We decided to keep the same records for manual runs. The obstacle was that `preflight` assumed it was
on the base branch with a clean working tree. Manual work is done in a worktree on a working branch,
and running `preflight` in the main checkout would let the reconciliation rewrite the ledger and
leave the main checkout dirty. So `preflight --manual` was added, which runs on a working branch cut
from the latest base. It refuses to run if the ledger on the working branch differs from the base.
Reconciliation takes "`pr-open` in this ledger" to mean "arrived on the base", so it would mistake an
item set to `pr-open` earlier on the working branch for an adopted one. The duration of a manual run
is not recorded, because it includes waiting for approval and cannot be compared with unattended
runs. The scan record (`set-scan`) is updated only by runs that scanned the whole repository.

## Fixes after a manual run in a TypeScript monorepo (2026-12-05)

On 2026-12-04 the files were set up in a TypeScript monorepo of about 73,000 lines, and one manual run
was carried through. Reconciliation, measurement, adding to the ledger, implementation and recording
the run all worked as intended. As a mechanism in which "the more it is repeated, the more
improvements accumulate and the cheaper it gets", however, it was weak in five ways. The procedure
and the grounds for each decision are in `SKILL.md`, `nightly.md` and the docstring of
`scripts/dedupe_ledger.py`; only the background is given here.

**Keep decisions not to consolidate in the ledger.** Most of the judgments in the inventory were "do
not consolidate": only one side has a branch, so consolidating would need a flag argument; there are
only two locations; the JSDoc states that a TS constant and SQL are kept in sync by hand; and so on.
These existed only in the conversation, so the full scan every 30 days would find the same candidates
and judge them again. The scan took about 520,000 tokens with 5 agents. A third kind of record
(`K-0001`, `keep`) was added to the ledger, with the locations, the reason, and the run and commit in
which the decision was made. It is not a state of an item, because mixing things that never became
candidates into the items would leave paths by which the backlog, `pick` or the issues count them as
candidates. A decision expires when a file is gone, or when at least half of the lines it had at the
time of the decision have been rewritten, and the next scan reviews it. Expiry by age was rejected
because it would force a review of decisions whose code has not changed. Measuring by overlapping
line ranges was rejected because a location holds only its starting line, and line numbers shift with
every edit.

**Separate withdrawal by the agent from rejection by a human.** When 3 low items were dropped in the
check after approval, `declined` was the only way to record it, and the trend table showed 3 in the
cumulative declined count. The README describes many declines as a signal to review the exclusions
and `restricted`, so this was a false signal. The state `withdrawn` was added for items, and the
cumulative declined count now covers only human decisions. Distinguishing the two in the reason field
was rejected: every total that counts by state would have to look at the distinction, and one that
missed it would mix them silently. A schema 1 ledger is read as schema 2 when it is loaded. The ledger
does not show which `declined` items were withdrawals, so a human reassigns them by ID with
`migrate --withdrawn`.

**Count the effect directly.** The 2 items implemented were a reimplementation of the same rule and a
duplicated calling convention. The duplicated lines in jscpd went from 2,329 to 2,328, and the backlog
(high + medium) from 0 to 0. The backlog is what is left of the items a scan found, not the state of
the code. The number of locations before and after consolidation (for example 3 → 1) became mandatory
when an item is set to `pr-open`, and the trend table shows the running total of (before − after) for
adopted items. The reduction in lines was rejected because the lines for the extracted code and its
imports make the sign unstable. Accordingly, "the primary metric is the number of remaining items"
above was revised: the backlog shows the progress of the loop, and the locations removed by
consolidation show the effect.

**Add an undecided count to jscpd.** Most of the 210 clones are kept on purpose (route boilerplate,
expected values in tests). Those decisions did not feed back into the number, so it did not move, and
new copies went unnoticed. The raw number is kept, and an undecided count is reported next to it,
which leaves out pairs where an item in the ledger or a decision not to consolidate has both files
among its locations. The pairs are not added to the jscpd ignore list, in line with the policy of not
creating pressure to lower the number by adding exclusions. Matching is per file, so a new copy
between files that already have a decision does not show up in the number. The seeds from `measure`
are also limited to undecided pairs, so that candidates already decided do not return to the scan.

**Check that an item can be implemented before listing it in the table.** The 3 low items came from
scan agents on an inexpensive model, which reported things like "saves about 3 lines per file". The
main agent had checked them only superficially before listing them. Three points for the main agent to
check before listing were added to phase 1: does consolidating avoid flag arguments and conditionals,
do lines or locations really go down, and is there a note saying that the code is not to be shared. An
unattended run makes the same check before adding to the ledger. It implements high and medium items
without a human looking at a table, so this check is the gate in place of the table.

Updating the copies in that monorepo (`nightly_setup.py --update`) and migrating its ledger were done
separately from these fixes.

## Fixes after the second manual run (added the same day)

A second manual run was carried through in the same monorepo on 2026-12-05. `preflight` returned
`incremental` (39 files changed since the previous full scan), but the whole repository was scanned.

**Manual runs still scan everything by default.** To save cost, one option was to make only the diff
(`changedFilesPath`) and the seeds from `measure` the default for manual runs too when the mode is
`incremental`. In practice, the full scan in this run found 8 new items (1 high, 4 medium, 3 low; 5
implemented, 11 locations removed), and none of them had a location in the 39 files or in the same
directories as those files. They were missed by the full scan of the day before (5 scan agents), not
created by the diff. With the diff alone, none of the 8 would have been found. A full scan is not
exhaustive, and each one picks up different things. In a manual run a person is present and can choose
the cost, so without an argument it looks at everything (which also matches the skill's "the whole
repository if there is no argument"). It is limited to the diff when the user asks for that, and then
`set-scan --mode incremental` is recorded. `incremental` in unattended runs is unchanged, because
nobody is there to choose the cost each night. The signal to revisit this is the number of new items
in full-scan runs (`items.new` in `runs.jsonl`) approaching 0. Once everything has been found, the
default for manual runs can move to the diff as well.

**Keep the kind of scan in the run record.** `record-run` filled in `scan.mode` only when `--mode` was
full or incremental. A manual run therefore had `null` even after `set-scan --mode full`, and the
trend table could not tell runs that scanned everything from partial ones. The signal described above
could not be read either. `set-scan` now leaves the kind of scan in the run state, and `record-run`
uses it. For manual runs that do not call `set-scan` (the scope was narrowed, or nothing was scanned),
`--scan-mode scoped|none` became mandatory, because silently writing `null` would bring back the same
gap. A "scan" column was added to the trend table. Recorded rows are not rewritten, so the rows of that
monorepo for 12-04 and 12-05 stay as `-`.

**Move items approved by a human straight from awaiting a decision to implemented.** When a
`needs-decision` item that a human had approved in the manual table was implemented, it was refused,
because there was no transition to `pr-open`. One option was to document a two-step procedure, back to
`open` and then to `pr-open`. But `open` is a state that unattended runs may implement automatically,
and the approval would be recorded only in a passing state. Setting `open` without a reason also erases
the reason the item was waiting. The transition was added, with a mandatory `--reason` (the human's
approval). It is refused within the run state of an unattended run, so that the script also enforces
the prohibition in the runbook.

## Leave fork PRs out of reconciliation (2026-12-27)

Reconciliation used to treat every PR whose branch name starts with `branchPrefix` as a nightly PR.
Anyone can choose a branch name, so in a repository that accepts outside PRs, someone without write
access could cause the following with nothing more than a PR from a fork. Tests with a temporary
repository and a fake gh reproduced the `blocked` state, the import into the ledger and the counting
of declines on the script as it was before the change. It did not happen in a real repository.

- Just by staying open, the PR is taken for a pending nightly PR, and unattended runs stay stopped at
  `blocked`
- When it is closed, the items, findings and decisions not to consolidate in the ledger at
  `refs/pull/N/head` enter the ledger of the base. An `open` item with high priority would be
  implemented automatically the next night
- If the ledger of the closed PR has `pr-open` items, it counts as a decline, and `maxDeclinedStreak`
  of them lead to `suspended`. It can also set items of the base to `declined` and so remove them from
  later proposals

**Only PRs whose `isCrossRepository` is `false` are nightly PRs.** Only people with write access can
create a branch in the same repository, so this excludes outsiders. Fork PRs count toward none of
pending, import, declines or the declined streak. Dropping them silently would leave people unaware
that a PR with a confusing name is open, so the numbers of the open ones are returned in `ignoredPrs`
and written in the final report.

Two alternatives were rejected. Telling PRs apart by the author's permissions needs more API calls and
would exclude nightly PRs created under a bot's name. Treating a missing `isCrossRepository` field as
before would leave the hole as it is. With an old gh that does not know the field, `gh pr list` itself
fails, and the script falls back to the same judgment as without gh, which looks only at the branches
on origin. A fork's branch is not on origin, so this also fails on the safe side.

The limit on the number of PRs fetched with `gh pr list` was also raised from 50 to 1000. The limit
counts fork PRs and unrelated PRs too, so with 50, an outsider could push nightly PRs off the list just
by opening many PRs, and `blocked` and declines would be missed. gh fetches 100 at a time, so 1000 means
at most 10 fetches, which is expected to fit in the 60-second timeout, and a timeout falls back to the
same judgment as without gh. A nightly PR can still be pushed off the list by 1000 or more newer PRs.
Narrowing the list with a search for the branch prefix was rejected: fork PRs that imitate the prefix
would remain, and how the search matches would have to be checked.

## Reliability and follow-up (2026-12-28)

Simulated consecutive runs showed an empty inventory could repeat every night and the
same failed item could stay at one attempt for three nights. A rule requiring an implementation
or new candidate to open a PR lost every other kind of progress. A change to the ledger now
warrants a draft PR, including a scan cursor alone. Changes only to the run log do not.
Reconciliation alone can cause a checkpoint. Recording each merged checkpoint's PR number
would produce an endless chain, so only closed PRs need a consumed marker. A failed read
stops the run and remains retryable. Resume recomputes discarded outcomes before clearing
the streak. This still relies on maintainers merging state changes.

Date-only run identifiers attributed 98 additional discoveries to repeated runs in one
11-run history (377 reported versus 279 actual additions). New runs carry a unique suffix.
Historical rows stay intact. Compare IDs across snapshots when auditing legacy rows.

An exact copy reintroduced after adoption was detected by jscpd but produced zero seeds.
The old file-pair filter hid the recurrence. Matching now requires fragment and start
evidence for both ends and never suppresses a seed for an adopted item. This trades some
repeated reviews after line shifts for fewer hidden candidates. The historical count stays
gross. Changes to the shared target and callers need a new semantic review.

The [evaluation protocol](evaluation.md) separates additional discoveries, judgment quality,
cost and later maintenance. A backlog can grow after a productive scan. Its size cannot
establish convergence.

## Remove unattended runs (2026-12-28)

An independent review before the first release ran the ledger script through simulated sequences of
nights in temporary repositories, with a fake `gh` and jscpd 5.4.3. Most of what it found existed
only in unattended runs:

- An incremental scan that found nothing still moved the scan cursor, so it opened a ledger-only
  PR: 4 PRs in 5 quiet nights. Closing such a PR instead of merging it produced a new one the
  next night, every night
- With `--no-gh`, a squash-merged ledger-only branch left on the remote blocked every later run
- A closed nightly PR whose ledger could not be read stopped `preflight` every night, and `resume`
  was refused too, so there was no way out
- An item whose final gate failed was picked again on each of three nights with its attempt count
  still at zero, because the count only survived if someone merged the failed run
- An item already implemented by a merged outside PR was picked again
- Path patterns in `restricted` such as `src/auth` matched nothing, silently

Each could have been fixed. They were not, because the review also made the underlying problem
plain. The ledger exists to keep human decisions: what was approved, what was declined and why,
what was decided not to consolidate. An unattended run has no person at the table, so the agent
treated "high" and "medium" as already approved, on priorities it had assigned itself. The
person's judgment arrived only afterwards, as a merge or a close of a whole PR, and the script
had to guess the decision from that. Every failure above is a case of that guess going wrong or of
state that only survives if a person merges something they were never asked about. The review
burden moved from choosing work to cleaning up after it.

The need behind the feature is real: work done while nobody is at the keyboard. It does not need
this skill to schedule anything. A person triages the inventory, files the items they approve as
issues, and whatever scheduled agent the repository already runs works through issues carrying a
given label. The approval then comes before the change and from a person, which is what the
ledger was meant to record. `render issue` stays to print the issue body; the script neither
creates issues nor reads them back.

What was removed: `nightly.md` and the scheduled prompt; the run modes (`blocked`, `suspended`,
`full`, `drain`, `incremental`, `checkpoint`, `noop`) and the commands `pick`, `budget`,
`issue-candidates`, `delivery`, `resume` and `render pr`; every call to `gh`; the attempt counter;
the limits, gates, `restricted`, issue policy and branch prefix in `config.json`. About 520 of the
ledger script's 2,400 lines went, and so did the trust questions about fork PRs, since nothing
reads a PR any more. `preflight` now only reconciles from Git (a `pr-open` row on the base means
adopted), reports what a scan should cover, and opens the run.

Rejected alternatives:

- **Fix the failures and keep the feature.** It would have left the agent approving its own
  proposals, and each fix added state that depends on a person merging checkpoints
- **Keep it behind an option that is off by default.** The code, the documents and the tests for
  it would still have to be kept correct, for a path the maintainer does not use
- **Unattended inventory only, with no implementation.** It still writes priorities and decisions
  not to consolidate into the ledger with nobody to confirm them, and still needs a PR per run
- **Have the skill file the issues itself.** In a public repository each issue is a public event
  under the owner's name; choosing which items become issues is the approval, so a person does it

Fixed in the same change, because they also affected runs started by a person:

- **The run state ended after 24 hours.** A run still waiting for approval could then be neither
  recorded (no state) nor restarted (`preflight` refuses a branch whose ledger changed). The
  state now has no time limit, is tied to the branch and closed by `record-run`, and lives in the
  Git directory of the checkout instead of a shared temp directory. `preflight --continue`
  reopens a run whose state was lost, without reconciling. Keeping a longer limit was rejected:
  any limit is shorter than some review
- **`done` could not be left.** A reviewer who reverts one item inside a PR leaves its `pr-open`
  row to reach the base without its code, and the next reconciliation counts it as adopted for
  good. `done` can now go back to `open` with a mandatory reason; the old commit and counts are
  kept under `reopened`. Verifying at reconciliation that the recorded commit is on the base was
  rejected as the fix: a squash merge gives the code a new commit, so the check would fail for
  correct adoptions
- **A one-line shift undid decisions.** The detector-pair key contained both start lines, so adding
  an import above a pair made its decision stop matching (undecided went from 1 to 2 with the
  duplicated code untouched). The key is now the two files and the fragment. The start lines had
  been added so that a copy returning after an adoption would not be hidden; that is already
  guaranteed by leaving adopted items out of the judged set. Rows record the rule as
  `cloneMatching`, and the trend table marks counts made under an earlier one
- **The trend table read as current state.** "Sites reduced" is the sum over adoptions and does
  not fall when a copy returns. The heading now says cumulative, and two columns next to it show
  how many adoptions were never looked at again and how many recurrences are recorded
- **`--outside-pr` failed with one message for eight conditions**, and `--branch` did not say
  whose branch it meant. Each refusal now names its cause, and `--branch` defaults to the work
  branch that carries the ledger row
- **Duration** is no longer recorded. In a run that waits for approval it measured the wait

## Review corrections before the first release

- **Recovery.** Creating a new ID on continuation counted one addition as zero and
  allowed one implementation to be logged twice. The first ledger edit now carries a
  portable checkpoint until recording. Only local state contains paths and detector
  observations. Guessing the run from dates or the last modified item would conflate
  same-day work. If both copies of the identity are lost the script refuses to resume.
- **Adoption.** A maintainer verifies an implementation commit on the topic before
  squash can replace it. The script checks ancestry and a change outside the ledger,
  while reviewers check the substance of the diff. Only reconciliation adopts a row.
  Outside and scheduled work uses a separate maintainer record with the merged SHA.
  Correction archives the earlier evidence. Removing an erroneous recurrence link takes
  its own reason because declining a proposed fix does not disprove the recurrence.
- **Repeated fragments.** In jscpd 5.4.3, A:4 paired with both B:4 and B:25. Keeping
  one pair hid both under `fragment-paths-v2`. The new `fragment-occurrences-v3` rule
  keeps line-shift tolerance for unique pairs and requires exact evidence for repeated
  ones. Ambiguity costs another inspection. A human can rebind verified earlier decisions
  without rewriting historical measurements. Returning to line-sensitive keys everywhere
  would reintroduce false changes after ordinary edits.
- **Distribution.** Keep the inventory and approval rules in the skill entry point.
  Load the ledger steps only for maintainers and inline them when deploying. A plain
  link in the deployed copy would break for readers without the installed skill.
