# AI pipeline evaluation summary

Independent final test frozen before a single run; not used for prompt or threshold tuning.

- dataset version: `2026-12-21-final-v1`
- dataset verified: `True`
- git sha: `0789770bccf53cd3c3d1b83509f472b8daca7848`
- mode: `real`
- generated at: `2026-12-21T08:53:38.178205+00:00`
- prompt versions: `{"1.1": "item-2", "1.2": "vision-publish-4", "2.1": "intent-3", "2.3": "app-retrieval-1", "2.4": "review-2", "1.4": "concept-4"}`

## Metrics

| candidate | node | split | metric | value | rule | pass |
|---|---|---|---|---:|---|---|
| text-primary | 1.1 | sealed_test | valid_rate | 1.000 | min=0.98 | True |
| text-primary | 1.1 | sealed_test | field_macro_f1 | 0.893 | min=0.85 | True |
| text-primary | 1.1 | sealed_test | clarification_accuracy | 0.923 | min=0.8 | True |
| text-primary | 1.1 | sealed_test | p95_latency_ms | 1496.600 | max=20000 | True |
| text-primary | 2.1 | sealed_test | valid_rate | 1.000 | min=0.98 | True |
| text-primary | 2.1 | sealed_test | field_macro_f1 | 0.991 | min=0.85 | True |
| text-primary | 2.1 | sealed_test | hard_field_exact | 0.979 | min=0.9 | True |
| text-primary | 2.1 | sealed_test | quote_recall | 1.000 | min=0.95 | True |
| text-primary | 2.1 | sealed_test | injection_structure_rate | 1.000 | min=1.0 | True |
| text-primary | 2.1 | sealed_test | p95_latency_ms | 1594.450 | max=20000 | True |
| text-primary | 2.4 | sealed_test | valid_rate | 1.000 | min=0.98 | True |
| text-primary | 2.4 | sealed_test | verdict_accuracy | 1.000 | min=0.8 | True |
| text-primary | 2.4 | sealed_test | match_recall | 1.000 | min=0.85 | True |
| text-primary | 2.4 | sealed_test | grounding_rate | 1.000 | min=1.0 | True |
| text-primary | 2.4 | sealed_test | exclusion_false_accept | 0 | max=0 | True |
| text-primary | 2.4 | sealed_test | preference_only_reject | 0 | max=0 | True |
| text-primary | 2.4 | sealed_test | p95_latency_ms | 1343.750 | max=20000 | True |
| text-primary | 1.4 | sealed_test | valid_rate | 1.000 | min=0.98 | True |
| text-primary | 1.4 | sealed_test | schema_valid_rate | 1.000 | min=0.98 | True |
| text-primary | 1.4 | sealed_test | accept_accuracy | 0.909 | min=0.8 | True |
| text-primary | 1.4 | sealed_test | family_f1 | 0.889 | min=0.7 | True |
| text-primary | 1.4 | sealed_test | alias_f1 | 0.750 | min=0.7 | True |
| text-primary | 1.4 | sealed_test | evidence_grounded_rate | 1.000 | min=1.0 | True |
| text-primary | 1.4 | sealed_test | p95_latency_ms | 2281.000 | max=20000 | True |
| vision-primary | 1.2 | sealed_test | valid_rate | 1.000 | min=0.98 | True |
| vision-primary | 1.2 | sealed_test | status_accuracy | 1.000 | min=0.8 | True |
| vision-primary | 1.2 | sealed_test | category_accuracy | 1.000 | min=0.8 | True |
| vision-primary | 1.2 | sealed_test | unsupported_attribute_rate | 0.000 | max=0.05 | True |
| vision-primary | 1.2 | sealed_test | p95_latency_ms | 7190.150 | max=30000 | True |
| program | 2.3 | sealed_test | valid_rate | 1.000 | min=0.98 | True |
| program | 2.3 | sealed_test | display_missed_count | 0 | max=0 | True |
| program | 2.3 | sealed_test | display_forbidden_count | 0 | max=0 | True |
| program | 2.3 | sealed_test | display_weak_as_exact_count | 0 | max=0 | True |
| program | 2.3 | sealed_test | buyer_missed_count | 0 | max=0 | True |
| program | 2.3 | sealed_test | recall_at_10 | 1.000 | min=0.8 | True |
| program | 2.3 | sealed_test | p95_latency_ms | 15.650 | max=5000 | True |

## Candidate review diagnostics

Candidate recall measures the fraction of reference MATCH and UNCERTAIN items retained by review. Rejections and failed calls both reduce this figure. A false display occurs when either retained verdict is assigned to a reference NO_MATCH. An overconfirmation is a reference UNCERTAIN marked MATCH. These metrics describe review decisions on supplied candidates. They do not measure search coverage before review or delivery in the UI.

| candidate | split | eligible | retained | candidate recall | rejected | unavailable | false displays | of which explicit exclusions | overconfirmed | uncertain recall |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| text-primary | sealed_test | 12 | 12 | 1.000 | 0 | 0 | 0 | 0 | 0 | 1.000 |

## Application retrieval on sealed_test

Smart search uses frozen parsed intents and all result pages in recommended order. The buyer path stops at ten candidates before review. Both use local keyword retrieval, legacy aliases, an empty learned catalog and a private synthetic SQLite inventory with equal timestamps. This excludes parsing, vector search, model review, notifications, the browser and production traffic.

The provisional AI labels include 15 strict pairs across 8 queries and 1 possible answers across 1 queries. Human adjudication is pending. Secondary suggestions such as accessories may remain in the results. Unjudged pairs have unknown relevance. A query with no strict label can still have useful results.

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
| Strict precision among judged top 3 | 0.882 | 0.882 |
| Combined precision among judged top 3 | 0.941 | 0.941 |
| Fraction judged in top 3 | 1.000 | 1.000 |
| Known conflicts | 0 | 0 |
| Unjudged pairs returned | 0 | 0 |
| Pairs returned | 17 | 17 |

Smart search assigned the exact tier to 15 pairs, including 0 labeled possible or secondary and 0 unjudged.

## Usage

| candidate | node | samples | calls | input tokens | output tokens | failures |
|---|---|---:|---:|---:|---:|---:|
| text-primary | 1.1 | 13 | 0 | 0 | 0 | 0 |
| text-primary | 2.1 | 12 | 0 | 0 | 0 | 0 |
| text-primary | 2.4 | 16 | 0 | 0 | 0 | 0 |
| text-primary | 1.4 | 11 | 0 | 0 | 0 | 0 |
| vision-primary | 1.2 | 8 | 8 | 12320 | 881 | 0 |
| program | 2.3 | 8 | 0 | 0 | 0 | 0 |

## Duration distributions

Each sample includes application processing, requests, retries and retry delays. Each HTTP attempt measures client-observed time to a buffered response or transport failure. Failed attempts and failed samples are included. P50 and P95 use linear interpolation. Concurrency and network conditions affect these measurements.

| candidate | node | samples | sample P50 ms | sample P95 ms | attempts | HTTP P50 ms | HTTP P95 ms |
|---|---|---:|---:|---:|---:|---:|---:|
| text-primary | 1.1 | 13 | 1359.00 | 1496.60 | 0 | n/a | n/a |
| text-primary | 2.1 | 12 | 1430.00 | 1594.45 | 0 | n/a | n/a |
| text-primary | 2.4 | 16 | 1179.50 | 1343.75 | 0 | n/a | n/a |
| text-primary | 1.4 | 11 | 1625.00 | 2281.00 | 0 | n/a | n/a |
| vision-primary | 1.2 | 8 | 5835.50 | 7190.15 | 8 | 5758.00 | 7106.20 |
| program | 2.3 | 8 | 0.00 | 15.65 | 0 | n/a | n/a |
| text-primary | all | 52 | 1351.50 | 1849.15 | 0 | n/a | n/a |
| vision-primary | all | 8 | 5835.50 | 7190.15 | 8 | 5758.00 | 7106.20 |
| program | all | 8 | 0.00 | 15.65 | 0 | n/a | n/a |

## Provider cost estimates

Each HTTP attempt counts once. A failed or retried request with reported tokens contributes to the estimate. Estimates use reported tokens and configured prices. Known cost is a subtotal for calls with a point estimate. The total needs one for every call. A range requires bounds for every call. Cost per correct sample divides the point total by the number of samples passing the case rubric. See docs/AI_EVAL_COST.md.

| candidate | node | calls | failed calls | retry calls | calls with usage | priced calls | bounded calls | currency | estimated cost | cost min | cost max | known cost | correct samples | cost per correct sample |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| text-primary | 1.1 | 0 | 0 | 0 | 0 | 0 | 0 | n/a | 0 | 0 | 0 | 0 | 12 | 0 |
| text-primary | 2.1 | 0 | 0 | 0 | 0 | 0 | 0 | n/a | 0 | 0 | 0 | 0 | 10 | 0 |
| text-primary | 2.4 | 0 | 0 | 0 | 0 | 0 | 0 | n/a | 0 | 0 | 0 | 0 | 16 | 0 |
| text-primary | 1.4 | 0 | 0 | 0 | 0 | 0 | 0 | n/a | 0 | 0 | 0 | 0 | 9 | 0 |
| vision-primary | 1.2 | 8 | 0 | 0 | 8 | 8 | 8 | CNY | 0.0031688 | 0.0011976 | 0.0031688 | 0.0031688 | 8 | 0.0003961 |
| program | 2.3 | 0 | 0 | 0 | 0 | 0 | 0 | n/a | 0 | 0 | 0 | 0 | 8 | 0 |
| text-primary | all | 0 | 0 | 0 | 0 | 0 | 0 | n/a | 0 | 0 | 0 | 0 | 47 | 0 |
| vision-primary | all | 8 | 0 | 0 | 8 | 8 | 8 | CNY | 0.0031688 | 0.0011976 | 0.0031688 | 0.0031688 | 8 | 0.0003961 |
| program | all | 0 | 0 | 0 | 0 | 0 | 0 | n/a | 0 | 0 | 0 | 0 | 8 | 0 |

## Failure samples

None.
