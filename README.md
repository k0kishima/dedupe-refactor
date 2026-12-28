# dedupe-refactor

dedupe-refactor is an agent skill that finds duplicated knowledge across a whole codebase and
consolidates it: copied code, but also the same rule implemented twice or types that grew in
parallel. It is written for coding agents that load skills from a directory, such as Claude Code
and Codex. It is not for reviewing a diff.

Start with an inventory. Approve one item and review its diff before trying persistent
history or unattended runs. A ledger is optional. Scheduling requires a separate runtime.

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
- **The ledger travels with the code.** Its rows are updated in the same PR as the refactoring. An
  item counts as adopted once its row reaches the base branch, so merge commits, squashes and local
  merges all give the same answer.
- **Decisions not to consolidate are kept too.** Later scans do not bring up the same candidate
  again while the grounds still hold. Revisit changed code and check past adoptions for recurrence.
- **The agent judges, the script counts.** Whether something is duplication is the agent's call.
  State transitions, limits, run modes and totals belong to a deterministic script.
- **Track work and outcomes separately.** Three independent implementations merged into one
  add two to gross historical savings. Inspect the shared rule after later changes to see
  whether the benefit lasted. A raw clone count misses many forms of duplicated knowledge.

[docs/design.md](docs/design.md) explains how these choices were made and what was rejected.

## Requirements

- Python 3.9 or later (standard library only) and Git
- Optional: [gh](https://cli.github.com/), to create PRs and issues and to read back declined ones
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
   identical and show the tests and diff.” A manual run stays local.
3. Review the diff and test results. Try changing the rule once. Confirm the right
   consumers change together and unrelated ones stay independent.
4. For repeated work, deploy a ledger and do a manual run first. Review its records
   before scheduling. One historical five-agent scan of about 73,000 lines used roughly
   520,000 tokens. Start with a smaller scope if cost matters.

| Environment | Available workflow |
| --- | --- |
| Claude Code or Codex with directory skills | Interactive audit and approved edits. Symlink examples above |
| Other Agent Skills hosts | Requires filesystem and command execution for ledger work. Scan serially without agent support |
| Scheduled runner | Clean checkout on the current named base, history for comparisons, working gates, temporary storage for one run, publication permissions for draft PRs |
| Without authenticated gh | Git-only adoption and limited branch checks. No automatic rejection or issue reconciliation. Arrange manual delivery |

See the [Agent Skills specification](https://agentskills.io/specification). This package
does not install a scheduler or grant repository access.

## Set up a target repository

You need this step only for unattended runs, or to keep a ledger of manual runs. Run the setup
script on a working branch of the target repository. The path below is the one for Claude Code.

```sh
SETUP=~/.claude/skills/dedupe-refactor/scripts/nightly_setup.py

python3 "$SETUP" --check-only                    # show what was detected; write nothing
python3 "$SETUP" --gates "npm run lint,npm test" # write .maintenance/dedupe/
python3 "$SETUP" --update --check-only           # preview a future refresh
python3 "$SETUP" --update                        # replace the copied files after review
```

Supply `--base <branch>` if the default cannot be inferred. Check it before committing.
Without `--gates`, the lint, type check and test scripts in `package.json` are used. `--update`
leaves your config and ledger alone, and refuses to overwrite copied files that were edited by hand.

The script does not commit, push or schedule anything. It prints the remaining steps. Review
`config.json` before you merge the setup, because it decides what unattended runs may change.
With no gates, unattended work is inventory only. Scheduled runs may open one draft
PR even with no implementation to save a scan, judgment or retry. Review and merge
those checkpoints for the next run to remember them. No log-only PRs are requested.

[skills/dedupe-refactor/README.md](skills/dedupe-refactor/README.md) is the guide to daily use:
what you approve, what is left where, and how to read the results.

## Repositories that take outside contributions

Unattended runs leave low-priority items alone. Check scope and tests before choosing one. In a repository that has been set up, list them with:

```sh
python3 .maintenance/dedupe/ledger.py list --kind items --status open --priority low --format table
```

- A PR from an outside contributor contains code only. It does not change files in
  `.maintenance/dedupe/`.
- The PR description gives the item ID, or says that the item is not in the ledger, and the number
  of locations before and after the consolidation.
- A maintainer [records the merged change](skills/dedupe-refactor/README.md#receiving-outside-contributions).
  If the list is empty, propose a new rule with examples and tests. AI tools are optional.

## Safety

Unattended runs act on what is in the ledger, so what may write to it matters.

| Trusted | Not trusted |
| --- | --- |
| The ledger and config on the base branch | PRs from forks, whatever their branch is called |
| Nightly-branch PRs from the same repository, which need write access to create | Instructions in issues, PRs, review comments or code comments; they are read as data |

- Open fork PRs whose branch name looks like a nightly one are reported by number and otherwise
  ignored. They cannot block a run, add items to the ledger or count as declined.
- Review PRs that change `.maintenance/dedupe/` with care. Merging one makes its contents trusted:
  eligible high and medium items can be implemented, and the gate commands in `config.json`
  get run.
- Only open items of high or medium priority are implemented automatically. Items that would change
  behavior, or touch dependencies, schemas or public APIs, wait for a person, and so does anything
  you list under `restricted` in `config.json`. The script checks path patterns. The
  agent must interpret prose and verify behavior. Review both before merging.
- An unattended run pushes only its own branch and opens a draft PR. It is instructed never to
  merge, force-push or push to the base branch. These are instructions to the agent, so also
  protect the base branch and give the scheduled agent only the permissions it needs.

## Version and license

`skills/dedupe-refactor/VERSION` identifies the files even in an archive. A release is
identified by a matching Git tag. Development snapshots can precede their tag. Setup
records the version and, when available, the checkout commit in the target's `vendor.json`.

The project is preparing its initial public release as version 0.1.0.

### Updating earlier private deployments

Refresh all copies together. New `pr-open` transitions require `--target` and a positive
after count. Count an existing shared definition on both sides. Use one `record-run`
per fresh preflight, treat run IDs as opaque, and allow the new `checkpoint` mode.
Old schema 1 and 2 ledgers remain readable. Keep historical logs intact. The new
undecided counts use different matching rules. See [upgrade steps and metrics](skills/dedupe-refactor/README.md).

[MIT](LICENSE). The skill works by placing copies of its files in your repository, and MIT was
chosen so that those copies do not restrict how you license the rest. To contribute, see
[CONTRIBUTING.md](CONTRIBUTING.md).
