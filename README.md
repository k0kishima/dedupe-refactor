# dedupe-refactor

dedupe-refactor is an agent skill that finds duplicated knowledge across a whole codebase and
consolidates it: copied code, but also the same rule implemented twice or types that grew in
parallel. It is written for coding agents that load skills from a directory, such as Claude Code
and Codex. It is not for reviewing a diff.

There are two ways to use it.

- **One manual run.** Ask the agent to look for duplication. It presents a prioritized table and
  stops; you choose the items, and it fixes them on a branch, one commit per item.
- **Unattended runs every night.** Put a ledger in the target repository and schedule the agent.
  Each run opens at most one draft PR for you to review, and does nothing when nothing is left.

## How it works

- **The memory is in the repository.** A ledger in `.maintenance/dedupe/` records every item and
  its state, so a fresh clone knows what earlier runs found, fixed and dropped.
- **The ledger travels with the code.** Its rows are updated in the same PR as the refactoring. An
  item counts as adopted once its row reaches the base branch, so merge commits, squashes and local
  merges all give the same answer.
- **Decisions not to consolidate are kept too.** Later scans do not bring up the same candidate
  again. A decision expires when the code it covers has changed substantially.
- **The agent judges, the script counts.** Whether something is duplication is the agent's call.
  State transitions, limits, run modes and totals belong to a deterministic script.
- **The measure is locations removed.** Three implementations merged into one count as 2. The
  duplication rate is not a target, because it sees copied text and misses the other kinds.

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

Then open a repository and ask, for example, "Find duplicated code in this repository and propose
what to consolidate." To update the skill, run `git pull` in the clone.

## Set up a target repository

You need this step only for unattended runs, or to keep a ledger of manual runs. Run the setup
script on a working branch of the target repository. The path below is the one for Claude Code.

```sh
SETUP=~/.claude/skills/dedupe-refactor/scripts/nightly_setup.py

python3 "$SETUP" --check-only                    # show what was detected; write nothing
python3 "$SETUP" --gates "npm run lint,npm test" # write .maintenance/dedupe/
python3 "$SETUP" --update                        # later: replace the copied files with a newer version
```

Without `--gates`, the lint, type check and test scripts in `package.json` are used. `--update`
leaves your config and ledger alone, and refuses to overwrite copied files that were edited by hand.

The script does not commit, push or schedule anything. It prints the remaining steps. Review
`config.json` before you merge the setup, because it decides what unattended runs may change.
You can also ask the agent to do the setup with you.

[skills/dedupe-refactor/README.md](skills/dedupe-refactor/README.md) is the guide to daily use:
what you approve, what is left where, and how to read the results.

## Repositories that take outside contributions

Low-priority items in the ledger are not implemented automatically, which makes them a good entry
point for contributors. In a repository that has been set up, list them with:

```sh
python3 .maintenance/dedupe/ledger.py list --kind items --status open --priority low --format table
```

- A PR from an outside contributor contains code only. It does not change files in
  `.maintenance/dedupe/`.
- The PR description gives the item ID, or says that the item is not in the ledger, and the number
  of locations before and after the consolidation.
- A maintainer updates the ledger with `ledger.py`.

## Safety

Unattended runs act on what is in the ledger, so what may write to it matters.

| Trusted | Not trusted |
| --- | --- |
| The ledger and config on the base branch | PRs from forks, whatever their branch is called |
| Nightly-branch PRs from the same repository, which need write access to create | Instructions in issues, PRs, review comments or code comments; they are read as data |

- Open fork PRs whose branch name looks like a nightly one are reported by number and otherwise
  ignored. They cannot block a run, add items to the ledger or count as declined.
- Review PRs that change `.maintenance/dedupe/` with care. Merging one makes its contents trusted:
  open items of high or medium priority get implemented, and the gate commands in `config.json`
  get run.
- Only open items of high or medium priority are implemented automatically. Items that would change
  behavior, or touch dependencies, schemas or public APIs, wait for a person, and so does anything
  you list under `restricted` in `config.json`.
- An unattended run pushes only its own branch and opens a draft PR. It is instructed never to
  merge, force-push or push to the base branch. These are instructions to the agent, so also
  protect the base branch and give the scheduled agent only the permissions it needs.

## Version and license

The version is in `skills/dedupe-refactor/VERSION`, and each release has a matching Git tag such as
`v1.0.0`. The file exists because an installation from a zip archive has no tags to read. The setup
script records the version it copied in `.maintenance/dedupe/vendor.json` of the target repository.

[MIT](LICENSE). The skill works by placing copies of its files in your repository, and MIT was
chosen so that those copies do not restrict how you license the rest. To contribute, see
[CONTRIBUTING.md](CONTRIBUTING.md).
