# AI pipeline evaluation summary

Regression only. Both partitions reuse previously inspected examples. The split named `sealed_test` is exposed and unsuitable for independent model selection.

- dataset version: `2026-12-05-v5`
- dataset verified: `True`
- git sha: `0789770bccf53cd3c3d1b83509f472b8daca7848`
- mode: `real`
- generated at: `2026-12-21T07:28:34.564377+00:00`
- prompt versions: `{"1.1": "item-2", "1.2": "vision-publish-3", "2.1": "intent-3", "2.3": "app-retrieval-1", "2.4": "review-2", "1.4": "concept-3"}`

## Metrics

| candidate | node | split | metric | value | rule | pass |
|---|---|---|---|---:|---|---|
| text-primary | 2.4 | dev | valid_rate | 1.000 | min=0.98 | True |
| text-primary | 2.4 | dev | verdict_accuracy | 1.000 | min=0.8 | True |
| text-primary | 2.4 | dev | match_recall | 1.000 | min=0.85 | True |
| text-primary | 2.4 | dev | grounding_rate | 1.000 | min=1.0 | True |
| text-primary | 2.4 | dev | exclusion_false_accept | 0 | max=0 | True |
| text-primary | 2.4 | dev | preference_only_reject | 0 | max=0 | True |
| text-primary | 2.4 | dev | p95_latency_ms | 1557.400 | max=20000 | True |
| vision-primary | 1.2 | dev | valid_rate | 1.000 | min=0.98 | True |
| vision-primary | 1.2 | dev | status_accuracy | 0.667 | min=0.8 | False |
| vision-primary | 1.2 | dev | category_accuracy | 0.667 | min=0.8 | False |
| vision-primary | 1.2 | dev | unsupported_attribute_rate | 0.000 | max=0.05 | True |
| vision-primary | 1.2 | dev | p95_latency_ms | 2367.250 | max=30000 | True |

## Candidate review diagnostics

Candidate recall measures the fraction of reference MATCH and UNCERTAIN items retained by review. Rejections and failed calls both reduce this figure. A false display occurs when either retained verdict is assigned to a reference NO_MATCH. An overconfirmation is a reference UNCERTAIN marked MATCH. These metrics describe review decisions on supplied candidates. They do not measure search coverage before review or delivery in the UI.

| candidate | split | eligible | retained | candidate recall | rejected | unavailable | false displays | of which explicit exclusions | overconfirmed | uncertain recall |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| text-primary | dev | 6 | 6 | 1.000 | 0 | 0 | 0 | 0 | 0 | 1.000 |

## Usage

| candidate | node | samples | calls | input tokens | output tokens | failures |
|---|---|---:|---:|---:|---:|---:|
| text-primary | 2.4 | 10 | 0 | 0 | 0 | 0 |
| vision-primary | 1.2 | 6 | 6 | 8418 | 661 | 0 |

## Duration distributions

Each sample includes application processing, requests, retries and retry delays. Each HTTP attempt measures client-observed time to a buffered response or transport failure. Failed attempts and failed samples are included. P50 and P95 use linear interpolation. Concurrency and network conditions affect these measurements.

| candidate | node | samples | sample P50 ms | sample P95 ms | attempts | HTTP P50 ms | HTTP P95 ms |
|---|---|---:|---:|---:|---:|---:|---:|
| text-primary | 2.4 | 10 | 1359.50 | 1557.40 | 0 | n/a | n/a |
| vision-primary | 1.2 | 6 | 1757.50 | 2367.25 | 6 | 1734.50 | 2332.25 |
| text-primary | all | 10 | 1359.50 | 1557.40 | 0 | n/a | n/a |
| vision-primary | all | 6 | 1757.50 | 2367.25 | 6 | 1734.50 | 2332.25 |

## Provider cost estimates

Each HTTP attempt counts once. A failed or retried request with reported tokens contributes to the estimate. Estimates use reported tokens and configured prices. Known cost is a subtotal for calls with a point estimate. The total needs one for every call. A range requires bounds for every call. Cost per correct sample divides the point total by the number of samples passing the case rubric. See docs/AI_EVAL_COST.md.

| candidate | node | calls | failed calls | retry calls | calls with usage | priced calls | bounded calls | currency | estimated cost | cost min | cost max | known cost | correct samples | cost per correct sample |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| text-primary | 2.4 | 0 | 0 | 0 | 0 | 0 | 0 | n/a | 0 | 0 | 0 | 0 | 10 | 0 |
| vision-primary | 1.2 | 6 | 0 | 0 | 6 | 6 | 6 | CNY | 0.0022124 | 0.00086552 | 0.0022124 | 0.0022124 | 4 | 0.0005531 |
| text-primary | all | 0 | 0 | 0 | 0 | 0 | 0 | n/a | 0 | 0 | 0 | 0 | 10 | 0 |
| vision-primary | all | 6 | 0 | 0 | 6 | 6 | 6 | CNY | 0.0022124 | 0.00086552 | 0.0022124 | 0.0022124 | 4 | 0.0005531 |

## Failure samples

None.
