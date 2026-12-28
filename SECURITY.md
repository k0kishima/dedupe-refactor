# Security

## Report a vulnerability

Use GitHub's private reporting: on the repository page, open **Security**, then **Report a
vulnerability**. Do not open a public issue or pull request for it. `ledger.py` is copied into other
repositories and run there, so a public report would reach those copies' users before a fix does.

Include:

- the commit of this repository you tested (or the `commit` in the `vendor.json` of a deployed copy)
- the steps or the input that trigger the problem
- what happens, and what an attacker gains from it

One person maintains this project. Expect a first reply within a week.

## Supported versions

Only the latest commit on `main` is supported. There are no releases yet, so there is no older
version that receives fixes. A deployed copy gets a fix when it is updated with
`ledger_setup.py --update`.

## What counts

The [Safety section of the README](README.md#safety) states what the skill and its scripts are meant
to do. A way to make them do more than that is a vulnerability. Examples:

- the ledger script or the setup script writes outside the repository it runs in, or outside the
  state directory it was given
- content of a repository (a file name, `config.json`, `jscpd.json`, a ledger row) makes a script run
  a command other than `git` and `npx`, or run them with arguments an attacker controls
- a script contacts a network service by itself
- a step of the procedure makes an agent follow text from an issue, a pull request or a code comment
  as an instruction

## What does not count

- A problem in the agent that runs the skill, or in jscpd, Git or Python. Report it to that project.
- A change that needs write access to `.maintenance/dedupe/` in the target repository. Later runs
  trust the ledger, and people run `ledger.py` from that directory, so whoever can change it is
  already trusted. This is why the README asks for careful review of pull requests that touch it.
