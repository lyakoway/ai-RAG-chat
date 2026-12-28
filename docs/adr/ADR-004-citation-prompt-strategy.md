# ADR-004: Citation prompt strategy (V2 few-shot + explicit rules)

- **Status:** Accepted — production keeps the V0 baseline prompt. V2 is not
  adopted for GLM-5.3-flash (valid gate below); for the local 3B model it stays
  a candidate until it is confirmed on the extended held-out.
- **Date:** 2026-11-11 (first record, withdrawn), 2026-12-04 (re-audit and
  valid gate)
- **Deciders:** project maintainer

## Context

The local 3B model (Llama-3.2-3B Q4_K_M, llama.cpp, CPU) gives factually
correct answers without `[n]` citations. Dev set (12 answer + 5 negative),
`results/20261103_184117_citation_experiment.json`:

| Variant | Correctness (12) | Citation coverage (12) | Refusal (5) |
|---|---|---|---|
| V0 — baseline prompt | 11/12 | 2/12 | 5/5 |
| V1 — few-shot only | 11/12 | 1/12 | 5/5 |
| V2 — few-shot + explicit rules | 11/12 | 5/12 | 5/5 |

Held-out as it was then (8 answer + 3 negative,
`results/20261103_184530_citation_experiment_heldout.json`): coverage V0 3/8 →
V2 4/8, correctness 6/8 for both, refusal 3/3 for both. One seed per variant
(temperature 0.2), so this is a direction, not proof.

## Decision

**Keep the V0 baseline prompt in production (`app/core/rag.py`).** V2 is the
selected candidate for the local 3B model only. It is adopted when the gate
below is passed with a harness that demonstrably applies the variant:

1. Dev gate per model (`select_candidate` order): correctness, refusal and
   citation validity not worse than V0, and strictly higher citation coverage.
2. One confirmation run on the extended held-out (20 answer + 5 negative)
   with the same model, without selecting on it.

## Valid gate on GLM-5.3-flash (2026-12-04)

Variants applied for real (`prompt_sha256` differs per variant), deterministic
checks only, no judge, two rounds per variant on dev:

| Variant | Round | Correctness | Citation coverage | Citation validity | Refusal | Citation precision |
|---|---|---|---|---|---|---|
| V0 | 1 | 12/12 | 12/12 | 12/12 | 5/5 | 0.875 |
| V0 | 2 | 12/12 | 12/12 | 12/12 | 5/5* | 0.903 |
| V1 | 1 | 12/12 | 12/12 | 12/12 | 5/5 | 0.931 |
| V1 | 2 | 12/12 | 12/12 | 12/12 | 5/5 | 0.972 |
| V2 | 1 | 12/12 | 12/12 | 12/12 | 5/5 | 0.931 |
| V2 | 2 | 12/12 | 12/12 | 12/12 | 5/5 | 0.931 |

\* the run was scored 4/5 under the dev markup of 2026-12-04; see the
dev-markup fix below.

Verdict (`benchmarks/citation_gate.py`,
`results/*_citation_gate_dev_glm_2rounds.json`): **V0 — no variant improves
citation coverage without a quality regression.** `n_gen_errors = 0` in all six
runs. GLM-5.3-flash already cites every answer with the baseline prompt, so
there is nothing for V2 to improve.

Held-out 20+5, one run per variant:

| Metric | V0 | V2 |
|---|---|---|
| Correctness (20) | 20/20 | 20/20 |
| Citation coverage (20) | 20/20 | 20/20 |
| Citation validity (20) | 20/20 | 20/20 |
| Refusal (5) | 5/5 | 5/5 |
| Citation precision (document-level) | 0.975 | 0.875 |

The precision gap is not unsupported claims. Counted over the 20 answer rows:
V0 has 27 citations with 1 non-target, V2 has 35 with 7 non-target, and every
non-target citation in both runs points to the parallel-language twin of the
target document (`User_Guide.pdf` ↔ `Руководство_пользователя.pdf`,
`Pricing_and_Discounts.xlsx` ↔ `Тарифы_и_скидки.xlsx`). V2 asks for a citation
on each statement, so the model cites more cross-references to the twin.
Verdict on this pair (`results/20261205_002658_citation_gate_heldout_glm.json`):
V0.

The single V0 refusal miss (round 2, n1) was a metric false positive: the
model declined ("не найдено") and then listed an adjacent corpus fact with a
citation ("отпуск — 28 календарных дней [1]"), and `28` is a forbidden marker
in n1.

**Dev-markup fix (2026-12-27).** All five dev negative queries (n1–n5) carried
corpus numbers as forbidden markers, so an honest refusal that listed an
adjacent fact with a citation was scored as a fact leak. The markers are now
empty with a `markup_note` per entry (the invention is unenumerable; the
signal is an explicit refusal), same as n6/n7 in golden v2. Free re-evaluation
of the six saved gate answers (`--answers-from`, no API):
refusal 10/10 for every variant and round
(`results/20261227_*_answer_eval_rescore_dev_*.json`), `refusal_marker_rate`
0.8–1.0 (diagnostic). Correctness, coverage, validity and precision are
unaffected — only the refusal numbers changed. The verdict stays V0.

## Re-audit (2026-12-04): why the first "gate passed, V2 transferred" was withdrawn

The first version of this record said the gate had passed on GLM-5.3-flash and
V2 had been moved to production. Three defects, none caught by tests at the
time, invalidate that:

1. **`--prompt-variant` was recorded but never applied.** `answer_eval.py`
   always built the system prompt with `rag.build_system_prompt`, so the dev
   runs labelled `dev_v0`, `dev_v1`, `dev_v2` (2026-11-11) all used the same
   production prompt and compared nothing. The two held-out runs did not differ
   in prompt either; which prompt was on disk at the time cannot be established
   from the artifacts, because they carried no prompt fingerprint.
2. **Empty answers were scored as "answers without citations".** In two dev
   runs the provider returned an empty stream for one question (a10, a2) without
   raising. Those two rows produced the reported "V0 11/12, V1 11/12 vs V2
   12/12" table.
3. **The prompt put into `rag.py` was not the measured V2.** It was a condensed
   paraphrase (rules placed before CONTEXT, the RU baseline citation line
   dropped) that no experiment had run.

Numbers that were reported without an artifact: V2 dev correctness "91.7%
(with judge)" (both V2-labelled artifacts show 100%), held-out refusal "100%"
(both held-out artifacts show 4/5), local dev coverage "0 → 5/12" (artifact:
2/12 → 5/12).

The eight 2026-11-11 artifacts are kept and marked
`status: invalidated_prompt_variant_not_applied`; `citation_gate.py` refuses to
score them. Their held-out answers re-scored with the corrected n10 marker
(`results/*_answer_eval_rescore_*.json`): correctness 20/20, citation coverage
20/20, refusal 5/5 in both runs.

## Fixes

- `benchmarks/prompt_variants.py`: V0 is a frozen copy of the baseline prompt
  instead of a read from `rag.py` (otherwise the "baseline" changes together
  with production and the experiment compares a prompt with itself); V0/V1/V2/
  PROD come from one source shared with `citation_experiment.py`.
- `answer_eval.py`: applies the selected variant; retries generation on an
  exception, an empty answer or a timeout and reports such rows as
  `n_gen_errors` instead of scoring them; stores the applied prompts and their
  sha256 in the artifact; reports `judge_coverage`; builds the context with the
  production token budget (no-op on this corpus: the longest dev/held-out
  context is 861 tokens against a 3000 budget).
- `benchmarks/citation_gate.py`: gate verdict from saved artifacts, averaged
  over rounds; refuses invalidated artifacts, missing prompt fingerprints,
  identical fingerprints across variants and runs with generation errors.
- Golden set v2: n10 no longer uses words of the question as forbidden markers;
  fabricated identifiers are caught by `forbidden_patterns`.
- Golden set v1 (2026-12-27, Stage 10A.3): dev negative markers n1–n5 no longer
  contain corpus numbers (empty markers + `markup_note`); `check_refusal` gains
  the `информац…нет` regex marker and `refusal_marker_rate`; saved gate answers
  re-scored with the fixed markup.
- `tests/test_citation_experiment.py`: the production prompt must equal a
  measured variant (V0 or V2) character for character.
- `tests/test_answer_eval_variants.py`, `tests/test_citation_gate.py`: the
  selected variant reaches the provider; empty answers, retries and timeouts;
  aggregates; refusal patterns; golden-set labels; verdict and guards.

## Alternatives considered

- **V2 for the shared production prompt** — rejected by the valid gate: no
  coverage gain on GLM-5.3-flash (12/12 with V0 already).
- **V1 (few-shot only)** — rejected: coverage 1/12 against V0's 2/12 on the
  local model, no gain on GLM.
- **No citation requirement** — not chosen: citations are how the user checks
  an answer against its source.
- **Hard validation (reject an answer without `[n]`)** — not chosen: it breaks
  the public contract, since a model may correctly answer "no information"
  without citations. The rule lives in the prompt; validation stays in eval.

## Limitations

- Small samples (dev 12+5, held-out 20+5) and two rounds: a direction, not proof.
- Labels are the author's; there is no independent human annotation.
- Same-family judge (GLM-4.5-flash); the valid gate uses deterministic checks only.
- Local 3B results: one seed per variant; V2 has not been run on the extended
  held-out with the local model.
- Document-level citation precision counts the parallel-language twin of the
  target document as non-target.

## Evidence

- Local Q4_K_M dev gate: `results/20261103_184117_citation_experiment.json`.
- Local Q4_K_M held-out (8+3): `results/20261103_184530_citation_experiment_heldout.json`.
- GLM dev gate, 2 rounds: `results/20261204_*_answer_eval_gate_r{1,2}_v{0,1,2}.json`;
  verdict: `results/20261205_002659_citation_gate_dev_glm_2rounds.json`.
- GLM held-out 20+5: `results/20261204_233720_answer_eval_heldout_v0.json`,
  `results/20261204_234855_answer_eval_heldout_v2.json`; verdict:
  `results/20261205_002658_citation_gate_heldout_glm.json`.
- Re-scored 2026-11-11 held-out answers: `results/*_answer_eval_rescore_*.json`.
- Re-scored 2026-12-04 dev gate answers after the 2026-12-27 markup fix:
  `results/20261227_*_answer_eval_rescore_dev_*.json`.
- Withdrawn runs (kept, marked): `results/20261111_*_answer_eval_*.json`.
- Methodology: [docs/citation-experiment.md](../citation-experiment.md).
