# Docs index

- [benchmark.md](benchmark.md) — methodology and results of every benchmark.
- [reproduce.md](reproduce.md) — commands to reproduce the numbers (EN + RU).
- [migration-plan.md](migration-plan.md) — workspace isolation migration.
- [report-mws-ai.md](report-mws-ai.md) — the MWS AI application report.
- [claims.json](claims.json) — document-to-artifact number claims, audited by
  `backend/benchmarks/doc_audit.py` (red test on any mismatch).
- [roadmap-strengthening.md](roadmap-strengthening.md) — the internal
  hardening plan with per-stage results (not part of the portfolio narrative).

## ADR

| ADR | Decision | Status |
|---|---|---|
| [ADR-001](adr/ADR-001-hybrid-retrieval.md) | Hybrid retrieval (BM25 + RRF) instead of dense-only | Accepted |
| [ADR-002](adr/ADR-002-no-cross-encoder-reranker.md) | No cross-encoder reranker | Rejected with evidence |
| [ADR-003](adr/ADR-003-workspace-isolation.md) | Workspace isolation (SQL + Chroma scoping) | Accepted |
| [ADR-004](adr/ADR-004-citation-prompt-strategy.md) | Citation prompt strategy — production keeps V0 | Accepted-with-V0 |
| [ADR-005](adr/ADR-005-retrieval-at-scale.md) | Hybrid retrieval beyond the demo scale | Accepted (fusion fix); rank-1 gap documented |

ADR-006 (prompt-injection defense) will be recorded when the injection gate
runs — the tooling is ready, the run is blocked on the provider balance.
