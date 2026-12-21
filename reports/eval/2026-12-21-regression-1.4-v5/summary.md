# AI pipeline evaluation summary

Regression only. Both partitions reuse previously inspected examples. The split named `sealed_test` is exposed and unsuitable for independent model selection.

- dataset version: `2026-12-05-v5`
- dataset verified: `True`
- git sha: `0789770bccf53cd3c3d1b83509f472b8daca7848`
- mode: `real`
- generated at: `2026-12-21T08:05:48.349887+00:00`
- prompt versions: `{"1.1": "item-2", "1.2": "vision-publish-4", "2.1": "intent-3", "2.3": "app-retrieval-1", "2.4": "review-2", "1.4": "concept-4"}`

## Metrics

| candidate | node | split | metric | value | rule | pass |
|---|---|---|---|---:|---|---|
| text-primary | 1.4 | all | valid_rate | 1.000 | min=0.98 | True |
| text-primary | 1.4 | all | schema_valid_rate | 1.000 | min=0.98 | True |
| text-primary | 1.4 | all | accept_accuracy | 0.938 | min=0.8 | True |
| text-primary | 1.4 | all | family_f1 | 0.923 | min=0.7 | True |
| text-primary | 1.4 | all | alias_f1 | 0.667 | min=0.7 | False |
| text-primary | 1.4 | all | evidence_grounded_rate | 1.000 | min=1.0 | True |
| text-primary | 1.4 | all | p95_latency_ms | 1785.000 | max=20000 | True |

## Usage

| candidate | node | samples | calls | input tokens | output tokens | failures |
|---|---|---:|---:|---:|---:|---:|
| text-primary | 1.4 | 16 | 0 | 0 | 0 | 0 |

## Duration distributions

Each sample includes application processing, requests, retries and retry delays. Each HTTP attempt measures client-observed time to a buffered response or transport failure. Failed attempts and failed samples are included. P50 and P95 use linear interpolation. Concurrency and network conditions affect these measurements.

| candidate | node | samples | sample P50 ms | sample P95 ms | attempts | HTTP P50 ms | HTTP P95 ms |
|---|---|---:|---:|---:|---:|---:|---:|
| text-primary | 1.4 | 16 | 1531.50 | 1785.00 | 0 | n/a | n/a |
| text-primary | all | 16 | 1531.50 | 1785.00 | 0 | n/a | n/a |

## Provider cost estimates

Each HTTP attempt counts once. A failed or retried request with reported tokens contributes to the estimate. Estimates use reported tokens and configured prices. Known cost is a subtotal for calls with a point estimate. The total needs one for every call. A range requires bounds for every call. Cost per correct sample divides the point total by the number of samples passing the case rubric. See docs/AI_EVAL_COST.md.

| candidate | node | calls | failed calls | retry calls | calls with usage | priced calls | bounded calls | currency | estimated cost | cost min | cost max | known cost | correct samples | cost per correct sample |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| text-primary | 1.4 | 0 | 0 | 0 | 0 | 0 | 0 | n/a | 0 | 0 | 0 | 0 | 13 | 0 |
| text-primary | all | 0 | 0 | 0 | 0 | 0 | 0 | n/a | 0 | 0 | 0 | 0 | 13 | 0 |

## Failure samples

None.
