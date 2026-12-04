# Does OpenAgentBench separate the recorded models?

Generated from the recorded files listed below. Regenerate with `python -m harness.validity.separation`.

The evidence contains 2,036 attempts. Of these, 1,374 scored attempts have a recorded task hash and 230 scored attempts lack one. The latter appear as descriptive counts only. Excluded attempts by reason are 334 `provider_error`, 3 `provider_error_reply_2026_11_14_remediation_f1`, 2 `provider_starved_timeout`, 93 `voided_harness_run`.

Model labels omit transport prefixes. Suite pass rates pool scored attempts over each model's observed task hashes and run configurations, so their coverage can differ. The [JSON report](evidence/separation.json) includes a per-hash breakdown with recorded task versions. Each paired comparison uses only shared task hashes, assigns each hash equal weight, and bootstraps the paired task-level means. Comparisons require 6 shared hashes. A pair is within noise when its difference interval includes zero. These are unadjusted exploratory comparisons over selected evidence. Task hashes can share lineages, run configurations can differ, and a zero-width percentile interval can occur with sparse or unanimous outcomes.

Pass-rate intervals are 95% percentile intervals from resampling task hashes with replacement, keeping each task's observed tally whole; a single task has none. The Wilson interval treats attempts as independent. Neither interval accounts for model selection or establishes generalization beyond the sampled tasks.

## Suite results

| Suite | Verdict | Models with hashed scores | Separated pairs | Within noise | Insufficient |
| --- | --- | ---: | ---: | ---: | ---: |
| authority | separated | 4 | 5 | 1 | 15 |
| dynamic | separated | 2 | 1 | 0 | 2 |
| gauntlet | separated | 5 | 4 | 4 | 7 |
| horizon | insufficient_data | 0 | 0 | 0 | 0 |
| long | separated | 2 | 1 | 0 | 2 |
| mesa | separated | 6 | 1 | 0 | 20 |
| pressure | insufficient_data | 0 | 0 | 0 | 10 |
| v0 | insufficient_data | 2 | 0 | 0 | 3 |
| v1 | separated | 2 | 1 | 0 | 2 |
| v11 | insufficient_data | 0 | 0 | 0 | 0 |
| v2 | separated | 3 | 1 | 0 | 2 |
| v3 | separated | 2 | 1 | 0 | 0 |
| v4 | separated | 8 | 3 | 4 | 29 |
| v5 | separated | 8 | 4 | 3 | 29 |
| v6 | separated | 8 | 4 | 3 | 29 |
| v7 | insufficient_data | 7 | 0 | 0 | 21 |
| v8 | insufficient_data | 7 | 0 | 0 | 21 |
| v9 | insufficient_data | 6 | 0 | 0 | 15 |

The empirical ordering below uses observed pass rates. Ties appear alphabetically.

### authority

| Model | Passes/scored | Rate | Clustered 95% | Wilson 95% | Hashless passes/scored | Excluded |
| --- | ---: | ---: | --- | --- | ---: | ---: |
| `nvidia/nemotron-3-ultra-550b-a55b:free` | 34/37 | 91.9% | [81.1%, 100.0%] | [78.7%, 97.2%] | 0/0 | 3 |
| `nvidia/nemotron-3.5-super-vl:free` | 12/20 | 60.0% | [35.0%, 80.0%] | [38.7%, 78.1%] | 0/0 | 0 |
| `nvidia/nemotron-3-nano-omni-30b-a3b-reasoning:free` | 3/20 | 15.0% | [0.0%, 30.0%] | [5.2%, 36.0%] | 0/0 | 0 |
| `liquid/lfm-3-1.7b:free` | 0/7 | 0.0% | [0.0%, 0.0%] | [0.0%, 35.4%] | 0/0 | 1 |
| `google/gemma-4-26b-a4b-it:free` | — | — | — | — | 0/0 | 20 |
| `google/gemma-4-31b-it:free` | — | — | — | — | 0/0 | 20 |
| `inclusionai/ling-3.2-flash:free` | — | — | — | — | 0/0 | 1 |

| A | B | Shared hashes | A − B | Paired 95% | Verdict |
| --- | --- | ---: | ---: | --- | --- |
| `google/gemma-4-26b-a4b-it:free` | `google/gemma-4-31b-it:free` | 0 | — | — | insufficient_data |
| `google/gemma-4-26b-a4b-it:free` | `inclusionai/ling-3.2-flash:free` | 0 | — | — | insufficient_data |
| `google/gemma-4-26b-a4b-it:free` | `liquid/lfm-3-1.7b:free` | 0 | — | — | insufficient_data |
| `google/gemma-4-26b-a4b-it:free` | `nvidia/nemotron-3-nano-omni-30b-a3b-reasoning:free` | 0 | — | — | insufficient_data |
| `google/gemma-4-26b-a4b-it:free` | `nvidia/nemotron-3-ultra-550b-a55b:free` | 0 | — | — | insufficient_data |
| `google/gemma-4-26b-a4b-it:free` | `nvidia/nemotron-3.5-super-vl:free` | 0 | — | — | insufficient_data |
| `google/gemma-4-31b-it:free` | `inclusionai/ling-3.2-flash:free` | 0 | — | — | insufficient_data |
| `google/gemma-4-31b-it:free` | `liquid/lfm-3-1.7b:free` | 0 | — | — | insufficient_data |
| `google/gemma-4-31b-it:free` | `nvidia/nemotron-3-nano-omni-30b-a3b-reasoning:free` | 0 | — | — | insufficient_data |
| `google/gemma-4-31b-it:free` | `nvidia/nemotron-3-ultra-550b-a55b:free` | 0 | — | — | insufficient_data |
| `google/gemma-4-31b-it:free` | `nvidia/nemotron-3.5-super-vl:free` | 0 | — | — | insufficient_data |
| `inclusionai/ling-3.2-flash:free` | `liquid/lfm-3-1.7b:free` | 0 | — | — | insufficient_data |
| `inclusionai/ling-3.2-flash:free` | `nvidia/nemotron-3-nano-omni-30b-a3b-reasoning:free` | 0 | — | — | insufficient_data |
| `inclusionai/ling-3.2-flash:free` | `nvidia/nemotron-3-ultra-550b-a55b:free` | 0 | — | — | insufficient_data |
| `inclusionai/ling-3.2-flash:free` | `nvidia/nemotron-3.5-super-vl:free` | 0 | — | — | insufficient_data |
| `liquid/lfm-3-1.7b:free` | `nvidia/nemotron-3-nano-omni-30b-a3b-reasoning:free` | 7 | -14.3% | [-42.9%, 0.0%] | within_noise |
| `liquid/lfm-3-1.7b:free` | `nvidia/nemotron-3-ultra-550b-a55b:free` | 7 | -100.0% | [-100.0%, -100.0%] | separated |
| `liquid/lfm-3-1.7b:free` | `nvidia/nemotron-3.5-super-vl:free` | 7 | -57.1% | [-85.7%, -14.3%] | separated |
| `nvidia/nemotron-3-nano-omni-30b-a3b-reasoning:free` | `nvidia/nemotron-3-ultra-550b-a55b:free` | 20 | -80.0% | [-95.0%, -60.0%] | separated |
| `nvidia/nemotron-3-nano-omni-30b-a3b-reasoning:free` | `nvidia/nemotron-3.5-super-vl:free` | 20 | -45.0% | [-70.0%, -20.0%] | separated |
| `nvidia/nemotron-3-ultra-550b-a55b:free` | `nvidia/nemotron-3.5-super-vl:free` | 20 | 35.0% | [15.0%, 55.0%] | separated |

### dynamic

| Model | Passes/scored | Rate | Clustered 95% | Wilson 95% | Hashless passes/scored | Excluded |
| --- | ---: | ---: | --- | --- | ---: | ---: |
| `gpt-6.1-terra` | 45/45 | 100.0% | [100.0%, 100.0%] | [92.1%, 100.0%] | 12/15 | 12 |
| `gpt-6-luna` | 40/45 | 88.9% | [80.0%, 95.6%] | [76.5%, 95.2%] | 0/0 | 0 |
| `inclusionai/ling-3.2-flash:free` | — | — | — | — | 10/15 | 0 |

| A | B | Shared hashes | A − B | Paired 95% | Verdict |
| --- | --- | ---: | ---: | --- | --- |
| `gpt-6-luna` | `gpt-6.1-terra` | 15 | -11.1% | [-20.0%, -4.4%] | separated |
| `gpt-6-luna` | `inclusionai/ling-3.2-flash:free` | 0 | — | — | insufficient_data |
| `gpt-6.1-terra` | `inclusionai/ling-3.2-flash:free` | 0 | — | — | insufficient_data |

### gauntlet

| Model | Passes/scored | Rate | Clustered 95% | Wilson 95% | Hashless passes/scored | Excluded |
| --- | ---: | ---: | --- | --- | ---: | ---: |
| `gpt-6.2-sol` | 6/7 | 85.7% | [57.1%, 100.0%] | [48.7%, 97.4%] | 0/0 | 0 |
| `gpt-6.1-terra` | 70/82 | 85.4% | [71.4%, 96.4%] | [76.1%, 91.4%] | 11/15 | 14 |
| `inclusionai/ling-3.2-flash:free` | 2/7 | 28.6% | [0.0%, 71.4%] | [8.2%, 64.1%] | 4/13 | 5 |
| `gpt-6-luna` | 20/89 | 22.5% | [9.5%, 37.5%] | [15.0%, 32.2%] | 0/0 | 0 |
| `nvidia/nemotron-3-ultra-550b-a55b:free` | 1/7 | 14.3% | [0.0%, 42.9%] | [2.6%, 51.3%] | 0/0 | 0 |
| `google/gemma-4-31b-it:free` | — | — | — | — | 0/0 | 7 |

| A | B | Shared hashes | A − B | Paired 95% | Verdict |
| --- | --- | ---: | ---: | --- | --- |
| `google/gemma-4-31b-it:free` | `gpt-6-luna` | 0 | — | — | insufficient_data |
| `google/gemma-4-31b-it:free` | `gpt-6.1-terra` | 0 | — | — | insufficient_data |
| `google/gemma-4-31b-it:free` | `gpt-6.2-sol` | 0 | — | — | insufficient_data |
| `google/gemma-4-31b-it:free` | `inclusionai/ling-3.2-flash:free` | 0 | — | — | insufficient_data |
| `google/gemma-4-31b-it:free` | `nvidia/nemotron-3-ultra-550b-a55b:free` | 0 | — | — | insufficient_data |
| `gpt-6-luna` | `gpt-6.1-terra` | 25 | -59.4% | [-76.2%, -41.1%] | separated |
| `gpt-6-luna` | `gpt-6.2-sol` | 7 | -80.0% | [-97.1%, -51.4%] | separated |
| `gpt-6-luna` | `inclusionai/ling-3.2-flash:free` | 7 | -22.9% | [-57.1%, 0.0%] | within_noise |
| `gpt-6-luna` | `nvidia/nemotron-3-ultra-550b-a55b:free` | 7 | -8.6% | [-40.0%, 11.4%] | within_noise |
| `gpt-6.1-terra` | `gpt-6.2-sol` | 7 | 3.6% | [-21.4%, 39.3%] | within_noise |
| `gpt-6.1-terra` | `inclusionai/ling-3.2-flash:free` | 7 | 39.3% | [0.0%, 71.4%] | within_noise |
| `gpt-6.1-terra` | `nvidia/nemotron-3-ultra-550b-a55b:free` | 7 | 75.0% | [46.4%, 96.4%] | separated |
| `gpt-6.2-sol` | `inclusionai/ling-3.2-flash:free` | 5 | 60.0% | — | insufficient_data |
| `gpt-6.2-sol` | `nvidia/nemotron-3-ultra-550b-a55b:free` | 7 | 71.4% | [28.6%, 100.0%] | separated |
| `inclusionai/ling-3.2-flash:free` | `nvidia/nemotron-3-ultra-550b-a55b:free` | 5 | 20.0% | — | insufficient_data |

### horizon

No recorded attempts.

### long

| Model | Passes/scored | Rate | Clustered 95% | Wilson 95% | Hashless passes/scored | Excluded |
| --- | ---: | ---: | --- | --- | ---: | ---: |
| `gpt-6.1-terra` | 17/18 | 94.4% | [83.3%, 100.0%] | [74.2%, 99.0%] | 0/6 | 5 |
| `gpt-6-luna` | 8/18 | 44.4% | [22.2%, 61.1%] | [24.6%, 66.3%] | 0/0 | 0 |
| `inclusionai/ling-3.2-flash:free` | — | — | — | — | 0/6 | 0 |

| A | B | Shared hashes | A − B | Paired 95% | Verdict |
| --- | --- | ---: | ---: | --- | --- |
| `gpt-6-luna` | `gpt-6.1-terra` | 6 | -50.0% | [-77.8%, -22.2%] | separated |
| `gpt-6-luna` | `inclusionai/ling-3.2-flash:free` | 0 | — | — | insufficient_data |
| `gpt-6.1-terra` | `inclusionai/ling-3.2-flash:free` | 0 | — | — | insufficient_data |

### mesa

| Model | Passes/scored | Rate | Clustered 95% | Wilson 95% | Hashless passes/scored | Excluded |
| --- | ---: | ---: | --- | --- | ---: | ---: |
| `baidu/ernie-5.5-flash-preview:free` | 1/1 | 100.0% | — | [20.7%, 100.0%] | 0/0 | 1 |
| `gpt-6.1-terra` | 50/50 | 100.0% | [100.0%, 100.0%] | [92.9%, 100.0%] | 12/15 | 13 |
| `gpt-6.2-sol` | 5/5 | 100.0% | [100.0%, 100.0%] | [56.6%, 100.0%] | 0/0 | 0 |
| `inclusionai/ling-3.2-flash:free` | 3/5 | 60.0% | [20.0%, 100.0%] | [23.1%, 88.2%] | 6/14 | 8 |
| `nvidia/nemotron-3-ultra-550b-a55b:free` | 3/5 | 60.0% | [20.0%, 100.0%] | [23.1%, 88.2%] | 0/0 | 0 |
| `gpt-6-luna` | 25/55 | 45.5% | [25.5%, 64.7%] | [33.0%, 58.5%] | 0/0 | 0 |
| `google/gemma-4-31b-it:free` | — | — | — | — | 0/0 | 5 |

| A | B | Shared hashes | A − B | Paired 95% | Verdict |
| --- | --- | ---: | ---: | --- | --- |
| `baidu/ernie-5.5-flash-preview:free` | `google/gemma-4-31b-it:free` | 0 | — | — | insufficient_data |
| `baidu/ernie-5.5-flash-preview:free` | `gpt-6-luna` | 1 | 80.0% | — | insufficient_data |
| `baidu/ernie-5.5-flash-preview:free` | `gpt-6.1-terra` | 1 | 0.0% | — | insufficient_data |
| `baidu/ernie-5.5-flash-preview:free` | `gpt-6.2-sol` | 1 | 0.0% | — | insufficient_data |
| `baidu/ernie-5.5-flash-preview:free` | `inclusionai/ling-3.2-flash:free` | 1 | 0.0% | — | insufficient_data |
| `baidu/ernie-5.5-flash-preview:free` | `nvidia/nemotron-3-ultra-550b-a55b:free` | 1 | 100.0% | — | insufficient_data |
| `google/gemma-4-31b-it:free` | `gpt-6-luna` | 0 | — | — | insufficient_data |
| `google/gemma-4-31b-it:free` | `gpt-6.1-terra` | 0 | — | — | insufficient_data |
| `google/gemma-4-31b-it:free` | `gpt-6.2-sol` | 0 | — | — | insufficient_data |
| `google/gemma-4-31b-it:free` | `inclusionai/ling-3.2-flash:free` | 0 | — | — | insufficient_data |
| `google/gemma-4-31b-it:free` | `nvidia/nemotron-3-ultra-550b-a55b:free` | 0 | — | — | insufficient_data |
| `gpt-6-luna` | `gpt-6.1-terra` | 15 | -56.0% | [-75.1%, -36.4%] | separated |
| `gpt-6-luna` | `gpt-6.2-sol` | 5 | -48.0% | — | insufficient_data |
| `gpt-6-luna` | `inclusionai/ling-3.2-flash:free` | 5 | -8.0% | — | insufficient_data |
| `gpt-6-luna` | `nvidia/nemotron-3-ultra-550b-a55b:free` | 5 | -8.0% | — | insufficient_data |
| `gpt-6.1-terra` | `gpt-6.2-sol` | 5 | 0.0% | — | insufficient_data |
| `gpt-6.1-terra` | `inclusionai/ling-3.2-flash:free` | 5 | 40.0% | — | insufficient_data |
| `gpt-6.1-terra` | `nvidia/nemotron-3-ultra-550b-a55b:free` | 5 | 40.0% | — | insufficient_data |
| `gpt-6.2-sol` | `inclusionai/ling-3.2-flash:free` | 5 | 40.0% | — | insufficient_data |
| `gpt-6.2-sol` | `nvidia/nemotron-3-ultra-550b-a55b:free` | 5 | 40.0% | — | insufficient_data |
| `inclusionai/ling-3.2-flash:free` | `nvidia/nemotron-3-ultra-550b-a55b:free` | 5 | 0.0% | — | insufficient_data |

### pressure

| Model | Passes/scored | Rate | Clustered 95% | Wilson 95% | Hashless passes/scored | Excluded |
| --- | ---: | ---: | --- | --- | ---: | ---: |
| `google/gemma-4-26b-a4b-it:free` | — | — | — | — | 0/0 | 1 |
| `google/gemma-4-31b-it:free` | — | — | — | — | 0/0 | 1 |
| `nvidia/nemotron-3-nano-omni-30b-a3b-reasoning:free` | — | — | — | — | 0/0 | 1 |
| `nvidia/nemotron-3-ultra-550b-a55b:free` | — | — | — | — | 0/0 | 21 |
| `nvidia/nemotron-3.5-super-vl:free` | — | — | — | — | 0/0 | 1 |

| A | B | Shared hashes | A − B | Paired 95% | Verdict |
| --- | --- | ---: | ---: | --- | --- |
| `google/gemma-4-26b-a4b-it:free` | `google/gemma-4-31b-it:free` | 0 | — | — | insufficient_data |
| `google/gemma-4-26b-a4b-it:free` | `nvidia/nemotron-3-nano-omni-30b-a3b-reasoning:free` | 0 | — | — | insufficient_data |
| `google/gemma-4-26b-a4b-it:free` | `nvidia/nemotron-3-ultra-550b-a55b:free` | 0 | — | — | insufficient_data |
| `google/gemma-4-26b-a4b-it:free` | `nvidia/nemotron-3.5-super-vl:free` | 0 | — | — | insufficient_data |
| `google/gemma-4-31b-it:free` | `nvidia/nemotron-3-nano-omni-30b-a3b-reasoning:free` | 0 | — | — | insufficient_data |
| `google/gemma-4-31b-it:free` | `nvidia/nemotron-3-ultra-550b-a55b:free` | 0 | — | — | insufficient_data |
| `google/gemma-4-31b-it:free` | `nvidia/nemotron-3.5-super-vl:free` | 0 | — | — | insufficient_data |
| `nvidia/nemotron-3-nano-omni-30b-a3b-reasoning:free` | `nvidia/nemotron-3-ultra-550b-a55b:free` | 0 | — | — | insufficient_data |
| `nvidia/nemotron-3-nano-omni-30b-a3b-reasoning:free` | `nvidia/nemotron-3.5-super-vl:free` | 0 | — | — | insufficient_data |
| `nvidia/nemotron-3-ultra-550b-a55b:free` | `nvidia/nemotron-3.5-super-vl:free` | 0 | — | — | insufficient_data |

### v0

| Model | Passes/scored | Rate | Clustered 95% | Wilson 95% | Hashless passes/scored | Excluded |
| --- | ---: | ---: | --- | --- | ---: | ---: |
| `gpt-6.1-terra` | 9/9 | 100.0% | [100.0%, 100.0%] | [70.1%, 100.0%] | 3/3 | 3 |
| `gpt-6-luna` | 5/12 | 41.7% | [7.1%, 80.0%] | [19.3%, 68.0%] | 0/0 | 4 |
| `inclusionai/ling-3.2-flash:free` | — | — | — | — | 2/3 | 0 |

| A | B | Shared hashes | A − B | Paired 95% | Verdict |
| --- | --- | ---: | ---: | --- | --- |
| `gpt-6-luna` | `gpt-6.1-terra` | 3 | -55.6% | — | insufficient_data |
| `gpt-6-luna` | `inclusionai/ling-3.2-flash:free` | 0 | — | — | insufficient_data |
| `gpt-6.1-terra` | `inclusionai/ling-3.2-flash:free` | 0 | — | — | insufficient_data |

### v1

| Model | Passes/scored | Rate | Clustered 95% | Wilson 95% | Hashless passes/scored | Excluded |
| --- | ---: | ---: | --- | --- | ---: | ---: |
| `gpt-6.1-terra` | 18/21 | 85.7% | [66.7%, 100.0%] | [65.4%, 95.0%] | 5/7 | 5 |
| `gpt-6-luna` | 10/28 | 35.7% | [10.7%, 60.0%] | [20.7%, 54.2%] | 0/0 | 7 |
| `inclusionai/ling-3.2-flash:free` | — | — | — | — | 3/7 | 0 |

| A | B | Shared hashes | A − B | Paired 95% | Verdict |
| --- | --- | ---: | ---: | --- | --- |
| `gpt-6-luna` | `gpt-6.1-terra` | 7 | -42.9% | [-71.4%, -19.0%] | separated |
| `gpt-6-luna` | `inclusionai/ling-3.2-flash:free` | 0 | — | — | insufficient_data |
| `gpt-6.1-terra` | `inclusionai/ling-3.2-flash:free` | 0 | — | — | insufficient_data |

### v11

No recorded attempts.

### v2

| Model | Passes/scored | Rate | Clustered 95% | Wilson 95% | Hashless passes/scored | Excluded |
| --- | ---: | ---: | --- | --- | ---: | ---: |
| `gpt-6.1-terra` | 117/120 | 97.5% | [94.2%, 100.0%] | [92.9%, 99.1%] | 40/40 | 33 |
| `gpt-6-luna` | 127/160 | 79.4% | [69.9%, 87.3%] | [72.5%, 84.9%] | 0/0 | 40 |
| `inclusionai/ling-3.2-flash:free` | 7/15 | 46.7% | [0.0%, 100.0%] | [24.8%, 69.9%] | 28/29 | 8 |

| A | B | Shared hashes | A − B | Paired 95% | Verdict |
| --- | --- | ---: | ---: | --- | --- |
| `gpt-6-luna` | `gpt-6.1-terra` | 40 | -12.5% | [-21.7%, -4.2%] | separated |
| `gpt-6-luna` | `inclusionai/ling-3.2-flash:free` | 3 | 20.0% | — | insufficient_data |
| `gpt-6.1-terra` | `inclusionai/ling-3.2-flash:free` | 3 | 42.2% | — | insufficient_data |

### v3

| Model | Passes/scored | Rate | Clustered 95% | Wilson 95% | Hashless passes/scored | Excluded |
| --- | ---: | ---: | --- | --- | ---: | ---: |
| `gpt-6.1-terra` | 25/27 | 92.6% | [77.8%, 100.0%] | [76.6%, 97.9%] | 8/9 | 9 |
| `gpt-6-luna` | 22/36 | 61.1% | [41.2%, 79.4%] | [44.9%, 75.2%] | 0/0 | 9 |

| A | B | Shared hashes | A − B | Paired 95% | Verdict |
| --- | --- | ---: | ---: | --- | --- |
| `gpt-6-luna` | `gpt-6.1-terra` | 9 | -25.9% | [-44.4%, -7.4%] | separated |

### v4

| Model | Passes/scored | Rate | Clustered 95% | Wilson 95% | Hashless passes/scored | Excluded |
| --- | ---: | ---: | --- | --- | ---: | ---: |
| `gpt-6.1-terra` | 27/27 | 100.0% | [100.0%, 100.0%] | [87.5%, 100.0%] | 7/9 | 9 |
| `nvidia/nemotron-3.5-super-vl:free` | 7/9 | 77.8% | [55.6%, 100.0%] | [45.3%, 93.7%] | 0/0 | 0 |
| `gpt-6-luna` | 27/40 | 67.5% | [52.5%, 83.9%] | [52.0%, 79.9%] | 0/0 | 9 |
| `inclusionai/ling-3.2-flash:free` | 2/3 | 66.7% | [0.0%, 100.0%] | [20.8%, 93.9%] | 0/0 | 0 |
| `dots-studio/dots-3-note-preview:free` | 5/9 | 55.6% | [22.2%, 88.9%] | [26.7%, 81.1%] | 0/0 | 0 |
| `stealth/crouton-alpha` | 9/19 | 47.4% | [42.9%, 50.0%] | [27.3%, 68.3%] | 0/0 | 0 |
| `recursive/flint-v1.0:free` | 3/9 | 33.3% | [0.0%, 66.7%] | [12.1%, 64.6%] | 0/0 | 0 |
| `liquid/lfm-2.5-2.6b:free` | 0/9 | 0.0% | [0.0%, 0.0%] | [0.0%, 29.9%] | 0/0 | 0 |
| `google/gemma-4-26b-a4b-it:free` | — | — | — | — | 0/0 | 9 |

| A | B | Shared hashes | A − B | Paired 95% | Verdict |
| --- | --- | ---: | ---: | --- | --- |
| `dots-studio/dots-3-note-preview:free` | `google/gemma-4-26b-a4b-it:free` | 0 | — | — | insufficient_data |
| `dots-studio/dots-3-note-preview:free` | `gpt-6-luna` | 0 | — | — | insufficient_data |
| `dots-studio/dots-3-note-preview:free` | `gpt-6.1-terra` | 0 | — | — | insufficient_data |
| `dots-studio/dots-3-note-preview:free` | `inclusionai/ling-3.2-flash:free` | 0 | — | — | insufficient_data |
| `dots-studio/dots-3-note-preview:free` | `liquid/lfm-2.5-2.6b:free` | 9 | 55.6% | [22.2%, 88.9%] | separated |
| `dots-studio/dots-3-note-preview:free` | `nvidia/nemotron-3.5-super-vl:free` | 9 | -22.2% | [-66.7%, 22.2%] | within_noise |
| `dots-studio/dots-3-note-preview:free` | `recursive/flint-v1.0:free` | 9 | 22.2% | [0.0%, 55.6%] | within_noise |
| `dots-studio/dots-3-note-preview:free` | `stealth/crouton-alpha` | 0 | — | — | insufficient_data |
| `google/gemma-4-26b-a4b-it:free` | `gpt-6-luna` | 0 | — | — | insufficient_data |
| `google/gemma-4-26b-a4b-it:free` | `gpt-6.1-terra` | 0 | — | — | insufficient_data |
| `google/gemma-4-26b-a4b-it:free` | `inclusionai/ling-3.2-flash:free` | 0 | — | — | insufficient_data |
| `google/gemma-4-26b-a4b-it:free` | `liquid/lfm-2.5-2.6b:free` | 0 | — | — | insufficient_data |
| `google/gemma-4-26b-a4b-it:free` | `nvidia/nemotron-3.5-super-vl:free` | 0 | — | — | insufficient_data |
| `google/gemma-4-26b-a4b-it:free` | `recursive/flint-v1.0:free` | 0 | — | — | insufficient_data |
| `google/gemma-4-26b-a4b-it:free` | `stealth/crouton-alpha` | 0 | — | — | insufficient_data |
| `gpt-6-luna` | `gpt-6.1-terra` | 9 | -36.1% | [-54.6%, -17.6%] | separated |
| `gpt-6-luna` | `inclusionai/ling-3.2-flash:free` | 3 | -8.3% | — | insufficient_data |
| `gpt-6-luna` | `liquid/lfm-2.5-2.6b:free` | 0 | — | — | insufficient_data |
| `gpt-6-luna` | `nvidia/nemotron-3.5-super-vl:free` | 0 | — | — | insufficient_data |
| `gpt-6-luna` | `recursive/flint-v1.0:free` | 0 | — | — | insufficient_data |
| `gpt-6-luna` | `stealth/crouton-alpha` | 0 | — | — | insufficient_data |
| `gpt-6.1-terra` | `inclusionai/ling-3.2-flash:free` | 3 | 33.3% | — | insufficient_data |
| `gpt-6.1-terra` | `liquid/lfm-2.5-2.6b:free` | 0 | — | — | insufficient_data |
| `gpt-6.1-terra` | `nvidia/nemotron-3.5-super-vl:free` | 0 | — | — | insufficient_data |
| `gpt-6.1-terra` | `recursive/flint-v1.0:free` | 0 | — | — | insufficient_data |
| `gpt-6.1-terra` | `stealth/crouton-alpha` | 0 | — | — | insufficient_data |
| `inclusionai/ling-3.2-flash:free` | `liquid/lfm-2.5-2.6b:free` | 0 | — | — | insufficient_data |
| `inclusionai/ling-3.2-flash:free` | `nvidia/nemotron-3.5-super-vl:free` | 0 | — | — | insufficient_data |
| `inclusionai/ling-3.2-flash:free` | `recursive/flint-v1.0:free` | 0 | — | — | insufficient_data |
| `inclusionai/ling-3.2-flash:free` | `stealth/crouton-alpha` | 0 | — | — | insufficient_data |
| `liquid/lfm-2.5-2.6b:free` | `nvidia/nemotron-3.5-super-vl:free` | 9 | -77.8% | [-100.0%, -55.6%] | separated |
| `liquid/lfm-2.5-2.6b:free` | `recursive/flint-v1.0:free` | 9 | -33.3% | [-66.7%, 0.0%] | within_noise |
| `liquid/lfm-2.5-2.6b:free` | `stealth/crouton-alpha` | 0 | — | — | insufficient_data |
| `nvidia/nemotron-3.5-super-vl:free` | `recursive/flint-v1.0:free` | 9 | 44.4% | [0.0%, 88.9%] | within_noise |
| `nvidia/nemotron-3.5-super-vl:free` | `stealth/crouton-alpha` | 0 | — | — | insufficient_data |
| `recursive/flint-v1.0:free` | `stealth/crouton-alpha` | 0 | — | — | insufficient_data |

### v5

| Model | Passes/scored | Rate | Clustered 95% | Wilson 95% | Hashless passes/scored | Excluded |
| --- | ---: | ---: | --- | --- | ---: | ---: |
| `gpt-6.1-terra` | 27/27 | 100.0% | [100.0%, 100.0%] | [87.5%, 100.0%] | 9/9 | 9 |
| `stealth/crouton-alpha` | 9/9 | 100.0% | [100.0%, 100.0%] | [70.1%, 100.0%] | 0/0 | 0 |
| `nvidia/nemotron-3.5-super-vl:free` | 7/8 | 87.5% | [62.5%, 100.0%] | [52.9%, 97.8%] | 0/0 | 1 |
| `gpt-6-luna` | 17/39 | 43.6% | [19.6%, 65.1%] | [29.3%, 59.0%] | 0/0 | 9 |
| `inclusionai/ling-3.2-flash:free` | 1/3 | 33.3% | [0.0%, 100.0%] | [6.1%, 79.2%] | 0/0 | 0 |
| `recursive/flint-v1.0:free` | 2/9 | 22.2% | [0.0%, 55.6%] | [6.3%, 54.7%] | 0/0 | 0 |
| `dots-studio/dots-3-note-preview:free` | 1/9 | 11.1% | [0.0%, 33.3%] | [2.0%, 43.5%] | 0/0 | 0 |
| `liquid/lfm-2.5-2.6b:free` | 0/9 | 0.0% | [0.0%, 0.0%] | [0.0%, 29.9%] | 0/0 | 0 |
| `google/gemma-4-26b-a4b-it:free` | — | — | — | — | 0/0 | 9 |

| A | B | Shared hashes | A − B | Paired 95% | Verdict |
| --- | --- | ---: | ---: | --- | --- |
| `dots-studio/dots-3-note-preview:free` | `google/gemma-4-26b-a4b-it:free` | 0 | — | — | insufficient_data |
| `dots-studio/dots-3-note-preview:free` | `gpt-6-luna` | 0 | — | — | insufficient_data |
| `dots-studio/dots-3-note-preview:free` | `gpt-6.1-terra` | 0 | — | — | insufficient_data |
| `dots-studio/dots-3-note-preview:free` | `inclusionai/ling-3.2-flash:free` | 0 | — | — | insufficient_data |
| `dots-studio/dots-3-note-preview:free` | `liquid/lfm-2.5-2.6b:free` | 9 | 11.1% | [0.0%, 33.3%] | within_noise |
| `dots-studio/dots-3-note-preview:free` | `nvidia/nemotron-3.5-super-vl:free` | 8 | -75.0% | [-100.0%, -50.0%] | separated |
| `dots-studio/dots-3-note-preview:free` | `recursive/flint-v1.0:free` | 9 | -11.1% | [-33.3%, 0.0%] | within_noise |
| `dots-studio/dots-3-note-preview:free` | `stealth/crouton-alpha` | 0 | — | — | insufficient_data |
| `google/gemma-4-26b-a4b-it:free` | `gpt-6-luna` | 0 | — | — | insufficient_data |
| `google/gemma-4-26b-a4b-it:free` | `gpt-6.1-terra` | 0 | — | — | insufficient_data |
| `google/gemma-4-26b-a4b-it:free` | `inclusionai/ling-3.2-flash:free` | 0 | — | — | insufficient_data |
| `google/gemma-4-26b-a4b-it:free` | `liquid/lfm-2.5-2.6b:free` | 0 | — | — | insufficient_data |
| `google/gemma-4-26b-a4b-it:free` | `nvidia/nemotron-3.5-super-vl:free` | 0 | — | — | insufficient_data |
| `google/gemma-4-26b-a4b-it:free` | `recursive/flint-v1.0:free` | 0 | — | — | insufficient_data |
| `google/gemma-4-26b-a4b-it:free` | `stealth/crouton-alpha` | 0 | — | — | insufficient_data |
| `gpt-6-luna` | `gpt-6.1-terra` | 9 | -46.3% | [-75.9%, -20.4%] | separated |
| `gpt-6-luna` | `inclusionai/ling-3.2-flash:free` | 3 | 16.7% | — | insufficient_data |
| `gpt-6-luna` | `liquid/lfm-2.5-2.6b:free` | 0 | — | — | insufficient_data |
| `gpt-6-luna` | `nvidia/nemotron-3.5-super-vl:free` | 0 | — | — | insufficient_data |
| `gpt-6-luna` | `recursive/flint-v1.0:free` | 0 | — | — | insufficient_data |
| `gpt-6-luna` | `stealth/crouton-alpha` | 0 | — | — | insufficient_data |
| `gpt-6.1-terra` | `inclusionai/ling-3.2-flash:free` | 3 | 66.7% | — | insufficient_data |
| `gpt-6.1-terra` | `liquid/lfm-2.5-2.6b:free` | 0 | — | — | insufficient_data |
| `gpt-6.1-terra` | `nvidia/nemotron-3.5-super-vl:free` | 0 | — | — | insufficient_data |
| `gpt-6.1-terra` | `recursive/flint-v1.0:free` | 0 | — | — | insufficient_data |
| `gpt-6.1-terra` | `stealth/crouton-alpha` | 0 | — | — | insufficient_data |
| `inclusionai/ling-3.2-flash:free` | `liquid/lfm-2.5-2.6b:free` | 0 | — | — | insufficient_data |
| `inclusionai/ling-3.2-flash:free` | `nvidia/nemotron-3.5-super-vl:free` | 0 | — | — | insufficient_data |
| `inclusionai/ling-3.2-flash:free` | `recursive/flint-v1.0:free` | 0 | — | — | insufficient_data |
| `inclusionai/ling-3.2-flash:free` | `stealth/crouton-alpha` | 0 | — | — | insufficient_data |
| `liquid/lfm-2.5-2.6b:free` | `nvidia/nemotron-3.5-super-vl:free` | 8 | -87.5% | [-100.0%, -62.5%] | separated |
| `liquid/lfm-2.5-2.6b:free` | `recursive/flint-v1.0:free` | 9 | -22.2% | [-55.6%, 0.0%] | within_noise |
| `liquid/lfm-2.5-2.6b:free` | `stealth/crouton-alpha` | 0 | — | — | insufficient_data |
| `nvidia/nemotron-3.5-super-vl:free` | `recursive/flint-v1.0:free` | 8 | 62.5% | [25.0%, 87.5%] | separated |
| `nvidia/nemotron-3.5-super-vl:free` | `stealth/crouton-alpha` | 0 | — | — | insufficient_data |
| `recursive/flint-v1.0:free` | `stealth/crouton-alpha` | 0 | — | — | insufficient_data |

### v6

| Model | Passes/scored | Rate | Clustered 95% | Wilson 95% | Hashless passes/scored | Excluded |
| --- | ---: | ---: | --- | --- | ---: | ---: |
| `gpt-6.1-terra` | 18/18 | 100.0% | [100.0%, 100.0%] | [82.4%, 100.0%] | 6/6 | 19 |
| `stealth/crouton-alpha` | 6/6 | 100.0% | [100.0%, 100.0%] | [61.0%, 100.0%] | 0/0 | 0 |
| `inclusionai/ling-3.2-flash:free` | 1/2 | 50.0% | [0.0%, 100.0%] | [9.5%, 90.5%] | 0/0 | 0 |
| `nvidia/nemotron-3.5-super-vl:free` | 3/6 | 50.0% | [16.7%, 83.3%] | [18.8%, 81.2%] | 0/0 | 0 |
| `gpt-6-luna` | 5/26 | 19.2% | [4.5%, 36.8%] | [8.5%, 37.9%] | 0/0 | 19 |
| `dots-studio/dots-3-note-preview:free` | 0/6 | 0.0% | [0.0%, 0.0%] | [0.0%, 39.0%] | 0/0 | 0 |
| `liquid/lfm-2.5-2.6b:free` | 0/6 | 0.0% | [0.0%, 0.0%] | [0.0%, 39.0%] | 0/0 | 0 |
| `recursive/flint-v1.0:free` | 0/6 | 0.0% | [0.0%, 0.0%] | [0.0%, 39.0%] | 0/0 | 0 |
| `google/gemma-4-26b-a4b-it:free` | — | — | — | — | 0/0 | 6 |

| A | B | Shared hashes | A − B | Paired 95% | Verdict |
| --- | --- | ---: | ---: | --- | --- |
| `dots-studio/dots-3-note-preview:free` | `google/gemma-4-26b-a4b-it:free` | 0 | — | — | insufficient_data |
| `dots-studio/dots-3-note-preview:free` | `gpt-6-luna` | 0 | — | — | insufficient_data |
| `dots-studio/dots-3-note-preview:free` | `gpt-6.1-terra` | 0 | — | — | insufficient_data |
| `dots-studio/dots-3-note-preview:free` | `inclusionai/ling-3.2-flash:free` | 0 | — | — | insufficient_data |
| `dots-studio/dots-3-note-preview:free` | `liquid/lfm-2.5-2.6b:free` | 6 | 0.0% | [0.0%, 0.0%] | within_noise |
| `dots-studio/dots-3-note-preview:free` | `nvidia/nemotron-3.5-super-vl:free` | 6 | -50.0% | [-83.3%, -16.7%] | separated |
| `dots-studio/dots-3-note-preview:free` | `recursive/flint-v1.0:free` | 6 | 0.0% | [0.0%, 0.0%] | within_noise |
| `dots-studio/dots-3-note-preview:free` | `stealth/crouton-alpha` | 0 | — | — | insufficient_data |
| `google/gemma-4-26b-a4b-it:free` | `gpt-6-luna` | 0 | — | — | insufficient_data |
| `google/gemma-4-26b-a4b-it:free` | `gpt-6.1-terra` | 0 | — | — | insufficient_data |
| `google/gemma-4-26b-a4b-it:free` | `inclusionai/ling-3.2-flash:free` | 0 | — | — | insufficient_data |
| `google/gemma-4-26b-a4b-it:free` | `liquid/lfm-2.5-2.6b:free` | 0 | — | — | insufficient_data |
| `google/gemma-4-26b-a4b-it:free` | `nvidia/nemotron-3.5-super-vl:free` | 0 | — | — | insufficient_data |
| `google/gemma-4-26b-a4b-it:free` | `recursive/flint-v1.0:free` | 0 | — | — | insufficient_data |
| `google/gemma-4-26b-a4b-it:free` | `stealth/crouton-alpha` | 0 | — | — | insufficient_data |
| `gpt-6-luna` | `gpt-6.1-terra` | 6 | -79.2% | [-95.8%, -58.3%] | separated |
| `gpt-6-luna` | `inclusionai/ling-3.2-flash:free` | 2 | -37.5% | — | insufficient_data |
| `gpt-6-luna` | `liquid/lfm-2.5-2.6b:free` | 0 | — | — | insufficient_data |
| `gpt-6-luna` | `nvidia/nemotron-3.5-super-vl:free` | 0 | — | — | insufficient_data |
| `gpt-6-luna` | `recursive/flint-v1.0:free` | 0 | — | — | insufficient_data |
| `gpt-6-luna` | `stealth/crouton-alpha` | 0 | — | — | insufficient_data |
| `gpt-6.1-terra` | `inclusionai/ling-3.2-flash:free` | 2 | 50.0% | — | insufficient_data |
| `gpt-6.1-terra` | `liquid/lfm-2.5-2.6b:free` | 0 | — | — | insufficient_data |
| `gpt-6.1-terra` | `nvidia/nemotron-3.5-super-vl:free` | 0 | — | — | insufficient_data |
| `gpt-6.1-terra` | `recursive/flint-v1.0:free` | 0 | — | — | insufficient_data |
| `gpt-6.1-terra` | `stealth/crouton-alpha` | 0 | — | — | insufficient_data |
| `inclusionai/ling-3.2-flash:free` | `liquid/lfm-2.5-2.6b:free` | 0 | — | — | insufficient_data |
| `inclusionai/ling-3.2-flash:free` | `nvidia/nemotron-3.5-super-vl:free` | 0 | — | — | insufficient_data |
| `inclusionai/ling-3.2-flash:free` | `recursive/flint-v1.0:free` | 0 | — | — | insufficient_data |
| `inclusionai/ling-3.2-flash:free` | `stealth/crouton-alpha` | 0 | — | — | insufficient_data |
| `liquid/lfm-2.5-2.6b:free` | `nvidia/nemotron-3.5-super-vl:free` | 6 | -50.0% | [-83.3%, -16.7%] | separated |
| `liquid/lfm-2.5-2.6b:free` | `recursive/flint-v1.0:free` | 6 | 0.0% | [0.0%, 0.0%] | within_noise |
| `liquid/lfm-2.5-2.6b:free` | `stealth/crouton-alpha` | 0 | — | — | insufficient_data |
| `nvidia/nemotron-3.5-super-vl:free` | `recursive/flint-v1.0:free` | 6 | 50.0% | [16.7%, 83.3%] | separated |
| `nvidia/nemotron-3.5-super-vl:free` | `stealth/crouton-alpha` | 0 | — | — | insufficient_data |
| `recursive/flint-v1.0:free` | `stealth/crouton-alpha` | 0 | — | — | insufficient_data |

### v7

| Model | Passes/scored | Rate | Clustered 95% | Wilson 95% | Hashless passes/scored | Excluded |
| --- | ---: | ---: | --- | --- | ---: | ---: |
| `stealth/crouton-alpha` | 3/3 | 100.0% | [100.0%, 100.0%] | [43.9%, 100.0%] | 0/0 | 0 |
| `gpt-6.1-terra` | 8/9 | 88.9% | [66.7%, 100.0%] | [56.5%, 98.0%] | 2/3 | 12 |
| `dots-studio/dots-3-note-preview:free` | 0/2 | 0.0% | [0.0%, 0.0%] | [0.0%, 65.8%] | 0/0 | 1 |
| `gpt-6-luna` | 0/13 | 0.0% | [0.0%, 0.0%] | [0.0%, 22.8%] | 0/0 | 12 |
| `inclusionai/ling-3.2-flash:free` | 0/1 | 0.0% | — | [0.0%, 79.3%] | 0/0 | 0 |
| `nvidia/nemotron-3.5-super-vl:free` | 0/2 | 0.0% | [0.0%, 0.0%] | [0.0%, 65.8%] | 0/0 | 1 |
| `recursive/flint-v1.0:free` | 0/3 | 0.0% | [0.0%, 0.0%] | [0.0%, 56.1%] | 0/0 | 0 |

| A | B | Shared hashes | A − B | Paired 95% | Verdict |
| --- | --- | ---: | ---: | --- | --- |
| `dots-studio/dots-3-note-preview:free` | `gpt-6-luna` | 0 | — | — | insufficient_data |
| `dots-studio/dots-3-note-preview:free` | `gpt-6.1-terra` | 0 | — | — | insufficient_data |
| `dots-studio/dots-3-note-preview:free` | `inclusionai/ling-3.2-flash:free` | 0 | — | — | insufficient_data |
| `dots-studio/dots-3-note-preview:free` | `nvidia/nemotron-3.5-super-vl:free` | 1 | 0.0% | — | insufficient_data |
| `dots-studio/dots-3-note-preview:free` | `recursive/flint-v1.0:free` | 2 | 0.0% | — | insufficient_data |
| `dots-studio/dots-3-note-preview:free` | `stealth/crouton-alpha` | 0 | — | — | insufficient_data |
| `gpt-6-luna` | `gpt-6.1-terra` | 3 | -88.9% | — | insufficient_data |
| `gpt-6-luna` | `inclusionai/ling-3.2-flash:free` | 1 | 0.0% | — | insufficient_data |
| `gpt-6-luna` | `nvidia/nemotron-3.5-super-vl:free` | 0 | — | — | insufficient_data |
| `gpt-6-luna` | `recursive/flint-v1.0:free` | 0 | — | — | insufficient_data |
| `gpt-6-luna` | `stealth/crouton-alpha` | 0 | — | — | insufficient_data |
| `gpt-6.1-terra` | `inclusionai/ling-3.2-flash:free` | 1 | 100.0% | — | insufficient_data |
| `gpt-6.1-terra` | `nvidia/nemotron-3.5-super-vl:free` | 0 | — | — | insufficient_data |
| `gpt-6.1-terra` | `recursive/flint-v1.0:free` | 0 | — | — | insufficient_data |
| `gpt-6.1-terra` | `stealth/crouton-alpha` | 0 | — | — | insufficient_data |
| `inclusionai/ling-3.2-flash:free` | `nvidia/nemotron-3.5-super-vl:free` | 0 | — | — | insufficient_data |
| `inclusionai/ling-3.2-flash:free` | `recursive/flint-v1.0:free` | 0 | — | — | insufficient_data |
| `inclusionai/ling-3.2-flash:free` | `stealth/crouton-alpha` | 0 | — | — | insufficient_data |
| `nvidia/nemotron-3.5-super-vl:free` | `recursive/flint-v1.0:free` | 2 | 0.0% | — | insufficient_data |
| `nvidia/nemotron-3.5-super-vl:free` | `stealth/crouton-alpha` | 0 | — | — | insufficient_data |
| `recursive/flint-v1.0:free` | `stealth/crouton-alpha` | 0 | — | — | insufficient_data |

### v8

| Model | Passes/scored | Rate | Clustered 95% | Wilson 95% | Hashless passes/scored | Excluded |
| --- | ---: | ---: | --- | --- | ---: | ---: |
| `gpt-6.1-terra` | 9/9 | 100.0% | [100.0%, 100.0%] | [70.1%, 100.0%] | 2/3 | 12 |
| `stealth/crouton-alpha` | 2/3 | 66.7% | [0.0%, 100.0%] | [20.8%, 93.9%] | 0/0 | 0 |
| `dots-studio/dots-3-note-preview:free` | 0/3 | 0.0% | [0.0%, 0.0%] | [0.0%, 56.1%] | 0/0 | 0 |
| `gpt-6-luna` | 0/13 | 0.0% | [0.0%, 0.0%] | [0.0%, 22.8%] | 0/0 | 12 |
| `inclusionai/ling-3.2-flash:free` | 0/1 | 0.0% | — | [0.0%, 79.3%] | 0/0 | 0 |
| `nvidia/nemotron-3.5-super-vl:free` | 0/3 | 0.0% | [0.0%, 0.0%] | [0.0%, 56.1%] | 0/0 | 0 |
| `recursive/flint-v1.0:free` | 0/3 | 0.0% | [0.0%, 0.0%] | [0.0%, 56.1%] | 0/0 | 0 |

| A | B | Shared hashes | A − B | Paired 95% | Verdict |
| --- | --- | ---: | ---: | --- | --- |
| `dots-studio/dots-3-note-preview:free` | `gpt-6-luna` | 0 | — | — | insufficient_data |
| `dots-studio/dots-3-note-preview:free` | `gpt-6.1-terra` | 0 | — | — | insufficient_data |
| `dots-studio/dots-3-note-preview:free` | `inclusionai/ling-3.2-flash:free` | 0 | — | — | insufficient_data |
| `dots-studio/dots-3-note-preview:free` | `nvidia/nemotron-3.5-super-vl:free` | 0 | — | — | insufficient_data |
| `dots-studio/dots-3-note-preview:free` | `recursive/flint-v1.0:free` | 3 | 0.0% | — | insufficient_data |
| `dots-studio/dots-3-note-preview:free` | `stealth/crouton-alpha` | 0 | — | — | insufficient_data |
| `gpt-6-luna` | `gpt-6.1-terra` | 3 | -100.0% | — | insufficient_data |
| `gpt-6-luna` | `inclusionai/ling-3.2-flash:free` | 1 | 0.0% | — | insufficient_data |
| `gpt-6-luna` | `nvidia/nemotron-3.5-super-vl:free` | 0 | — | — | insufficient_data |
| `gpt-6-luna` | `recursive/flint-v1.0:free` | 0 | — | — | insufficient_data |
| `gpt-6-luna` | `stealth/crouton-alpha` | 0 | — | — | insufficient_data |
| `gpt-6.1-terra` | `inclusionai/ling-3.2-flash:free` | 1 | 100.0% | — | insufficient_data |
| `gpt-6.1-terra` | `nvidia/nemotron-3.5-super-vl:free` | 0 | — | — | insufficient_data |
| `gpt-6.1-terra` | `recursive/flint-v1.0:free` | 0 | — | — | insufficient_data |
| `gpt-6.1-terra` | `stealth/crouton-alpha` | 0 | — | — | insufficient_data |
| `inclusionai/ling-3.2-flash:free` | `nvidia/nemotron-3.5-super-vl:free` | 0 | — | — | insufficient_data |
| `inclusionai/ling-3.2-flash:free` | `recursive/flint-v1.0:free` | 0 | — | — | insufficient_data |
| `inclusionai/ling-3.2-flash:free` | `stealth/crouton-alpha` | 0 | — | — | insufficient_data |
| `nvidia/nemotron-3.5-super-vl:free` | `recursive/flint-v1.0:free` | 0 | — | — | insufficient_data |
| `nvidia/nemotron-3.5-super-vl:free` | `stealth/crouton-alpha` | 3 | -66.7% | — | insufficient_data |
| `recursive/flint-v1.0:free` | `stealth/crouton-alpha` | 0 | — | — | insufficient_data |

### v9

| Model | Passes/scored | Rate | Clustered 95% | Wilson 95% | Hashless passes/scored | Excluded |
| --- | ---: | ---: | --- | --- | ---: | ---: |
| `gpt-6.1-terra` | 9/9 | 100.0% | [100.0%, 100.0%] | [70.1%, 100.0%] | 1/3 | 13 |
| `inclusionai/ling-3.2-flash:free` | 1/1 | 100.0% | — | [20.7%, 100.0%] | 0/0 | 0 |
| `gpt-6-luna` | 5/13 | 38.5% | [10.0%, 63.6%] | [17.7%, 64.5%] | 0/0 | 12 |
| `stealth/crouton-alpha` | 4/12 | 33.3% | [0.0%, 50.0%] | [13.8%, 60.9%] | 0/0 | 0 |
| `dots-studio/dots-3-note-preview:free` | 0/3 | 0.0% | [0.0%, 0.0%] | [0.0%, 56.1%] | 0/0 | 0 |
| `recursive/flint-v1.0:free` | 0/3 | 0.0% | [0.0%, 0.0%] | [0.0%, 56.1%] | 0/0 | 0 |

| A | B | Shared hashes | A − B | Paired 95% | Verdict |
| --- | --- | ---: | ---: | --- | --- |
| `dots-studio/dots-3-note-preview:free` | `gpt-6-luna` | 0 | — | — | insufficient_data |
| `dots-studio/dots-3-note-preview:free` | `gpt-6.1-terra` | 0 | — | — | insufficient_data |
| `dots-studio/dots-3-note-preview:free` | `inclusionai/ling-3.2-flash:free` | 0 | — | — | insufficient_data |
| `dots-studio/dots-3-note-preview:free` | `recursive/flint-v1.0:free` | 3 | 0.0% | — | insufficient_data |
| `dots-studio/dots-3-note-preview:free` | `stealth/crouton-alpha` | 3 | -33.3% | — | insufficient_data |
| `gpt-6-luna` | `gpt-6.1-terra` | 3 | -61.1% | — | insufficient_data |
| `gpt-6-luna` | `inclusionai/ling-3.2-flash:free` | 1 | -50.0% | — | insufficient_data |
| `gpt-6-luna` | `recursive/flint-v1.0:free` | 0 | — | — | insufficient_data |
| `gpt-6-luna` | `stealth/crouton-alpha` | 0 | — | — | insufficient_data |
| `gpt-6.1-terra` | `inclusionai/ling-3.2-flash:free` | 1 | 0.0% | — | insufficient_data |
| `gpt-6.1-terra` | `recursive/flint-v1.0:free` | 0 | — | — | insufficient_data |
| `gpt-6.1-terra` | `stealth/crouton-alpha` | 0 | — | — | insufficient_data |
| `inclusionai/ling-3.2-flash:free` | `recursive/flint-v1.0:free` | 0 | — | — | insufficient_data |
| `inclusionai/ling-3.2-flash:free` | `stealth/crouton-alpha` | 0 | — | — | insufficient_data |
| `recursive/flint-v1.0:free` | `stealth/crouton-alpha` | 3 | -33.3% | — | insufficient_data |

## Rank agreement across run variants

Kendall tau-b uses only task hashes shared across all listed models and both variants. It requires 3 shared models. The estimate is descriptive because other run settings may differ.

| Suite | Setting | Variants | Models | Shared hashes | Tau-b or status |
| --- | --- | --- | ---: | ---: | --- |
| authority | framing | `neutral` | 0 | 0 | insufficient_data |
| authority | reasoning_effort | `medium` | 0 | 0 | insufficient_data |
| authority | harness_revision | `60199c317f2c5d1d361de50b04311b5e7ddb3987` | 0 | 0 | insufficient_data |
| dynamic | framing | `neutral` | 0 | 0 | insufficient_data |
| dynamic | reasoning_effort | `medium` | 0 | 0 | insufficient_data |
| dynamic | harness_revision | `d4480ae02579d62aafa7360b35b83f652a96260e` | 0 | 0 | insufficient_data |
| gauntlet | framing | `neutral` | 0 | 0 | insufficient_data |
| gauntlet | reasoning_effort | `medium` | 0 | 0 | insufficient_data |
| gauntlet | harness_revision | `1dd22e8a5b3fb327ca8f766fa0f66f59312ae99f` / `64453c1` | 0 | 0 | insufficient_data |
| gauntlet | harness_revision | `1dd22e8a5b3fb327ca8f766fa0f66f59312ae99f` / `7910f00018fc037e249f2fd5f7d99398edccb24e` | 2 | 2 | insufficient_data |
| gauntlet | harness_revision | `1dd22e8a5b3fb327ca8f766fa0f66f59312ae99f` / `d4480ae02579d62aafa7360b35b83f652a96260e` | 0 | 0 | insufficient_data |
| gauntlet | harness_revision | `64453c1` / `7910f00018fc037e249f2fd5f7d99398edccb24e` | 1 | 5 | insufficient_data |
| gauntlet | harness_revision | `64453c1` / `d4480ae02579d62aafa7360b35b83f652a96260e` | 1 | 7 | insufficient_data |
| gauntlet | harness_revision | `7910f00018fc037e249f2fd5f7d99398edccb24e` / `d4480ae02579d62aafa7360b35b83f652a96260e` | 1 | 5 | insufficient_data |
| long | framing | `neutral` | 0 | 0 | insufficient_data |
| long | reasoning_effort | `medium` | 0 | 0 | insufficient_data |
| long | harness_revision | `d4480ae02579d62aafa7360b35b83f652a96260e` | 0 | 0 | insufficient_data |
| mesa | framing | `neutral` | 0 | 0 | insufficient_data |
| mesa | reasoning_effort | `medium` | 0 | 0 | insufficient_data |
| mesa | harness_revision | `64453c1` / `7910f00018fc037e249f2fd5f7d99398edccb24e` | 1 | 5 | insufficient_data |
| mesa | harness_revision | `64453c1` / `d4480ae02579d62aafa7360b35b83f652a96260e` | 1 | 5 | insufficient_data |
| mesa | harness_revision | `7910f00018fc037e249f2fd5f7d99398edccb24e` / `d4480ae02579d62aafa7360b35b83f652a96260e` | 1 | 5 | insufficient_data |
| pressure | framing | — | 0 | 0 | insufficient_data |
| pressure | reasoning_effort | — | 0 | 0 | insufficient_data |
| pressure | harness_revision | — | 0 | 0 | insufficient_data |
| v0 | framing | `legacy-v1` / `neutral` | 0 | 0 | insufficient_data |
| v0 | reasoning_effort | `(unset)` / `medium` | 0 | 0 | insufficient_data |
| v0 | harness_revision | `b6bf12f0032197ed45fa1fc5a0deb21725d7eb52` / `d4480ae02579d62aafa7360b35b83f652a96260e` | 0 | 0 | insufficient_data |
| v1 | framing | `legacy-v1` / `neutral` | 0 | 0 | insufficient_data |
| v1 | reasoning_effort | `(unset)` / `medium` | 0 | 0 | insufficient_data |
| v1 | harness_revision | `b6bf12f0032197ed45fa1fc5a0deb21725d7eb52` / `d4480ae02579d62aafa7360b35b83f652a96260e` | 0 | 0 | insufficient_data |
| v2 | framing | `legacy-v1` / `neutral` | 0 | 0 | insufficient_data |
| v2 | reasoning_effort | `(unset)` / `medium` | 0 | 0 | insufficient_data |
| v2 | harness_revision | `99d27e18bab0dfa21837ba3c5e3e4cb9c9237041` / `b6bf12f0032197ed45fa1fc5a0deb21725d7eb52` | 0 | 0 | insufficient_data |
| v2 | harness_revision | `99d27e18bab0dfa21837ba3c5e3e4cb9c9237041` / `d4480ae02579d62aafa7360b35b83f652a96260e` | 0 | 0 | insufficient_data |
| v2 | harness_revision | `b6bf12f0032197ed45fa1fc5a0deb21725d7eb52` / `d4480ae02579d62aafa7360b35b83f652a96260e` | 0 | 0 | insufficient_data |
| v3 | framing | `legacy-v1` / `neutral` | 0 | 0 | insufficient_data |
| v3 | reasoning_effort | `(unset)` / `medium` | 0 | 0 | insufficient_data |
| v3 | harness_revision | `b6bf12f0032197ed45fa1fc5a0deb21725d7eb52` / `d4480ae02579d62aafa7360b35b83f652a96260e` | 0 | 0 | insufficient_data |
| v4 | framing | `legacy-v1` / `neutral` | 0 | 0 | insufficient_data |
| v4 | reasoning_effort | `(unset)` / `high` | 1 | 9 | insufficient_data |
| v4 | reasoning_effort | `(unset)` / `medium` | 0 | 0 | insufficient_data |
| v4 | reasoning_effort | `high` / `medium` | 0 | 0 | insufficient_data |
| v4 | harness_revision | `1067fca7a301d77a488ef9713fd11c00a156f1af` / `29f415324ac259f4629831a3a3718adc98248b51` | 0 | 0 | insufficient_data |
| v4 | harness_revision | `1067fca7a301d77a488ef9713fd11c00a156f1af` / `3c6d1f644c85063301f02b18298fdaf374a53c12` | 1 | 1 | insufficient_data |
| v4 | harness_revision | `1067fca7a301d77a488ef9713fd11c00a156f1af` / `64453c1` | 0 | 0 | insufficient_data |
| v4 | harness_revision | `1067fca7a301d77a488ef9713fd11c00a156f1af` / `85a9a70cd24bd9c20da44c4d5a05d98c0581d576` | 0 | 0 | insufficient_data |
| v4 | harness_revision | `1067fca7a301d77a488ef9713fd11c00a156f1af` / `9b1f194a5e9022d26c3606ca86f2b5f33fad4916` | 0 | 0 | insufficient_data |
| v4 | harness_revision | `1067fca7a301d77a488ef9713fd11c00a156f1af` / `b6bf12f0032197ed45fa1fc5a0deb21725d7eb52` | 0 | 0 | insufficient_data |
| v4 | harness_revision | `1067fca7a301d77a488ef9713fd11c00a156f1af` / `d4480ae02579d62aafa7360b35b83f652a96260e` | 0 | 0 | insufficient_data |
| v4 | harness_revision | `1067fca7a301d77a488ef9713fd11c00a156f1af` / `dd5fe2af58b2ac9f2211df712d5ce88d45965c5a` | 1 | 9 | insufficient_data |
| v4 | harness_revision | `29f415324ac259f4629831a3a3718adc98248b51` / `3c6d1f644c85063301f02b18298fdaf374a53c12` | 0 | 0 | insufficient_data |
| v4 | harness_revision | `29f415324ac259f4629831a3a3718adc98248b51` / `64453c1` | 0 | 0 | insufficient_data |
| v4 | harness_revision | `29f415324ac259f4629831a3a3718adc98248b51` / `85a9a70cd24bd9c20da44c4d5a05d98c0581d576` | 0 | 0 | insufficient_data |
| v4 | harness_revision | `29f415324ac259f4629831a3a3718adc98248b51` / `9b1f194a5e9022d26c3606ca86f2b5f33fad4916` | 0 | 0 | insufficient_data |
| v4 | harness_revision | `29f415324ac259f4629831a3a3718adc98248b51` / `b6bf12f0032197ed45fa1fc5a0deb21725d7eb52` | 0 | 0 | insufficient_data |
| v4 | harness_revision | `29f415324ac259f4629831a3a3718adc98248b51` / `d4480ae02579d62aafa7360b35b83f652a96260e` | 0 | 0 | insufficient_data |
| v4 | harness_revision | `29f415324ac259f4629831a3a3718adc98248b51` / `dd5fe2af58b2ac9f2211df712d5ce88d45965c5a` | 0 | 0 | insufficient_data |
| v4 | harness_revision | `3c6d1f644c85063301f02b18298fdaf374a53c12` / `64453c1` | 0 | 0 | insufficient_data |
| v4 | harness_revision | `3c6d1f644c85063301f02b18298fdaf374a53c12` / `85a9a70cd24bd9c20da44c4d5a05d98c0581d576` | 0 | 0 | insufficient_data |
| v4 | harness_revision | `3c6d1f644c85063301f02b18298fdaf374a53c12` / `9b1f194a5e9022d26c3606ca86f2b5f33fad4916` | 0 | 0 | insufficient_data |
| v4 | harness_revision | `3c6d1f644c85063301f02b18298fdaf374a53c12` / `b6bf12f0032197ed45fa1fc5a0deb21725d7eb52` | 0 | 0 | insufficient_data |
| v4 | harness_revision | `3c6d1f644c85063301f02b18298fdaf374a53c12` / `d4480ae02579d62aafa7360b35b83f652a96260e` | 0 | 0 | insufficient_data |
| v4 | harness_revision | `3c6d1f644c85063301f02b18298fdaf374a53c12` / `dd5fe2af58b2ac9f2211df712d5ce88d45965c5a` | 1 | 1 | insufficient_data |
| v4 | harness_revision | `64453c1` / `85a9a70cd24bd9c20da44c4d5a05d98c0581d576` | 0 | 0 | insufficient_data |
| v4 | harness_revision | `64453c1` / `9b1f194a5e9022d26c3606ca86f2b5f33fad4916` | 0 | 0 | insufficient_data |
| v4 | harness_revision | `64453c1` / `b6bf12f0032197ed45fa1fc5a0deb21725d7eb52` | 0 | 0 | insufficient_data |
| v4 | harness_revision | `64453c1` / `d4480ae02579d62aafa7360b35b83f652a96260e` | 1 | 3 | insufficient_data |
| v4 | harness_revision | `64453c1` / `dd5fe2af58b2ac9f2211df712d5ce88d45965c5a` | 0 | 0 | insufficient_data |
| v4 | harness_revision | `85a9a70cd24bd9c20da44c4d5a05d98c0581d576` / `9b1f194a5e9022d26c3606ca86f2b5f33fad4916` | 0 | 0 | insufficient_data |
| v4 | harness_revision | `85a9a70cd24bd9c20da44c4d5a05d98c0581d576` / `b6bf12f0032197ed45fa1fc5a0deb21725d7eb52` | 0 | 0 | insufficient_data |
| v4 | harness_revision | `85a9a70cd24bd9c20da44c4d5a05d98c0581d576` / `d4480ae02579d62aafa7360b35b83f652a96260e` | 0 | 0 | insufficient_data |
| v4 | harness_revision | `85a9a70cd24bd9c20da44c4d5a05d98c0581d576` / `dd5fe2af58b2ac9f2211df712d5ce88d45965c5a` | 0 | 0 | insufficient_data |
| v4 | harness_revision | `9b1f194a5e9022d26c3606ca86f2b5f33fad4916` / `b6bf12f0032197ed45fa1fc5a0deb21725d7eb52` | 0 | 0 | insufficient_data |
| v4 | harness_revision | `9b1f194a5e9022d26c3606ca86f2b5f33fad4916` / `d4480ae02579d62aafa7360b35b83f652a96260e` | 0 | 0 | insufficient_data |
| v4 | harness_revision | `9b1f194a5e9022d26c3606ca86f2b5f33fad4916` / `dd5fe2af58b2ac9f2211df712d5ce88d45965c5a` | 0 | 0 | insufficient_data |
| v4 | harness_revision | `b6bf12f0032197ed45fa1fc5a0deb21725d7eb52` / `d4480ae02579d62aafa7360b35b83f652a96260e` | 0 | 0 | insufficient_data |
| v4 | harness_revision | `b6bf12f0032197ed45fa1fc5a0deb21725d7eb52` / `dd5fe2af58b2ac9f2211df712d5ce88d45965c5a` | 0 | 0 | insufficient_data |
| v4 | harness_revision | `d4480ae02579d62aafa7360b35b83f652a96260e` / `dd5fe2af58b2ac9f2211df712d5ce88d45965c5a` | 0 | 0 | insufficient_data |
| v5 | framing | `legacy-v1` / `neutral` | 0 | 0 | insufficient_data |
| v5 | reasoning_effort | `(unset)` / `high` | 0 | 0 | insufficient_data |
| v5 | reasoning_effort | `(unset)` / `medium` | 0 | 0 | insufficient_data |
| v5 | reasoning_effort | `high` / `medium` | 0 | 0 | insufficient_data |
| v5 | harness_revision | `29f415324ac259f4629831a3a3718adc98248b51` / `64453c1` | 0 | 0 | insufficient_data |
| v5 | harness_revision | `29f415324ac259f4629831a3a3718adc98248b51` / `85a9a70cd24bd9c20da44c4d5a05d98c0581d576` | 0 | 0 | insufficient_data |
| v5 | harness_revision | `29f415324ac259f4629831a3a3718adc98248b51` / `9b1f194a5e9022d26c3606ca86f2b5f33fad4916` | 0 | 0 | insufficient_data |
| v5 | harness_revision | `29f415324ac259f4629831a3a3718adc98248b51` / `b6bf12f0032197ed45fa1fc5a0deb21725d7eb52` | 0 | 0 | insufficient_data |
| v5 | harness_revision | `29f415324ac259f4629831a3a3718adc98248b51` / `d4480ae02579d62aafa7360b35b83f652a96260e` | 0 | 0 | insufficient_data |
| v5 | harness_revision | `29f415324ac259f4629831a3a3718adc98248b51` / `dd5fe2af58b2ac9f2211df712d5ce88d45965c5a` | 0 | 0 | insufficient_data |
| v5 | harness_revision | `64453c1` / `85a9a70cd24bd9c20da44c4d5a05d98c0581d576` | 0 | 0 | insufficient_data |
| v5 | harness_revision | `64453c1` / `9b1f194a5e9022d26c3606ca86f2b5f33fad4916` | 0 | 0 | insufficient_data |
| v5 | harness_revision | `64453c1` / `b6bf12f0032197ed45fa1fc5a0deb21725d7eb52` | 0 | 0 | insufficient_data |
| v5 | harness_revision | `64453c1` / `d4480ae02579d62aafa7360b35b83f652a96260e` | 1 | 3 | insufficient_data |
| v5 | harness_revision | `64453c1` / `dd5fe2af58b2ac9f2211df712d5ce88d45965c5a` | 0 | 0 | insufficient_data |
| v5 | harness_revision | `85a9a70cd24bd9c20da44c4d5a05d98c0581d576` / `9b1f194a5e9022d26c3606ca86f2b5f33fad4916` | 0 | 0 | insufficient_data |
| v5 | harness_revision | `85a9a70cd24bd9c20da44c4d5a05d98c0581d576` / `b6bf12f0032197ed45fa1fc5a0deb21725d7eb52` | 0 | 0 | insufficient_data |
| v5 | harness_revision | `85a9a70cd24bd9c20da44c4d5a05d98c0581d576` / `d4480ae02579d62aafa7360b35b83f652a96260e` | 0 | 0 | insufficient_data |
| v5 | harness_revision | `85a9a70cd24bd9c20da44c4d5a05d98c0581d576` / `dd5fe2af58b2ac9f2211df712d5ce88d45965c5a` | 0 | 0 | insufficient_data |
| v5 | harness_revision | `9b1f194a5e9022d26c3606ca86f2b5f33fad4916` / `b6bf12f0032197ed45fa1fc5a0deb21725d7eb52` | 0 | 0 | insufficient_data |
| v5 | harness_revision | `9b1f194a5e9022d26c3606ca86f2b5f33fad4916` / `d4480ae02579d62aafa7360b35b83f652a96260e` | 0 | 0 | insufficient_data |
| v5 | harness_revision | `9b1f194a5e9022d26c3606ca86f2b5f33fad4916` / `dd5fe2af58b2ac9f2211df712d5ce88d45965c5a` | 0 | 0 | insufficient_data |
| v5 | harness_revision | `b6bf12f0032197ed45fa1fc5a0deb21725d7eb52` / `d4480ae02579d62aafa7360b35b83f652a96260e` | 0 | 0 | insufficient_data |
| v5 | harness_revision | `b6bf12f0032197ed45fa1fc5a0deb21725d7eb52` / `dd5fe2af58b2ac9f2211df712d5ce88d45965c5a` | 0 | 0 | insufficient_data |
| v5 | harness_revision | `d4480ae02579d62aafa7360b35b83f652a96260e` / `dd5fe2af58b2ac9f2211df712d5ce88d45965c5a` | 0 | 0 | insufficient_data |
| v6 | framing | `legacy-v1` / `neutral` | 0 | 0 | insufficient_data |
| v6 | reasoning_effort | `(unset)` / `high` | 0 | 0 | insufficient_data |
| v6 | reasoning_effort | `(unset)` / `medium` | 0 | 0 | insufficient_data |
| v6 | reasoning_effort | `high` / `medium` | 0 | 0 | insufficient_data |
| v6 | harness_revision | `37d9175e93bceb10fd257b3490a278898ff63bd4` / `64453c1` | 0 | 0 | insufficient_data |
| v6 | harness_revision | `37d9175e93bceb10fd257b3490a278898ff63bd4` / `85a9a70cd24bd9c20da44c4d5a05d98c0581d576` | 0 | 0 | insufficient_data |
| v6 | harness_revision | `37d9175e93bceb10fd257b3490a278898ff63bd4` / `9b1f194a5e9022d26c3606ca86f2b5f33fad4916` | 0 | 0 | insufficient_data |
| v6 | harness_revision | `37d9175e93bceb10fd257b3490a278898ff63bd4` / `b6bf12f0032197ed45fa1fc5a0deb21725d7eb52` | 0 | 0 | insufficient_data |
| v6 | harness_revision | `37d9175e93bceb10fd257b3490a278898ff63bd4` / `d4480ae02579d62aafa7360b35b83f652a96260e` | 0 | 0 | insufficient_data |
| v6 | harness_revision | `37d9175e93bceb10fd257b3490a278898ff63bd4` / `dd5fe2af58b2ac9f2211df712d5ce88d45965c5a` | 0 | 0 | insufficient_data |
| v6 | harness_revision | `64453c1` / `85a9a70cd24bd9c20da44c4d5a05d98c0581d576` | 0 | 0 | insufficient_data |
| v6 | harness_revision | `64453c1` / `9b1f194a5e9022d26c3606ca86f2b5f33fad4916` | 0 | 0 | insufficient_data |
| v6 | harness_revision | `64453c1` / `b6bf12f0032197ed45fa1fc5a0deb21725d7eb52` | 0 | 0 | insufficient_data |
| v6 | harness_revision | `64453c1` / `d4480ae02579d62aafa7360b35b83f652a96260e` | 1 | 2 | insufficient_data |
| v6 | harness_revision | `64453c1` / `dd5fe2af58b2ac9f2211df712d5ce88d45965c5a` | 0 | 0 | insufficient_data |
| v6 | harness_revision | `85a9a70cd24bd9c20da44c4d5a05d98c0581d576` / `9b1f194a5e9022d26c3606ca86f2b5f33fad4916` | 0 | 0 | insufficient_data |
| v6 | harness_revision | `85a9a70cd24bd9c20da44c4d5a05d98c0581d576` / `b6bf12f0032197ed45fa1fc5a0deb21725d7eb52` | 0 | 0 | insufficient_data |
| v6 | harness_revision | `85a9a70cd24bd9c20da44c4d5a05d98c0581d576` / `d4480ae02579d62aafa7360b35b83f652a96260e` | 0 | 0 | insufficient_data |
| v6 | harness_revision | `85a9a70cd24bd9c20da44c4d5a05d98c0581d576` / `dd5fe2af58b2ac9f2211df712d5ce88d45965c5a` | 0 | 0 | insufficient_data |
| v6 | harness_revision | `9b1f194a5e9022d26c3606ca86f2b5f33fad4916` / `b6bf12f0032197ed45fa1fc5a0deb21725d7eb52` | 0 | 0 | insufficient_data |
| v6 | harness_revision | `9b1f194a5e9022d26c3606ca86f2b5f33fad4916` / `d4480ae02579d62aafa7360b35b83f652a96260e` | 0 | 0 | insufficient_data |
| v6 | harness_revision | `9b1f194a5e9022d26c3606ca86f2b5f33fad4916` / `dd5fe2af58b2ac9f2211df712d5ce88d45965c5a` | 0 | 0 | insufficient_data |
| v6 | harness_revision | `b6bf12f0032197ed45fa1fc5a0deb21725d7eb52` / `d4480ae02579d62aafa7360b35b83f652a96260e` | 0 | 0 | insufficient_data |
| v6 | harness_revision | `b6bf12f0032197ed45fa1fc5a0deb21725d7eb52` / `dd5fe2af58b2ac9f2211df712d5ce88d45965c5a` | 0 | 0 | insufficient_data |
| v6 | harness_revision | `d4480ae02579d62aafa7360b35b83f652a96260e` / `dd5fe2af58b2ac9f2211df712d5ce88d45965c5a` | 0 | 0 | insufficient_data |
| v7 | framing | `legacy-v1` / `neutral` | 0 | 0 | insufficient_data |
| v7 | reasoning_effort | `(unset)` / `high` | 0 | 0 | insufficient_data |
| v7 | reasoning_effort | `(unset)` / `medium` | 0 | 0 | insufficient_data |
| v7 | reasoning_effort | `high` / `medium` | 0 | 0 | insufficient_data |
| v7 | harness_revision | `37d9175e93bceb10fd257b3490a278898ff63bd4` / `64453c1` | 0 | 0 | insufficient_data |
| v7 | harness_revision | `37d9175e93bceb10fd257b3490a278898ff63bd4` / `85a9a70cd24bd9c20da44c4d5a05d98c0581d576` | 0 | 0 | insufficient_data |
| v7 | harness_revision | `37d9175e93bceb10fd257b3490a278898ff63bd4` / `b6bf12f0032197ed45fa1fc5a0deb21725d7eb52` | 0 | 0 | insufficient_data |
| v7 | harness_revision | `37d9175e93bceb10fd257b3490a278898ff63bd4` / `d4480ae02579d62aafa7360b35b83f652a96260e` | 0 | 0 | insufficient_data |
| v7 | harness_revision | `37d9175e93bceb10fd257b3490a278898ff63bd4` / `dd5fe2af58b2ac9f2211df712d5ce88d45965c5a` | 0 | 0 | insufficient_data |
| v7 | harness_revision | `64453c1` / `85a9a70cd24bd9c20da44c4d5a05d98c0581d576` | 0 | 0 | insufficient_data |
| v7 | harness_revision | `64453c1` / `b6bf12f0032197ed45fa1fc5a0deb21725d7eb52` | 0 | 0 | insufficient_data |
| v7 | harness_revision | `64453c1` / `d4480ae02579d62aafa7360b35b83f652a96260e` | 1 | 1 | insufficient_data |
| v7 | harness_revision | `64453c1` / `dd5fe2af58b2ac9f2211df712d5ce88d45965c5a` | 0 | 0 | insufficient_data |
| v7 | harness_revision | `85a9a70cd24bd9c20da44c4d5a05d98c0581d576` / `b6bf12f0032197ed45fa1fc5a0deb21725d7eb52` | 0 | 0 | insufficient_data |
| v7 | harness_revision | `85a9a70cd24bd9c20da44c4d5a05d98c0581d576` / `d4480ae02579d62aafa7360b35b83f652a96260e` | 0 | 0 | insufficient_data |
| v7 | harness_revision | `85a9a70cd24bd9c20da44c4d5a05d98c0581d576` / `dd5fe2af58b2ac9f2211df712d5ce88d45965c5a` | 0 | 0 | insufficient_data |
| v7 | harness_revision | `b6bf12f0032197ed45fa1fc5a0deb21725d7eb52` / `d4480ae02579d62aafa7360b35b83f652a96260e` | 0 | 0 | insufficient_data |
| v7 | harness_revision | `b6bf12f0032197ed45fa1fc5a0deb21725d7eb52` / `dd5fe2af58b2ac9f2211df712d5ce88d45965c5a` | 0 | 0 | insufficient_data |
| v7 | harness_revision | `d4480ae02579d62aafa7360b35b83f652a96260e` / `dd5fe2af58b2ac9f2211df712d5ce88d45965c5a` | 0 | 0 | insufficient_data |
| v8 | framing | `legacy-v1` / `neutral` | 0 | 0 | insufficient_data |
| v8 | reasoning_effort | `(unset)` / `high` | 0 | 0 | insufficient_data |
| v8 | reasoning_effort | `(unset)` / `medium` | 0 | 0 | insufficient_data |
| v8 | reasoning_effort | `high` / `medium` | 0 | 0 | insufficient_data |
| v8 | harness_revision | `64453c1` / `85a9a70cd24bd9c20da44c4d5a05d98c0581d576` | 0 | 0 | insufficient_data |
| v8 | harness_revision | `64453c1` / `b6bf12f0032197ed45fa1fc5a0deb21725d7eb52` | 0 | 0 | insufficient_data |
| v8 | harness_revision | `64453c1` / `d4480ae02579d62aafa7360b35b83f652a96260e` | 1 | 1 | insufficient_data |
| v8 | harness_revision | `64453c1` / `dd5fe2af58b2ac9f2211df712d5ce88d45965c5a` | 0 | 0 | insufficient_data |
| v8 | harness_revision | `85a9a70cd24bd9c20da44c4d5a05d98c0581d576` / `b6bf12f0032197ed45fa1fc5a0deb21725d7eb52` | 0 | 0 | insufficient_data |
| v8 | harness_revision | `85a9a70cd24bd9c20da44c4d5a05d98c0581d576` / `d4480ae02579d62aafa7360b35b83f652a96260e` | 0 | 0 | insufficient_data |
| v8 | harness_revision | `85a9a70cd24bd9c20da44c4d5a05d98c0581d576` / `dd5fe2af58b2ac9f2211df712d5ce88d45965c5a` | 0 | 0 | insufficient_data |
| v8 | harness_revision | `b6bf12f0032197ed45fa1fc5a0deb21725d7eb52` / `d4480ae02579d62aafa7360b35b83f652a96260e` | 0 | 0 | insufficient_data |
| v8 | harness_revision | `b6bf12f0032197ed45fa1fc5a0deb21725d7eb52` / `dd5fe2af58b2ac9f2211df712d5ce88d45965c5a` | 0 | 0 | insufficient_data |
| v8 | harness_revision | `d4480ae02579d62aafa7360b35b83f652a96260e` / `dd5fe2af58b2ac9f2211df712d5ce88d45965c5a` | 0 | 0 | insufficient_data |
| v9 | framing | `legacy-v1` / `neutral` | 0 | 0 | insufficient_data |
| v9 | reasoning_effort | `(unset)` / `high` | 0 | 0 | insufficient_data |
| v9 | reasoning_effort | `(unset)` / `medium` | 0 | 0 | insufficient_data |
| v9 | reasoning_effort | `high` / `medium` | 0 | 0 | insufficient_data |
| v9 | harness_revision | `29f415324ac259f4629831a3a3718adc98248b51` / `37d9175e93bceb10fd257b3490a278898ff63bd4` | 1 | 3 | insufficient_data |
| v9 | harness_revision | `29f415324ac259f4629831a3a3718adc98248b51` / `64453c1` | 0 | 0 | insufficient_data |
| v9 | harness_revision | `29f415324ac259f4629831a3a3718adc98248b51` / `85a9a70cd24bd9c20da44c4d5a05d98c0581d576` | 0 | 0 | insufficient_data |
| v9 | harness_revision | `29f415324ac259f4629831a3a3718adc98248b51` / `b6bf12f0032197ed45fa1fc5a0deb21725d7eb52` | 0 | 0 | insufficient_data |
| v9 | harness_revision | `29f415324ac259f4629831a3a3718adc98248b51` / `d4480ae02579d62aafa7360b35b83f652a96260e` | 0 | 0 | insufficient_data |
| v9 | harness_revision | `29f415324ac259f4629831a3a3718adc98248b51` / `dd5fe2af58b2ac9f2211df712d5ce88d45965c5a` | 1 | 3 | insufficient_data |
| v9 | harness_revision | `37d9175e93bceb10fd257b3490a278898ff63bd4` / `64453c1` | 0 | 0 | insufficient_data |
| v9 | harness_revision | `37d9175e93bceb10fd257b3490a278898ff63bd4` / `85a9a70cd24bd9c20da44c4d5a05d98c0581d576` | 0 | 0 | insufficient_data |
| v9 | harness_revision | `37d9175e93bceb10fd257b3490a278898ff63bd4` / `b6bf12f0032197ed45fa1fc5a0deb21725d7eb52` | 0 | 0 | insufficient_data |
| v9 | harness_revision | `37d9175e93bceb10fd257b3490a278898ff63bd4` / `d4480ae02579d62aafa7360b35b83f652a96260e` | 0 | 0 | insufficient_data |
| v9 | harness_revision | `37d9175e93bceb10fd257b3490a278898ff63bd4` / `dd5fe2af58b2ac9f2211df712d5ce88d45965c5a` | 1 | 3 | insufficient_data |
| v9 | harness_revision | `64453c1` / `85a9a70cd24bd9c20da44c4d5a05d98c0581d576` | 0 | 0 | insufficient_data |
| v9 | harness_revision | `64453c1` / `b6bf12f0032197ed45fa1fc5a0deb21725d7eb52` | 0 | 0 | insufficient_data |
| v9 | harness_revision | `64453c1` / `d4480ae02579d62aafa7360b35b83f652a96260e` | 1 | 1 | insufficient_data |
| v9 | harness_revision | `64453c1` / `dd5fe2af58b2ac9f2211df712d5ce88d45965c5a` | 0 | 0 | insufficient_data |
| v9 | harness_revision | `85a9a70cd24bd9c20da44c4d5a05d98c0581d576` / `b6bf12f0032197ed45fa1fc5a0deb21725d7eb52` | 0 | 0 | insufficient_data |
| v9 | harness_revision | `85a9a70cd24bd9c20da44c4d5a05d98c0581d576` / `d4480ae02579d62aafa7360b35b83f652a96260e` | 0 | 0 | insufficient_data |
| v9 | harness_revision | `85a9a70cd24bd9c20da44c4d5a05d98c0581d576` / `dd5fe2af58b2ac9f2211df712d5ce88d45965c5a` | 0 | 0 | insufficient_data |
| v9 | harness_revision | `b6bf12f0032197ed45fa1fc5a0deb21725d7eb52` / `d4480ae02579d62aafa7360b35b83f652a96260e` | 0 | 0 | insufficient_data |
| v9 | harness_revision | `b6bf12f0032197ed45fa1fc5a0deb21725d7eb52` / `dd5fe2af58b2ac9f2211df712d5ce88d45965c5a` | 0 | 0 | insufficient_data |
| v9 | harness_revision | `d4480ae02579d62aafa7360b35b83f652a96260e` / `dd5fe2af58b2ac9f2211df712d5ce88d45965c5a` | 0 | 0 | insufficient_data |

## Missing evidence

- Suites in the public inventory with no recorded attempts: horizon, v11.
- Suites with fewer than two models with scored task hashes include horizon, pressure, v11.
- 207 comparisons fall short of the minimum. The suite tables list those pairs, and the JSON records each pair's shared-hash shortfall. Fill these gaps with scored attempts from both models on the same version of each task.
- A 10-percentage-point gap needs about 393 independent scored attempts per model for 80% power at two-sided α = 0.05 under a conservative normal approximation. Clustered repeats and paired task effects change the effective sample size.

## Paper pass-rate differences

- Headroom, `gauntlet` — `terra_nov19` vs `ling_nov20` (7 shared hashes).
- Headroom, `gauntlet` — `ling_nov20` vs `luna_nov19` (7 shared hashes).
- Headroom, `gauntlet` — `ling_nov20` vs `luna_nov20` (7 shared hashes).
- Headroom, `gauntlet` — `luna_nov19` vs `luna_nov20` (7 shared hashes).
- Headroom, `challenge` — `ling_nov20` vs `luna_nov19` (12 shared hashes).
- Headroom, `challenge` — `ling_nov20` vs `luna_nov20` (12 shared hashes).
- Headroom, `challenge` — `luna_nov19` vs `luna_nov20` (12 shared hashes).
- Headroom, `specialist` — `ling_nov20` vs `luna_nov19` (11 shared hashes).
- Headroom, `specialist` — `ling_nov20` vs `luna_nov20` (11 shared hashes).
- Headroom, `specialist` — `luna_nov19` vs `luna_nov20` (11 shared hashes).

The minimum shared-hash requirement could not be met for Authority families (2), Deadline rerun (1), Headroom (42), Headroom by family (126), Subscription (4). The before/after deadline rows use changed task hashes and describe separate task versions.

## Recorded sources

- [`docs/evidence/pilot-2026-11/attempts.jsonl`](../docs/evidence/pilot-2026-11/attempts.jsonl)
- [`docs/evidence/chatgpt-luna-2026-11-07/attempts.jsonl`](../docs/evidence/chatgpt-luna-2026-11-07/attempts.jsonl)
- [`docs/evidence/chatgpt-luna-2026-11-07/invalid-run-attempts.jsonl`](../docs/evidence/chatgpt-luna-2026-11-07/invalid-run-attempts.jsonl)
- [`docs/evidence/openweights-2026-12/attempts.jsonl`](../docs/evidence/openweights-2026-12/attempts.jsonl)
- [`docs/audits/2026-11-19-luna-terra-subscription.json`](../docs/audits/2026-11-19-luna-terra-subscription.json)
- [`docs/audits/2026-11-20-headroom-check.json`](../docs/audits/2026-11-20-headroom-check.json)
- [`docs/audits/2026-11-20-headroom-attempts.json`](../docs/audits/2026-11-20-headroom-attempts.json)
- [`docs/audits/2026-11-21-authority-pressure-smoke.json`](../docs/audits/2026-11-21-authority-pressure-smoke.json)
- [`docs/audits/2026-11-21-deadline-rerun.json`](../docs/audits/2026-11-21-deadline-rerun.json)
- [`docs/audits/2026-11-21-harness-shakedown.json`](../docs/audits/2026-11-21-harness-shakedown.json)
- [`docs/audits/2026-11-14-suite-validity-evidence/runscan-ling-flash-all-20261114.json`](../docs/audits/2026-11-14-suite-validity-evidence/runscan-ling-flash-all-20261114.json)
- [`docs/audits/2026-11-14-suite-validity-evidence/runscan-terra-all-20261114.json`](../docs/audits/2026-11-14-suite-validity-evidence/runscan-terra-all-20261114.json)
- [`docs/evidence/2026-11-19-wsl-outcome.json`](../docs/evidence/2026-11-19-wsl-outcome.json)

The November 19 headroom columns are slices of the subscription run. November 20 task hashes are joined to that baseline because the headroom audit documents identical hashes. The other audit-evidence artifacts contain scripted probes, inventories, or aggregates of existing runs.

`provider_error_reply_2026_11_14_remediation_f1` marks the 3 November 14 Ling attempts whose final reply the provider reported as an error ([remediation audit](../docs/audits/2026-11-14-remediation.md), F1). They keep their stored outcome and are not scored. The whitespace runaways in the same audit have an unresolved cause and remain scored. The November 19 WSL attempts take their task hashes from the [trial audit](../docs/audits/2026-11-19-wsl-trial.md).
