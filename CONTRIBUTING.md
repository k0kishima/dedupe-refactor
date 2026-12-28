# Contributing

## Run the tests

```sh
python3 -m unittest discover -s tests -v
```

Also run `python3 -B -m unittest discover -s evaluation/project` and
`python3 -B evaluation/probe.py evaluation/project`. Keep the external probe independent
of candidate edits. See [the protocol](docs/evaluation.md) before making quality claims.

The tests need only Python and Git. They create temporary repositories and do not use the
network. CI runs the same command on Python 3.9 and 3.12.

With [uv](https://docs.astral.sh/uv/), the same tests run in four processes. On 2026-12-28, on a
10-core Mac, this took 12 seconds instead of 35:

```sh
uv run pytest
```

Add `-n 0` to run them in one process, for example to use a debugger.

## Check the code

```sh
uv run ruff format .
uv run ruff check .
uv run ty check
```

CI runs all three, with `ruff format --check`. They cover the scripts and the tests, not
`evaluation/`: the fixture contains flaws on purpose, and the probe stays independent. `ty` checks
against Python 3.9, so it reports standard library APIs that are newer than the oldest supported
version.

Run this once per clone to have them run on every commit:

```sh
uv run pre-commit install
```

When a hook rewrites a file, the commit stops. Review the change, `git add` it and commit again. The
hooks are a convenience and can be skipped; CI is what decides.

## Scripts

- Use the standard library only, and keep the code working on Python 3.9. `dedupe_ledger.py` is
  copied into other repositories and run there, so it cannot assume that anything else is installed.
- Put the reason for a design decision in the docstring next to the code it explains. The scripts
  are read in the repositories they were copied to, where `docs/` does not exist.
- Update the tests together with the behavior they describe.

## Documents

- Write documents, code comments and commit messages in English. The trigger phrases in the
  `description` of `SKILL.md` and test data for non-ASCII input are the exceptions.
- When you change a step of the procedure, check that the procedure and guides in
  `skills/dedupe-refactor/` still agree:
  - `SKILL.md` and `references/ledger.md`: procedure and criteria, bundled into `procedure.md`
  - `README.md`: the guide for people
  - `templates/deployed-readme.md`: the guide placed in target repositories (a test checks that
    every command it shows is one the ledger script accepts)
- Give every guardrail its reason, in a sentence or two. "Do not do X" without a reason gets
  relaxed later by someone who means well.
- When a measurement or an incident is that reason, keep the date and the numbers, but describe the
  project by size and kind ("a TypeScript monorepo of about 73,000 lines"). Do not write the names
  of private repositories, projects or people, or local paths. The numbers support the rule; the
  names do not.
- Record the course of larger decisions, including the alternatives that were rejected, in
  [docs/design.md](docs/design.md).
