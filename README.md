# dedupe-refactor

Find the rules your codebase states in more than one place, and consolidate the ones you approve.

dedupe-refactor is a skill for coding agents such as Claude Code and Codex. It audits a whole
codebase, not a diff.

## What counts as duplication

Looking alike is not enough. What matters is whether the places have to change together.

```mermaid
flowchart LR
    A["Similar code<br>in several places"] --> Q{"Rule changes:<br>must they all<br>change too?"}
    Q -->|Yes| S["Share<br>one definition"]
    Q -->|No| K["Leave them<br>apart"]
```

“Yes” is not always enough. Code also stays apart when sharing it would need flags or weaken a test,
or when there are only two places and no obvious shared form.

Three real cases:

| Found | Outcome |
| --- | --- |
| The same email length limit in 6 places | [Shared](https://github.com/PaiForge/mahjong-scoring/commit/20c5d5dd27e1a90b0c60cc5cdf0aa5f9e894542e). Each field keeps its other checks |
| The same membership check in 18 routes | [Shared](https://github.com/checkmate-works/blindfold-chess/commit/de5a9291d0b20a53d1f3fb1a89105075d1db22de). The order of the checks stays the same |
| The same route strings, read by a test | [Put back](https://github.com/PaiForge/mahjong-scoring/commit/22dc7dae39052dd356ae22af57773aecd6913066). The test can only catch a wrong route if it is written out |

## How a run goes

```mermaid
flowchart LR
    A["Agent lists<br>candidates"] --> B["You choose"]
    B --> C["Agent makes one<br>commit per item"]
    C --> D["You review<br>and merge"]

    classDef you fill:#1f6feb,stroke:#1f6feb,color:#ffffff
    class B,D you
```

The blue steps are yours. No code changes before you choose, and nothing is pushed unless you ask.

## Install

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

Then start a new session. To update, run `git pull` in the clone.

The ledger described below needs Python 3.9 or later and Git. With `npx` available, the skill also
uses [jscpd](https://github.com/kucherenko/jscpd) to look for copied code. Other
[Agent Skills](https://agentskills.io/specification) hosts work if they can read files and run
commands.

## Try it

1. **Look.** Ask: “Audit this project for duplicated knowledge, read only.”
2. **Change one thing.** Pick a small item and ask: “Implement only item 2 on a work branch.”
3. **Check.** Read the diff, then change the shared rule once. The right places should follow, and
   unrelated ones should not.

Start with one directory if cost matters: a scan of about 73,000 lines with five agents used roughly
520,000 tokens. A scan does not find everything, and another one can turn up what the first missed.

## Remember decisions between runs (optional)

Without a record, every audit starts from zero and can raise the same candidates again. A ledger
keeps your decisions in the repository, next to the code.

```mermaid
flowchart LR
    S["Agent lists<br>candidates"] --> Y["You decide"]
    Y --> L[("Ledger<br>merged, declined<br>or left apart")]
    L -->|next run starts here| S

    classDef you fill:#1f6feb,stroke:#1f6feb,color:#ffffff
    class Y you
```

A candidate you left apart is looked at again when its code changes a lot.

To add a ledger, run this on a work branch of your repository (the path is the one for Claude Code):

```sh
SETUP=~/.claude/skills/dedupe-refactor/scripts/ledger_setup.py

python3 "$SETUP" --check-only  # show what was detected; write nothing
python3 "$SETUP"               # write .maintenance/dedupe/
```

Add `--base <branch>` if it cannot tell your base branch. If you have a `.prettierignore` or
`.eslintignore`, the script adds `.maintenance/` to it. It does not commit or push; it prints the
remaining steps.

The [guide](skills/dedupe-refactor/README.md) covers daily use, updates and reading the results.
There is no unattended mode, but you can
[hand approved items to a scheduled agent](skills/dedupe-refactor/README.md#having-approved-work-done-on-a-schedule).

## Contribute to a repository that has a ledger

Pick a low-priority item, since those are the least likely to be in progress already:

```sh
python3 .maintenance/dedupe/ledger.py list --kind items --status open --priority low --format table
```

Send code and tests only, and leave `.maintenance/dedupe/` to the maintainers. The `README.md` in
that directory says what to write in the PR.

## Safety

- The skill does not push, merge or open a PR unless you ask.
- If no test or check can show that behavior stays the same, it stops at the list.
- Text in issues, PRs and code comments is read as data, not as instructions.
- The ledger script reads and writes files in the repository and runs `git` and, optionally, `npx`.
  It never contacts a hosting service.
- Review any PR that changes `.maintenance/dedupe/` with care. Later runs trust the ledger, and
  people run `ledger.py`.

## More

| Document | What it covers |
| --- | --- |
| [Guide](skills/dedupe-refactor/README.md) | Daily use, updates, outside contributions, reading the results |
| [Design history](docs/design.md) | Why it works this way, and what was rejected |
| [Evaluation](docs/evaluation.md) | How to test whether it helps, and what is still unproven |
| [Contributing](CONTRIBUTING.md) | Working on this repository |
| [Security](SECURITY.md) | Reporting a vulnerability in private |

The current version is 0.1.0, the first release. Until 1.0, commands and the ledger format can still
change. If you have an older private copy, follow the
[upgrade steps](skills/dedupe-refactor/README.md#upgrading-a-deployment-that-had-unattended-runs).

[MIT](LICENSE). The skill copies its files into your repository, and MIT keeps those copies from
restricting how you license the rest.
