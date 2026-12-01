# Benchmark results

25 questions · generator = MODEL_STRONG (`gpt-6-sol`) · judge = same model, judge cost excluded

prices (USD per 1M tokens in / out, as recorded per row): strong 2 / 10 · fast 0.1 / 0.5

| system | accuracy | gold-page recall | latency (s) | LLM calls | tokens in / out | cost / q (USD) | errors |
|---|---|---|---|---|---|---|---|
| closed_book | 32% | 0% | 4.49 | 1.0 | 51 / 331 | 0.0034 | 0 |
| flat | 80% | 93% | 1.95 | 1.0 | 999 / 63 | 0.0026 | 0 |
| agentic | 88% | 92% | 4.02 | 2.2 | 1943 / 194 | 0.0024 | 0 |
| wiki | 66% | 68% | 1.75 | 1.0 | 1227 / 73 | 0.0032 | 0 |
| graph | 54% | 64% | 1.73 | 1.0 | 2602 / 61 | 0.0058 | 0 |
| hybrid | 88% | 98% | 1.92 | 1.0 | 2814 / 67 | 0.0063 | 0 |

## Accuracy by question type

| type | closed_book | flat | agentic | wiki | graph | hybrid |
|---|---|---|---|---|---|---|
| aggregation (n=2) | 0% | 75% | 100% | 50% | 75% | 75% |
| conflict (n=1) | 0% | 50% | 50% | 100% | 50% | 50% |
| cross_component (n=3) | 33% | 83% | 100% | 33% | 67% | 100% |
| multi_hop (n=4) | 50% | 88% | 88% | 88% | 38% | 88% |
| single_hop (n=13) | 31% | 85% | 92% | 62% | 46% | 88% |
| unanswerable (n=2) | 50% | 50% | 50% | 100% | 100% | 100% |

## One-off indexing cost

| index | LLM calls | tokens in / out | LLM time (s) | cost (USD) |
|---|---|---|---|---|
| wiki | 132 | 197826 / 65181 | 668.0 | 0.3749 |
| graph | 110 | 116017 / 74668 | 628.4 | 0.9787 |

## Per-question scores

| id | type | closed_book | flat | agentic | wiki | graph | hybrid |
|---|---|---|---|---|---|---|---|
| q01 | single_hop | 0.0 | 1.0 | 1.0 | 1.0 | 1.0 | 1.0 |
| q02 | single_hop | 0.0 | 1.0 | 1.0 | 1.0 | 1.0 | 1.0 |
| q03 | single_hop | 0.5 | 1.0 | 1.0 | 1.0 | 0.5 | 0.5 |
| q04 | single_hop | 0.5 | 1.0 | 1.0 | 0.5 | 0.0 | 1.0 |
| q05 | single_hop | 0.0 | 1.0 | 1.0 | 1.0 | 0.0 | 1.0 |
| q06 | multi_hop | 1.0 | 1.0 | 1.0 | 1.0 | 0.0 | 1.0 |
| q07 | aggregation | 0.0 | 0.5 | 1.0 | 1.0 | 0.5 | 0.5 |
| q08 | single_hop | 0.5 | 1.0 | 1.0 | 1.0 | 1.0 | 1.0 |
| q09 | cross_component | 0.0 | 0.5 | 1.0 | 0.0 | 1.0 | 1.0 |
| q10 | cross_component | 0.5 | 1.0 | 1.0 | 0.0 | 1.0 | 1.0 |
| q11 | conflict | 0.0 | 0.5 | 0.5 | 1.0 | 0.5 | 0.5 |
| q12 | single_hop | 0.5 | 0.5 | 0.5 | 0.5 | 0.5 | 0.5 |
| q13 | single_hop | 0.0 | 0.5 | 1.0 | 0.5 | 1.0 | 1.0 |
| q14 | cross_component | 0.5 | 1.0 | 1.0 | 1.0 | 0.0 | 1.0 |
| q15 | single_hop | 0.5 | 1.0 | 1.0 | 0.0 | 1.0 | 1.0 |
| q16 | single_hop | 0.0 | 0.5 | 1.0 | 0.5 | 0.0 | 1.0 |
| q17 | multi_hop | 0.5 | 1.0 | 1.0 | 1.0 | 0.0 | 1.0 |
| q18 | multi_hop | 0.0 | 0.5 | 0.5 | 0.5 | 0.5 | 0.5 |
| q19 | single_hop | 0.5 | 1.0 | 1.0 | 0.5 | 0.0 | 0.5 |
| q20 | single_hop | 0.5 | 1.0 | 1.0 | 0.0 | 0.0 | 1.0 |
| q21 | aggregation | 0.0 | 1.0 | 1.0 | 0.0 | 1.0 | 1.0 |
| q22 | single_hop | 0.5 | 0.5 | 0.5 | 0.5 | 0.0 | 1.0 |
| q23 | multi_hop | 0.5 | 1.0 | 1.0 | 1.0 | 1.0 | 1.0 |
| q24 | unanswerable | 1.0 | 1.0 | 1.0 | 1.0 | 1.0 | 1.0 |
| q25 | unanswerable | 0.0 | 0.0 | 0.0 | 1.0 | 1.0 | 1.0 |

Prices come from PRICE_* in .env at run time (placeholders unless you set them); indexing cost is priced when the index is built. Latency = max(wall time, recorded LLM time): cache hits replay the original call latency.
