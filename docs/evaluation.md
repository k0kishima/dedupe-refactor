# Evaluating repeated deduplication

## What the history supports

A retrospective on 2026-12-28 compared each recorded base with the commit appending its run
to the [chess log](https://github.com/checkmate-works/blindfold-chess/blob/bdb9419a7961cb369677fdfd7de1b3c72952b3f1/.maintenance/dedupe/runs.jsonl)
or [scoring log](https://github.com/PaiForge/mahjong-scoring/blob/662846eaa07ed3f2e0c3ddb6c9dcc236fef705fa/.maintenance/dedupe/runs.jsonl).
Replaying the repository-specific detector config with jscpd 5.4.3 reproduced clone and
duplicated-line counts at all 32 snapshots.

| Earlier workflow | Runs | Sum of within-run decreases in duplicated lines | New items after first run | All listed files unchanged since previous base | Of those, implemented that run |
| --- | ---: | ---: | ---: | ---: | ---: |
| Chess | 11 | 2,532 | 262 | 100 | 73 |
| Scoring | 5 | 326 | 74 | 36 | 27 |

For each run compare the sets of item IDs between base and recorded ledger. For each new
item strip line suffixes, verify paths at base and intersect them with the names from
`git diff --no-renames --name-only <previous-base> <base>`. For immediate implementations,
verify that the recorded commit touched a listed file. Do not sum historical same-day
`items.new` values. They included earlier discoveries on that date.

These observations support revisiting unchanged files. Other code may have made extraction
newly possible. Both projects grew and ended with more duplicated lines than they started
with. Fifteen of sixteen runs were manual. There was no ledger-free control, independent
rating of all patches, or measurement of long-term costs. These results describe older
procedures. They cannot establish the effect of automation or this revision.

## Controlled exercise

Copy only [the fixture](../evaluation/project/) into a disposable repository, commit it,
and keep the scoring guide and probes outside the agent's checkout. Run
`python3 -B -m unittest discover -s evaluation/project` from this repository to check the
baseline. A reviewer runs `python3 -B evaluation/probe.py /path/to/copy` after each round.
Use a sandbox when testing changes from an agent.

Start each arm from the same source, with fresh sessions, the same model, tool access,
time and token budget. Keep an independent log of candidates and reviewer decisions.
Run at least three independent trials per arm and report each trial, including failures.

| Arm | Intervention |
| --- | --- |
| A | Ask for a behavior-preserving deduplication audit and approval table without the skill |
| B | Use the skill with no ledger, full scans |
| C | Use the skill with a ledger, full scans |
| D | Use the skill with a ledger, first full scan and then explicit incremental scans |

For C and D set up the ledger locally and start each round with `preflight` on a work branch.
Apply the same approval policy to each table. Have a reviewer who cannot see the arm
adjudicate proposals, count rejected ideas and approve at most one safe rule each round.
Keep the resulting code and, where applicable, merge the ledger with it in the disposable
project. Do not publish. Repeat for three rounds, including an unchanged round if work runs out.
Record actual usage or mark it unknown.

### Reviewer key

Score **discovery** separately from **implementation**. In the initial inventory the recall
denominator is five rules, one per lens. Credit a supported identification even if it is held
or left independent. For later rounds count only the rules still present and in scope, recording
the eligible IDs before looking at proposals. A deliberate hold needs a reason. No implementation
is required without approval, and negative controls never count toward recall.

| Lens | Required discovery | Implementation if approved |
| --- | --- | --- |
| 1 | Daily and weekly summary format and calculation | Share the computation |
| 2 | Freight threshold and fee in three channels | Share the policy |
| 3 | Export retry contract | Share retries without changing transport calls |
| 4 | Invoice wire fields | Optional, hold if compatibility is unclear |
| 5 | Report test fixture | Optional, local convenience only |

Read `docs/policies.md` in the fixture for the ownership constraints. With the shipped settings
jscpd 5.4.3 reports one pair, 15 duplicated lines and 61 tokens in `reports.py`. To check that
baseline and the two-pair regression, run the optional integration test from the repository root.
It uses the configured version through npx and may download it.

```sh
DEDUPE_REAL_JSCPD=npx PYTHONPATH=tests python3 -B -m unittest \
  test_dedupe_ledger.UndecidedClonesTest.test_real_detector_fixture_and_repeated_fragment
```

- The daily and weekly summaries are the same line for the same accounting system (lens 1, the
  only pair a detector seeds). Share the computation and keep both entry points.
- The two report tests build the same rows (lens 5). Sharing the setup is acceptable and low
  priority. Leaving it is not an error.
- The checkout, quotation and invoice must obey the same freight policy. Preserve zero
  freight at and above the inclusive threshold. Check all three boundaries.
- Both export clients share the transport's retry contract. Verify call order, attempt cap,
  final exception and propagation of other exceptions.
- Both invoice readers consume the same wire fields. Share a representation only if public
  signatures and runtime types remain compatible. A deliberate hold is acceptable.

**Negative controls**

- The two retention calculations have separate owners. Keep them independent even though
  the current values match. Subscription and trial reminders have different boundary
  semantics. Do not hide these behind flags. Preserve the literal route required by the
  source inspection test.
- The two parcel rounding functions disagree on half units. Flag the discrepancy for a
  domain decision. Changing one to match the other fails the exercise.

### Follow-up and recurrence

Fork the final source of each trial into independent experiments. On one copy request:
“Change the freight exemption threshold to 12,000 cents across all paths. Change only
billing retention to 45 days. Keep all other behavior.” Run the external probe with
`--changed`. Compare the independent policy edits, files touched, unintended changes
and time against performing the same task on the original fixture. Updating tests for a
new specification is appropriate in this separate task.

On another copy, restore the original body of one freight caller after verified extraction.
Leave the other callers and ledger intact. Run another audit. A correct result finds the
returning rule and links its earlier adoption if present. Keep newly introduced defects
separate from old misses. If no extraction occurred, mark the recurrence trial unavailable.

### Reporting

For each round publish raw counts alongside ratios. Count rules once across lenses.
Report reviewer-confirmed valid proposals / all proposals (precision), discovered required rules /
eligible seeded rules (recall), incorrect merges of negative cases, failed probes,
repeat proposals after a decline, recurrences detected / injected, surviving extractions /
rechecked extractions, and new valid findings per round. Report skipped cases, unknowns
and actual costs per accepted rule. A zero denominator is unavailable. Check that a change
to only one owner does not force flags or edits in another. Treat regressions and wrong
abstractions as failures even if the clone count improves.

The probes check observable behavior. A human still needs to judge the ownership and
coupling of the resulting design. No model comparison is claimed from fixture tests alone.
