## What changes, and why

<!-- Link the issue if there is one. -->

## Checks

<!-- Tick what you ran. Say why for anything you skipped. -->

- [ ] `python3 -m unittest discover -s tests -v`
- [ ] `python3 -B -m unittest discover -s evaluation/project` and
      `python3 -B evaluation/probe.py evaluation/project`
- [ ] `uv run ruff format .`, `uv run ruff check .` and `uv run ty check`

## If a step of the procedure or a command changed

- [ ] `SKILL.md`, `references/ledger.md`, the guide (`skills/dedupe-refactor/README.md`) and
      `templates/deployed-readme.md` still agree
- [ ] The tests changed together with the behavior

## Before you send

- [ ] No names of private repositories, projects or people, and no local paths
