# Duplicate-code maintenance

This directory holds the ledger of an ongoing effort to remove duplicated code from this repository,
plus a copy of the procedure and script that maintain it. The copies come from
<https://github.com/k0kishima/dedupe-refactor>.

## Files

| File | What it is |
| --- | --- |
| `ledger.json` | This repository's data: candidates, decisions and findings |
| `runs.jsonl` | This repository's data: one line of figures per run |
| `config.json`, `jscpd.json` | This repository's settings: quality gates, exclusions, limits, clone detection |
| `ledger.py` | Copy: the script that reads and writes the ledger |
| `procedure.md`, `runbook.md` | Copy: the procedure and criteria, and the steps of an unattended run |
| `README.md`, `LICENSE` | Copy: this guide and the license of the copies |
| `vendor.json` | Where the copies came from (source, version, commit) and their SHA-256 |

Do not edit the copies by hand; the next update overwrites them. Do not edit `ledger.json` or
`runs.jsonl` by hand either; only `ledger.py` writes them.

## Reading the ledger

- `D-0001`: an **item**, a candidate for consolidation with a priority and a resolution approach
  - `open`: not started
  - `pr-open`: implemented, not yet confirmed to have reached the base branch
  - `needs-decision`: waiting for a maintainer's decision
  - `done`: adopted
  - `declined`: turned down by a maintainer; not proposed again
  - `withdrawn`: dropped because verification found no grounds for consolidating
  - `stale`: the code is gone, or the withdrawal expired because the code changed
- `K-0001`: a **decision not to consolidate**, with its reason (`active`, or `expired` once overturned
  or the code has changed a lot)
- `F-0001`: a **finding** other than duplication, such as a suspected bug

## Contributing

Start from an `open` item with low priority. Unattended runs never implement those, so nobody will
overtake you; high and medium items may be implemented by the next run.

```sh
python3 .maintenance/dedupe/ledger.py list --kind items --status open --priority low --format table
```

- **Send code only.** Do not change any file in `.maintenance/dedupe/`; a maintainer updates the
  ledger. Every ledger change touches the same counters and list ends, so it would leave you resolving
  conflicts, and unattended runs act on the ledger's text, so only maintainers write it.
- **In the PR description**, give the item's ID (or say that it is not in the ledger) and the number
  of places that implemented the same thing before and after your change.
- `list` only reads. Do not run the other `ledger.py` commands; most of them write files.
- Using the AI agent skill from the URL above is optional. Changes made by hand are just as welcome.
- Before proposing something new, check it against the `declined` items and the `K-` decisions. If you
  disagree with one, open an issue saying why instead of sending a PR.

## For maintainers

After merging an outside PR, update your local base branch, create a work branch from it, and run the
following there (`ledger.py` is short for `python3 .maintenance/dedupe/ledger.py`):

```sh
ledger.py preflight --manual
ledger.py set <ID> --status pr-open --commit <SHA> --branch <branch> --sites-before <N> --sites-after <M> --reason "outside PR #<number>"
ledger.py record-run --mode manual --gates pass --scan-mode none
```

If the change is not in the ledger, `add` it before `set`. Commit `ledger.json` and `runs.jsonl` and
merge the branch; the next `preflight` turns the item into `done`. If you turn down the idea itself, not
just that PR, record it with `ledger.py set <ID> --status declined --reason "<why>"` instead.

Ledgers in pull requests from forks are never read automatically, whatever their branch is called.
`preflight` only lists the open ones that use the nightly branch prefix, under `reconcile.ignoredPrs`.

## License

The MIT License in `LICENSE` covers only the files listed under `files` in `vendor.json`. The ledger,
the run records and the settings belong to this repository and are under its own license.
