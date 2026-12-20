# Phase 3C Real-Corpus Integration Methodology

This package (`experiments/beyond_global_auroc/e4r_dev/corpus_integration/`)
implements a bounded-memory, shard-based global BM25 engine reusing the frozen
Phase 3B contract (`config_sha256`: `53e655cbb5a9b2d25802dda8f019070f545612debd4a2c678e309481052b563a`)
without modifying Phase 3B source or locked tests.

## Architectural Departures from Phase 3B

1. **Out-of-core passage store & bounded shards**: Rather than keeping all
   `PassageRecord` Python tuples in RAM simultaneously, Pass 1 streams raw
   Parquet row groups continuously across articles and files, storing passage
   payloads on disk in `passages.sqlite` and accumulating flat `uint32` CSR
   postings for one shard at a time (`max_passages_per_shard = 50,000` default)
   before flushing memory-mapped `.npy` shard files and calling `gc.collect()`.
2. **Global BM25 statistics across shards**: Pass 2 consolidates per-shard term
   document frequencies via SQLite disk external grouping (`vocab.sqlite`) to
   compute exact global $N$, $\text{avgdl}_{\text{global}}$, and
   $\text{IDF}_{\text{global}}(t) = \ln(1 + (N - \text{df}_{\text{global}}(t) + 0.5) / (\text{df}_{\text{global}}(t) + 0.5))$
   across the entire passage collection. Shard-local IDF is prohibited.
3. **Explicit canonical string tie-breaking**: Rather than relying on integer
   row offset order matching canonical ID order, each shard extracts all
   candidates scoring above or tied at its cutoff rank, fetches `passage_id`
   strings from `passages.sqlite`, sorts by `(-bm25_score, passage_id)`, and
   merges globally under the exact same total order across all shards.
4. **Operational safety ceilings**: Working RSS delta is capped at `<= 60%` of
   initially available RAM and free disk is floored at `>= 20%` of initial
   free disk prior to prefix and full builds.
