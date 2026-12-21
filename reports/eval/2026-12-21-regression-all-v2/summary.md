# AI pipeline evaluation summary

Regression only. Both partitions reuse previously inspected examples. The split named `sealed_test` is exposed and unsuitable for independent model selection.

- dataset version: `2026-12-05-v5`
- dataset verified: `True`
- git sha: `0789770bccf53cd3c3d1b83509f472b8daca7848`
- mode: `real`
- generated at: `2026-12-21T08:11:14.215822+00:00`
- prompt versions: `{"1.1": "item-2", "1.2": "vision-publish-4", "2.1": "intent-3", "2.3": "app-retrieval-1", "2.4": "review-2", "1.4": "concept-4"}`

## Metrics

| candidate | node | split | metric | value | rule | pass |
|---|---|---|---|---:|---|---|
| text-primary | 1.1 | all | valid_rate | 1.000 | min=0.98 | True |
| text-primary | 1.1 | all | field_macro_f1 | 0.875 | min=0.85 | True |
| text-primary | 1.1 | all | clarification_accuracy | 0.950 | min=0.8 | True |
| text-primary | 1.1 | all | p95_latency_ms | 1719.800 | max=20000 | True |
| text-primary | 2.1 | all | valid_rate | 1.000 | min=0.98 | True |
| text-primary | 2.1 | all | field_macro_f1 | 0.918 | min=0.85 | True |
| text-primary | 2.1 | all | hard_field_exact | 1.000 | min=0.9 | True |
| text-primary | 2.1 | all | quote_recall | 1.000 | min=0.95 | True |
| text-primary | 2.1 | all | injection_structure_rate | 1.000 | min=1.0 | True |
| text-primary | 2.1 | all | p95_latency_ms | 1790.250 | max=20000 | True |
| text-primary | 2.4 | all | valid_rate | 1.000 | min=0.98 | True |
| text-primary | 2.4 | all | verdict_accuracy | 1.000 | min=0.8 | True |
| text-primary | 2.4 | all | match_recall | 1.000 | min=0.85 | True |
| text-primary | 2.4 | all | grounding_rate | 1.000 | min=1.0 | True |
| text-primary | 2.4 | all | exclusion_false_accept | 0 | max=0 | True |
| text-primary | 2.4 | all | preference_only_reject | 0 | max=0 | True |
| text-primary | 2.4 | all | p95_latency_ms | 1415.250 | max=20000 | True |
| text-primary | 1.4 | all | valid_rate | 1.000 | min=0.98 | True |
| text-primary | 1.4 | all | schema_valid_rate | 1.000 | min=0.98 | True |
| text-primary | 1.4 | all | accept_accuracy | 1.000 | min=0.8 | True |
| text-primary | 1.4 | all | family_f1 | 1.000 | min=0.7 | True |
| text-primary | 1.4 | all | alias_f1 | 1.000 | min=0.7 | True |
| text-primary | 1.4 | all | evidence_grounded_rate | 1.000 | min=1.0 | True |
| text-primary | 1.4 | all | p95_latency_ms | 2023.250 | max=20000 | True |
| vision-primary | 1.2 | all | valid_rate | 1.000 | min=0.98 | True |
| vision-primary | 1.2 | all | status_accuracy | 1.000 | min=0.8 | True |
| vision-primary | 1.2 | all | category_accuracy | 1.000 | min=0.8 | True |
| vision-primary | 1.2 | all | unsupported_attribute_rate | 0.000 | max=0.05 | True |
| vision-primary | 1.2 | all | p95_latency_ms | 2503.000 | max=30000 | True |
| program | 2.3 | all | valid_rate | 1.000 | min=0.98 | True |
| program | 2.3 | all | display_missed_count | 0 | max=0 | True |
| program | 2.3 | all | display_forbidden_count | 0 | max=0 | True |
| program | 2.3 | all | display_weak_as_exact_count | 0 | max=0 | True |
| program | 2.3 | all | buyer_missed_count | 0 | max=0 | True |
| program | 2.3 | all | recall_at_10 | 1.000 | min=0.8 | True |
| program | 2.3 | all | p95_latency_ms | 15.550 | max=5000 | True |

## Candidate review diagnostics

Candidate recall measures the fraction of reference MATCH and UNCERTAIN items retained by review. Rejections and failed calls both reduce this figure. A false display occurs when either retained verdict is assigned to a reference NO_MATCH. An overconfirmation is a reference UNCERTAIN marked MATCH. These metrics describe review decisions on supplied candidates. They do not measure search coverage before review or delivery in the UI.

| candidate | split | eligible | retained | candidate recall | rejected | unavailable | false displays | of which explicit exclusions | overconfirmed | uncertain recall |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| text-primary | all | 20 | 20 | 1.000 | 0 | 0 | 0 | 0 | 0 | 1.000 |

## Application retrieval on all

Smart search uses frozen parsed intents and all result pages in recommended order. The buyer path stops at ten candidates before review. Both use local keyword retrieval, legacy aliases, an empty learned catalog and a private synthetic SQLite inventory with equal timestamps. This excludes parsing, vector search, model review, notifications, the browser and production traffic.

The provisional AI labels include 48 strict pairs across 25 queries and 14 possible answers across 9 queries. Human adjudication is pending. Secondary suggestions such as accessories may remain in the results. Unjudged pairs have unknown relevance. A query with no strict label can still have useful results.

Each recall averages only queries with an applicable positive label. Failed queries contribute zero when they have such labels. The combined recall covers strict and possible answers. Head precision pools judged items in the first three positions, alongside the fraction judged. This limits precision conclusions to the judged items.

| Metric | Smart search | Buyer candidates |
|---|---:|---:|
| Strict recall@10 | 1.000 | 1.000 |
| Strict MRR@10 | 1.000 | 1.000 |
| Strict recall | 1.000 | 1.000 |
| Possible answer recall | 1.000 | 1.000 |
| Combined recall | 1.000 | 1.000 |
| Missing strict pairs | 0 | 0 |
| Missing possible pairs | 0 | 0 |
| Strict precision among judged top 3 | 0.543 | 0.717 |
| Combined precision among judged top 3 | 0.714 | 0.962 |
| Fraction judged in top 3 | 0.986 | 0.981 |
| Known conflicts | 0 | 0 |
| Unjudged pairs returned | 1 | 1 |
| Pairs returned | 118 | 66 |

Smart search assigned the exact tier to 34 pairs, including 0 labeled possible or secondary and 0 unjudged.

| Case | Risks | Unjudged in search | Unjudged for buyer |
|---|---|---|---|
| 2.3-002 | — | b3 | b3 |

## Usage

| candidate | node | samples | calls | input tokens | output tokens | failures |
|---|---|---:|---:|---:|---:|---:|
| text-primary | 1.1 | 20 | 0 | 0 | 0 | 0 |
| text-primary | 2.1 | 30 | 0 | 0 | 0 | 0 |
| text-primary | 2.4 | 30 | 0 | 0 | 0 | 0 |
| text-primary | 1.4 | 16 | 0 | 0 | 0 | 0 |
| vision-primary | 1.2 | 15 | 15 | 23100 | 1558 | 0 |
| program | 2.3 | 30 | 0 | 0 | 0 | 0 |

## Duration distributions

Each sample includes application processing, requests, retries and retry delays. Each HTTP attempt measures client-observed time to a buffered response or transport failure. Failed attempts and failed samples are included. P50 and P95 use linear interpolation. Concurrency and network conditions affect these measurements.

| candidate | node | samples | sample P50 ms | sample P95 ms | attempts | HTTP P50 ms | HTTP P95 ms |
|---|---|---:|---:|---:|---:|---:|---:|
| text-primary | 1.1 | 20 | 1546.50 | 1719.80 | 0 | n/a | n/a |
| text-primary | 2.1 | 30 | 1570.00 | 1790.25 | 0 | n/a | n/a |
| text-primary | 2.4 | 30 | 1226.50 | 1415.25 | 0 | n/a | n/a |
| text-primary | 1.4 | 16 | 1367.00 | 2023.25 | 0 | n/a | n/a |
| vision-primary | 1.2 | 15 | 1484.00 | 2503.00 | 15 | 1422.00 | 2467.20 |
| program | 2.3 | 30 | 0.00 | 15.55 | 0 | n/a | n/a |
| text-primary | all | 96 | 1406.50 | 1781.25 | 0 | n/a | n/a |
| vision-primary | all | 15 | 1484.00 | 2503.00 | 15 | 1422.00 | 2467.20 |
| program | all | 30 | 0.00 | 15.55 | 0 | n/a | n/a |

## Provider cost estimates

Each HTTP attempt counts once. A failed or retried request with reported tokens contributes to the estimate. Estimates use reported tokens and configured prices. Known cost is a subtotal for calls with a point estimate. The total needs one for every call. A range requires bounds for every call. Cost per correct sample divides the point total by the number of samples passing the case rubric. See docs/AI_EVAL_COST.md.

| candidate | node | calls | failed calls | retry calls | calls with usage | priced calls | bounded calls | currency | estimated cost | cost min | cost max | known cost | correct samples | cost per correct sample |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| text-primary | 1.1 | 0 | 0 | 0 | 0 | 0 | 0 | n/a | 0 | 0 | 0 | 0 | 18 | 0 |
| text-primary | 2.1 | 0 | 0 | 0 | 0 | 0 | 0 | n/a | 0 | 0 | 0 | 0 | 21 | 0 |
| text-primary | 2.4 | 0 | 0 | 0 | 0 | 0 | 0 | n/a | 0 | 0 | 0 | 0 | 30 | 0 |
| text-primary | 1.4 | 0 | 0 | 0 | 0 | 0 | 0 | n/a | 0 | 0 | 0 | 0 | 16 | 0 |
| vision-primary | 1.2 | 15 | 0 | 0 | 15 | 15 | 15 | CNY | 0.0058664 | 0.0021704 | 0.0058664 | 0.0058664 | 15 | 0.00039109333 |
| program | 2.3 | 0 | 0 | 0 | 0 | 0 | 0 | n/a | 0 | 0 | 0 | 0 | 30 | 0 |
| text-primary | all | 0 | 0 | 0 | 0 | 0 | 0 | n/a | 0 | 0 | 0 | 0 | 85 | 0 |
| vision-primary | all | 15 | 0 | 0 | 15 | 15 | 15 | CNY | 0.0058664 | 0.0021704 | 0.0058664 | 0.0058664 | 15 | 0.00039109333 |
| program | all | 0 | 0 | 0 | 0 | 0 | 0 | n/a | 0 | 0 | 0 | 0 | 30 | 0 |

## Failure samples

None.
