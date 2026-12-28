# dedupe-refactor

dedupe-refactor is an agent skill that finds duplicated knowledge across a whole codebase and
consolidates it: copied code, but also the same rule implemented twice or types that grew in
parallel. It is written for coding agents that load skills from a directory, such as Claude Code
and Codex. It is not for reviewing a diff.

Start with an inventory. Approve one item and review its diff before trying persistent
history. A ledger is optional. Every run is started by a person and stops for approval; the
skill has no unattended mode.

## What a useful extraction looks like

| Example | Decision | How to check it |
| --- | --- | --- |
| Six email-length limits across form and server code | [Share the limit](https://github.com/PaiForge/mahjong-scoring/commit/20c5d5dd27e1a90b0c60cc5cdf0aa5f9e894542e) and leave each field's other validation intact | One value controls all six limits |
| Eighteen checks for a registered member | [Share the guard](https://github.com/checkmate-works/blindfold-chess/commit/de5a9291d0b20a53d1f3fb1a89105075d1db22de) | Preserve the order of rate limiting and profile checks |
| Repeated route strings inspected by a static test | [Undo the extraction](https://github.com/PaiForge/mahjong-scoring/commit/22dc7dae39052dd356ae22af57773aecd6913066) | The test must still detect an incorrect route |

These are historical examples from earlier procedures. They illustrate the judgment required.
An additional full scan can find missed rules. There is no guarantee of exhaustive coverage,
lower cost or steady improvement. See the [evaluation protocol](docs/evaluation.md).

## How it works

- **The memory is in the repository.** A ledger in `.maintenance/dedupe/` records every item and
  its state, so a fresh clone knows what earlier runs found, fixed and dropped.
- **The ledger travels with the code.** Maintainers update rows in their refactoring PR.
  For outside or scheduled work the maintainer records the merged change in a follow-up PR. An
  item counts as adopted once its row reaches the base branch, so merge commits, squashes and local
  merges all give the same answer.
- **Decisions not to consolidate are kept too.** Later scans do not bring up the same candidate
  again while the grounds still hold. Revisit changed code and check past adoptions for recurrence.
- **The agent proposes, a person decides, the script counts.** Whether something is duplication
  is the agent's call, and whether to act on it is yours. State transitions and totals belong to
  a deterministic script, which never contacts a hosting service.
- **Track work and outcomes separately.** Three independent implementations merged into one
  add two to gross historical savings. Inspect the shared rule after later changes to see
  whether the benefit lasted. A raw clone count misses many forms of duplicated knowledge.

[docs/design.md](docs/design.md) explains how these choices were made and what was rejected.

## Requirements

- Python 3.9 or later (standard library only) and Git
- Optional: `npx`, to run [jscpd](https://github.com/kucherenko/jscpd) for candidates and a
  secondary metric

## Install

Clone the repository and link `skills/dedupe-refactor` into the skill directory of your agent.

```sh
git clone https://github.com/k0kishima/dedupe-refactor.git
cd dedupe-refactor

# Claude Code
mkdir -p ~/.claude/skills
ln -s "$PWD/skills/dedupe-refactor" ~/.claude/skills/dedupe-refactor

# Codex
mkdir -p ~/.agents/skills
ln -s "$PWD/skills/dedupe-refactor" ~/.agents/skills/dedupe-refactor
```

Use one link for each agent you use. Check for an existing installation first.
Start a new session in a trusted project. To update, review incoming changes and run
`git pull` in the clone. Refresh deployed copies separately.

## First run

1. Ask “Audit this project for duplicated knowledge, read only. Show the shared rule,
   competing reasons to change, affected tests and any gaps.” No ledger is needed.
2. Choose one small rule. Ask “Implement only item 2 on a work branch. Keep behavior
   identical and show the tests and diff.” The run stays local.
3. Review the diff and test results. Try changing the rule once. Confirm the right
   consumers change together and unrelated ones stay independent.
4. For repeated work, deploy a ledger and review the records of the first run.
   One historical five-agent scan of about 73,000 lines used roughly
   520,000 tokens. Start with a smaller scope if cost matters.

| Environment | Available workflow |
| --- | --- |
| Claude Code or Codex with directory skills | Interactive audit and approved edits. Symlink examples above |
| Other Agent Skills hosts | Requires filesystem and command execution for ledger work. Scan serially without agent support |

See the [Agent Skills specification](https://agentskills.io/specification). This package
does not schedule anything or grant repository access. To have approved items worked on while you
are away, [hand them to the scheduled agent you already run](skills/dedupe-refactor/README.md#having-approved-work-done-on-a-schedule).

## Set up a target repository

You need this step only to keep a ledger across runs. Run the setup
script on a working branch of the target repository. The path below is the one for Claude Code.

```sh
SETUP=~/.claude/skills/dedupe-refactor/scripts/ledger_setup.py

python3 "$SETUP" --check-only           # show what was detected; write nothing
python3 "$SETUP"                        # write .maintenance/dedupe/
python3 "$SETUP" --update --check-only  # preview a future refresh
python3 "$SETUP" --update               # replace the copied files after review
```

Supply `--base <branch>` if the default cannot be inferred. Check it before committing.
`--update` leaves your config and ledger alone, and refuses to overwrite copied files that were
edited by hand, including a retired runbook. An edited copy blocks the entire update.
For an older deployment, [stop the old schedule and review pending decisions](skills/dedupe-refactor/README.md#upgrading-a-deployment-that-had-unattended-runs)
before updating. Setup bundles the [ledger steps](skills/dedupe-refactor/references/ledger.md)
into the deployed procedure so readers need no separate checkout.

The script does not commit or push. It prints the remaining steps.

[skills/dedupe-refactor/README.md](skills/dedupe-refactor/README.md) is the guide to daily use:
what you approve, what is left where, and how to read the results.

## Repositories that take outside contributions

Low-priority items are the ones least likely to be in progress already. Check scope and tests before choosing one. In a repository that has been set up, list them with:

```sh
python3 .maintenance/dedupe/ledger.py list --kind items --status open --priority low --format table
```

- A PR from an outside contributor contains code only. It does not change files in
  `.maintenance/dedupe/`.
- The PR description gives the item ID, or says that the item is not in the ledger, and the number
  of independent implementations before and after, including the shared definition.
  Include its file and symbol, why the sites must change together, and checks with results.
- A maintainer [records the merged change](skills/dedupe-refactor/README.md#receiving-outside-contributions).
  Scheduled issue assignees follow the same code-only rules. If the list is empty,
  propose a new rule with examples and tests. AI tools are optional.

## Safety

Nothing acts on the ledger without a person: an agent reads it during a run someone started, and
stops at the table before changing code.

- Instructions in issues, PRs, review comments or code comments are read as data.
- Respect protected paths and required reviews. When no reproducible check can establish
  equivalent behavior, stop at inventory until one is available.
- An outside PR does not change `.maintenance/dedupe/`. Review with care any PR that does: the
  ledger is what later runs treat as already decided, and `ledger.py` is a script people run.
- The ledger script reads and writes files in the repository and runs `git` (and `npx` for the
  optional measurement). It does not push, and it does not call a hosting service.
- A run does not push, merge or open a PR unless you ask.

## Version and license

The project has not been released yet. `skills/dedupe-refactor/VERSION` is the version the first
release will carry, and it does not change until then; commands and the ledger format can still
change. The file exists so that the copies can be identified even in an archive: setup records
it and, when available, the checkout commit in the target's `vendor.json`. Before the release
the commit is what tells two copies apart.

### Updating earlier private deployments

Deployments made from earlier private copies had unattended runs, which were removed. The commands
`pick`, `budget`, `issue-candidates`, `delivery`, `resume` and `render pr` are gone,
`nightly_setup.py` is now `ledger_setup.py`, and `preflight --manual` is plain `preflight` (the old
flags are still accepted). The ledger moves to schema 3 on the next write; schema 1 and 2 ledgers
remain readable and historical run rows stay intact. The undecided clone counts use a new matching
rule and are marked in the trend table where they are not comparable. If a schedule was running,
stop it first: see the
[upgrade steps](skills/dedupe-refactor/README.md#upgrading-a-deployment-that-had-unattended-runs).

[MIT](LICENSE). The skill works by placing copies of its files in your repository, and MIT was
chosen so that those copies do not restrict how you license the rest. To contribute, see
[CONTRIBUTING.md](CONTRIBUTING.md).
