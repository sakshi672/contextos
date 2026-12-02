# Context Compiler evaluation (synthetic)

`run_eval.py` compares Context Compiler v1 with simple retrieval baselines on `corpus.json`, a **synthetic** corpus of 17 invented memories in two invented projects, with three tasks and hand-written gold labels (relevant items, required decisions and corrections, stale items, unconfirmed proposals, and irrelevant items). It is a regression and sanity check for the pipeline, not evidence about real libraries.

Run from the repository root with the local PostgreSQL database running:

```
.venv\Scripts\python.exe evaluation\compiler\run_eval.py
```

The script creates an isolated schema, seeds the corpus through the app's own functions, embeds it with the deterministic hashed bag-of-words fake embedding (`evaluation/fake_embedding.py`), runs every method five times per task, writes `results.json`, and drops the schema.

## Methods (same token budget, same token estimate: characters ÷ 4 + 12 per item)

| Method | What it pastes |
| --- | --- |
| `compiler_keyword` | Context Compiler v1 with AI off (keyword retrieval). |
| `compiler_hybrid` | Context Compiler v1 with the fake embedding for vector retrieval. |
| `keyword_topk` | Whole memories from keyword search in rank order until the budget is full. |
| `hybrid_topk` | Whole memories from hybrid search (fake embedding) in rank order. |
| `recency_topk` | Whole project memories, most recently updated first. |
| `naive_concatenation` | Whole project memories in saved order. |

## Metrics (per task, then averaged over the three tasks)

- **rel**: share of gold-relevant memories included.
- **req**: share of required decisions and corrections included.
- **irr**: number of gold-irrelevant memories included; **irr%** their share of included items.
- **stale**: superseded or outdated memories included without a "historical" label.
- **unconf**: unconfirmed AI proposals included.
- **cite**: share of included items whose citation is valid (the memory exists in the account, any passage belongs to it, and the item text comes from that memory; conflict notes only need the memory to exist). Baselines paste whole memories, so their citations are trivially valid.
- **tok**: estimated tokens; **ms**: median latency of five in-process runs including database round trips.

## Results recorded on 3 December 2026

Compiler rows were re-run after a fix that prefers a memory's saved text over a title-only match for the same memory, and keeps the earliest-saved of near-identical sources. Baseline rows are unchanged.

Hardware: AMD64 Family 23 Model 104 (12 logical CPUs), Windows 11, Python 3.13.5, PostgreSQL 17 with pgvector 0.8 in Docker on the same machine.

**Budget 250 tokens** (forces choices; the whole project is about 510 tokens):

| Method | rel | req | irr | irr% | stale | unconf | cite | items | tok | ms |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| compiler_keyword | 0.31 | 1.00 | 0.00 | 0.00 | 0 | 0 | 1.00 | 7 | 207 | 103 |
| compiler_hybrid | 0.31 | 1.00 | 0.00 | 0.00 | 0 | 0 | 1.00 | 7 | 210 | 127 |
| keyword_topk | 0.90 | 0.56 | 0.33 | 0.06 | 1.33 | 0 | 1.00 | 5.7 | 229 | 134 |
| hybrid_topk | 0.64 | 0.00 | 1.67 | 0.33 | 0 | 0 | 1.00 | 5.0 | 235 | 357 |
| recency_topk | 0.48 | 0.56 | 1.67 | 0.21 | 1 | 1 | 1.00 | 8.0 | 246 | 84 |
| naive_concatenation | 0.36 | 0.00 | 0.67 | 0.11 | 2 | 0 | 1.00 | 6.0 | 248 | 84 |

**Budget 800 tokens** (almost everything fits):

| Method | rel | req | irr | irr% | stale | unconf | cite | items | tok | ms |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| compiler_keyword | 1.00 | 1.00 | 1.33 | 0.12 | 0 | 0 | 1.00 | 12.667 | 434 | 105 |
| compiler_hybrid | 1.00 | 1.00 | 3.00 | 0.25 | 0 | 0 | 1.00 | 15 | 514 | 124 |
| keyword_topk | 1.00 | 0.56 | 1.33 | 0.11 | 1.67 | 0.67 | 1.00 | 9.7 | 379 | 128 |
| hybrid_topk | 1.00 | 0.56 | 3.00 | 0.21 | 2 | 1 | 1.00 | 14.0 | 510 | 364 |
| recency_topk | 1.00 | 0.56 | 3.00 | 0.21 | 2 | 1 | 1.00 | 14.0 | 510 | 88 |
| naive_concatenation | 1.00 | 0.56 | 3.00 | 0.21 | 2 | 1 | 1.00 | 14.0 | 510 | 86 |

## What this shows, and what it does not

- On this set the compiler always included the required decisions and corrections and never included stale items without a label or unconfirmed proposals; the baselines did both.
- **Where the compiler is worse:** at the tight budget its relevant-item coverage (0.31) is well below keyword top-k (0.90). It fell from 0.48 after the fix above, because each source item now carries its saved text rather than just a title, so fewer fit; in exchange it includes no irrelevant items at that budget. It spends the budget first on corrections, decisions, constraints, rejected alternatives, and applicable preferences, which leaves little room for source evidence. Whether that trade-off is right depends on the task and needs real-user evaluation.
- With the fake embedding at the larger budget, `compiler_hybrid` includes more irrelevant items (3.0 per task) than `compiler_keyword` (1.3) and uses more tokens: vector retrieval has no similarity floor, so every project memory becomes a candidate. A floor (or a real model) needs evaluating before enabling hybrid compilation widely.
- The keyword fallback that matches any word (used when no item matches every word) also lets broad matches such as "app" pull in irrelevant items.
- Citation validity is 1.0 for every method; for baselines that is by construction.
- Latency includes local database round trips and is only indicative for this machine.
- None of this measures downstream AI answer quality, user editing effort, or behaviour with a real embedding model or library. Do not cite these numbers as evidence of superiority.
