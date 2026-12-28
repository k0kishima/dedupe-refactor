# Using dedupe-refactor

A guide for people. The procedures that agents follow are defined in [SKILL.md](SKILL.md) (manual
runs and setup) and [nightly.md](nightly.md) (unattended runs), and the ledger's format and
commands are defined in the docstring of `scripts/dedupe_ledger.py`. They are not repeated here.

## What it is for

Start with a read-only inventory, choose an item, then review the resulting local commit.
The skill focuses on rules that must change together. A run can miss useful candidates,
and a rejected abstraction can be as valuable as a successful one.

## Before you start

- A one-off manual scan needs no ledger. Ask for a read-only audit to avoid writing
  reconciliation results in a repository that already has one.
- For repeated work deploy the copies on a work branch with `scripts/nightly_setup.py`,
  confirm `baseBranch`, gates, exclusions, restrictions and issue policy, and get review.
  The scheduler needs a clean named base with current history, one checkout per active run
  and a way to deliver a draft PR. Provide authenticated gh for complete GitHub feedback.
- Use repository-relative path patterns such as `src/generated/**` in `restricted`.
  The script checks these on old backlog, picks and delivery. The agent must also check
  prose rules, proposed destinations and behavior. With no gates, only inventory is allowed
  unattended. A configured command alone does not guarantee meaningful verification.
- Preview upgrades with `nightly_setup.py --update --check-only`. Compare local edits
  with the new files. Only after reviewing and saving local customizations, preview with
  `--force` too and remove `--check-only` to replace the copies. Compare the four data and
  settings files byte for byte and run `ledger.py validate`. Older rows are preserved.
  Use matching scripts and procedures together. New transitions require `--target`.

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
  manual run, explicit approval allows a recheck. Only behavior-preserving work proceeds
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

  Each active run uses its own branch with a date and unique suffix. A draft PR can carry
  just a checkpoint. Only merged state is durable. A log line alone does not generate a PR

## Receiving outside contributions

People who cannot push to the repository can contribute deduplications too. The rules are the same
as in the `README.md` placed in `.maintenance/dedupe/`:

- An outside PR contains code only. It does not change any file in `.maintenance/dedupe/`
- The PR description states the item's ID (or that it is not in the ledger) and the number of
  locations before and after consolidation
- Look for small, tested low-priority items with an existing helper and no external services.
  Check open PRs first. Suggest a new candidate if the list is empty. High and medium can
  collide with automatic work. Low priority says nothing about difficulty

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
   `python3 .maintenance/dedupe/ledger.py set <ID> --status pr-open --outside-pr <number> --commit <SHA> --branch <branch> --target "path#symbol" --sites-before N --sites-after M`.
   Supply the merged commit reachable on base, including the new SHA after squash.
   Check the diff and counts yourself. A former source can have disappeared. This manual
   operation accepts a stale item too. For a recurrence create a new item linked with
   `add --recurrence-of <old-ID>`. Preserve the original adoption
3. `python3 .maintenance/dedupe/ledger.py record-run --mode manual --gates pass --scan-mode none`
   (use `pass` only for green checks, `baseline-same` for verified existing failures,
   `unverified` if checks did not run, and `fail` if new failures remain)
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

## When the next run happens

`preflight` reconciles adoption, rejection, issues and expiry. It requires a clean checkout.
Nightly modes are evaluated in order.

| Mode | Meaning and action |
| --- | --- |
| blocked | An earlier nightly branch or PR is pending. Review it before more work |
| suspended | The rejection streak reached its configured limit. Review the cause and land any policy edits. From a fresh clean work branch run `ledger.py resume` with gh, review and merge the ledger change |
| full | First inventory, interval elapsed, too many changes or unavailable scan history |
| drain | Enough eligible work for one run, or a smaller backlog without changes |
| incremental | Changed files when the backlog is below the cap |
| checkpoint | Only reconciliation changed the ledger. Review and merge the state-only draft |
| noop | Nothing due, no eligible work and no ledger change. No PR |

A failed read of a closed nightly PR stops preflight. Check access and ledger validity and retry.
Without gh the fallback sees remote branches but cannot import rejections. Review the final
report for incomplete feedback. Never run two agents in the same checkout. Run state lasts
24 hours in temporary storage. Finish a manual run within that window.

An approval label is consumed once. To approve another attempt after the item is held
again, remove the label and let a run observe and save its absence before reapplying it.
Approval never overrides restrictions, behavior checks or gate requirements.

Each failed unattended implementation consumes one attempt and ends work on that item for
the night. Merge the draft to preserve the count. At the cap the item needs human judgment.
Review state-only PRs even after a scan with zero discoveries. Closing one loses its cursor
and retry updates. `delivery` checks the committed work branch and recorded gates before push.
The agent remains responsible for running and comparing the actual tests.

## Reading the results

Use `python3 .maintenance/dedupe/ledger.py render trend` for a short history. Read the
individual JSON lines for detail. Every new preflight uses a unique run ID. Dates in the
table may repeat. Legacy date-only IDs may inflate same-day discoveries. Audit additions
by comparing item IDs at the run base and the ledger commit before drawing conclusions.

- **Gross savings** sum before minus after over adopted items. Count independent owners of
  one rule. Include an existing shared target in both counts, a new definition only after.
  Ignore calls and imports. Legacy zero-after counts remain readable. Counts are reported by
  the implementer, so check the diff. Missing values contribute zero. Adoption appears on
  the next reconciliation. Reintroducing a copy does not undo the historical total.
- **Follow-up** in `outcomes` separates adopted counts and savings by priority and lens,
  missing counts, newly reported recurrences and observations of maintained or retired
  rules. Record evidence with `set <ID> --review maintained --reason "..."` or `retired`
  if the feature is gone. A recurrence gets a new linked item. Unchecked outcomes are
  unknown. Compare affected callers and the shared target before and after later changes.
- **Progress** includes the open backlog by priority, human declines and agent withdrawals.
  Compare discoveries only within equivalent scopes. A drained backlog can coexist with
  undiscovered duplication. Use `migrate --withdrawn <IDs>` only for verified old
  misclassifications. Historical run rows are immutable.
- **Detector evidence** covers text clones. New rows use `cloneMatching: fragment-starts-v1`.
  Only matching file paths, start positions and a digest of the detector fragment from
  the before measurement can suppress a pair. Legacy records, missing fragments and shifted
  lines can surface again. Check the ledger before reporting them. A done item cannot
  suppress a recurrence. Compare undecided counts only within the same matching version
  and tool configuration. No seed list establishes absence of duplication.
- **Cost** varies with scope and agent support. Manual duration includes approval waits
  and is omitted. Record actual token use externally when available. Disable issue creation
  with `issues.mode: off` if public notifications are undesirable.
