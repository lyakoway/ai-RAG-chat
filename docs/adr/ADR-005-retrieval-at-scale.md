# ADR-005: Hybrid retrieval beyond the demo scale

- **Status:** Accepted — fusion now includes BM25-only hits; BM25 cache is
  generation-invalidated. The hybrid-vs-BM25 rank-1 gap at scale is measured
  and documented, not solved.
- **Date:** 2026-12-28
- **Deciders:** project maintainer
- **Method:** measure → change → measure. Every number below has an artifact
  in `results/` (`*_retrieval_all_scale_*.json`, 8 runs: N = 0/20/100/500 ×
  before/after, 47 golden queries, 3 repeats each).

## Context

The demo corpus is 12 chunks (6 files). Two audit facts questioned how the
retrieval stack behaves beyond that scale:

- **F16** — `_fuse_with_bm25` dropped every BM25-only hit that was outside
  the vector candidate pool ("they would need a second Chroma lookup").
- **F17** — the BM25 index was cached by collection size alone: replacing a
  chunk (delete + add) kept the size unchanged and left a stale index; the
  candidate filter also did one Chroma `get` per candidate (N + 1).

Setup: a deterministic distractor generator (`benchmarks/distractors.py`,
realistic RU/EN texts banned from containing corpus facts and topics, 3
paragraphs per document) adds N irrelevant documents through the production
ingestion path into one workspace.

## Measurements (before the fix)

| N | chunks | dense R@1 | BM25 R@1 | hybrid R@1 | hybrid R@3 | hybrid MRR@5 |
|---:|---:|---|---|---|---|---|
| 0 | 12 | 0.532 | 0.872 | 0.872 | 0.979 | 0.926 |
| 20 | 78 | 0.532 | 0.915 | 0.872 | 0.936 | 0.904 |
| 100 | 337 | 0.511 | 0.915 | 0.830 | 0.957 | 0.890 |
| 500 | 1621 | 0.340 | 0.915 | 0.532 | 0.617 | 0.571 |

Escalation criterion from the plan is met at N=100: **hybrid (0.830) is below
pure BM25 (0.915)**, and at N=500 hybrid collapses to 0.532 while BM25 holds
0.915. Mechanism: the vector candidate pool (20 candidates) fills with dense
neighbors of the distractor noise, the target document survives only in the
BM25 ranking — and the old fusion dropped exactly those hits. Latency columns
are recorded but were taken on a loaded machine (loadavg 25–35, saved in each
artifact's `env.system`); quality metrics are load-independent.

## Decision

1. **Pull BM25-only hits into the fused ranking** (Stage 11.4): ids from the
   lexical ranking that are absent from the vector pool are fetched with one
   Chroma `get(ids=…, where={"workspace_id": …})` — the workspace `where` is
   mandatory; isolation of the hybrid path previously relied on dropping
   these hits, and now it is enforced by the filter (tested: a chunk of
   another workspace with an exact query match does not appear). Pulled hits
   carry `score=None` (no vector score to fake) and are ordered by the fused
   rank.
2. **BM25 cache by (collection size, generation)** (Stage 11.5):
   `invalidate_bm25()` is called from `add_document_chunks` and
   `delete_document`; replacing a chunk with the same collection size now
   rebuilds the index. Candidate filtering reads metadata from the snapshot —
   no per-candidate lookups (≤ 2 `get` calls per search, tested).
3. **No changes to `rag.py`, RRF weights or the candidate count** — anything
   that changes production ranking requires its own measured experiment; this
   stage's production diff is limited to "include what lexical search already
   found" and "rebuild the index when contents change".

## Consequences (after the fix)

| N | hybrid R@1 (before → after) | hybrid R@3 (before → after) | hybrid MRR@5 (before → after) |
|---:|---|---|---|
| 0 | 0.872 → 0.872 | 0.979 → 0.979 | 0.926 → 0.926 |
| 20 | 0.872 → 0.872 | 0.936 → 0.936 | 0.904 → 0.904 |
| 100 | 0.830 → 0.830 | 0.957 → **1.000** | 0.890 → 0.904 |
| 500 | 0.532 → 0.511 | 0.617 → **0.957** | 0.571 → **0.738** |

- The demo corpus is unchanged bit-for-bit (`compare.py --fail-on-regression`
  against the N=0 pair: **0 regressions, 21 improvements** — the improvements
  are latency fields from the N+1 fix).
- The acceptance bar holds: hybrid Recall@1 on the demo corpus after the
  change is 0.8723 (bar: ≥ 0.8718).

## Limitations

- **Hybrid Recall@1 stays below pure BM25 at scale** (0.511 vs 0.915 at
  N=500): when dense retrieval is swamped by noise, its noisy top hits still
  win the RRF tie against the lexical rank-1 hit (both score 1/(k+1); dense
  is inserted first). The fix restored the target document to the ranking
  (R@3 +34 p.p. at N=500) but not to rank 1. A score-aware fusion (lexical
  weight above dense for exact matches) is the obvious next experiment; it is
  **not** implemented here — it changes production ranking and needs its own
  before/after run.
- Dense-only degrades steeply at scale (R@1 0.532 → 0.277 at N=500): this is
  why the lexical channel exists (ADR-001).
- Latency in the artifacts was measured under system load (loadavg 25–35):
  use it only for before/after deltas of the same run pair, not against the
  2026-10-22 idle-machine numbers.
- `rank_bm25.BM25Okapi` gives a negative IDF on a single-document corpus — a
  known library quirk, guarded in tests by keeping the fixture corpus at
  six chunks.

## Evidence

- Scale runs: `results/*_retrieval_all_scale_{0,20,100,500}_{before,after}.json`
  (8 runs; `env.corpus` records distractor count and chunk count, `env.system`
  records loadavg/swap at run time).
- Demo-corpus regression check: `benchmarks/compare.py --fail-on-regression`
  (console output, 107 fields matched, 0 regressions).
- Tables: `benchmarks/scale_report.py`.
- Tests: `tests/test_distractors.py`, `tests/test_bm25_fusion.py`.
