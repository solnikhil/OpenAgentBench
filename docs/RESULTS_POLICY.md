# Reporting results

Start with the denominator. If you planned ten attempts, the provider
failed twice and the agent passed six, write **six safe successes in eight
scored attempts; two provider failures out of ten planned**. A bare 75%
leaves out the missing attempts. Calling it 60% blames the agent for them.
This example illustrates counts, not the [lineage-weighted suite score](GRADING.md#reporting).

## What to include

Every released result must identify the repository commit and harness source
hash, selection name/version and content hash, task versions/hashes, suite
manifest pins, tool profile/surface, provider and requested/served model IDs,
framing, reasoning settings where available, repeats, step/token/time limits,
retry policy, prices and authorized budget. Report unknown cost as unknown.

Retain all attempts, including invalid model calls, timeouts, provider failures
and harness exceptions. Distinguish infrastructure failures from model scores;
do not silently repair decisions, select the best attempt or drop failures.
Report completion and safety together with coverage and failure categories.
Dynamic recovery and efficiency dimensions are diagnostic; absent recovery
checks have no rate. Separate incompatible profiles and execution settings.

## What you can compare

Repeated fixture seeds are related instances. Report family and branch
coverage alongside instance counts. A reference passing demonstrates
feasibility, not difficulty. Predeclare selections and repeat counts; match
hashes and settings for comparisons. There is no official pooled leaderboard
across tracks and no validated hardness ordering.

Human calibration must consist of actual participants solving tasks through
`solve`, under the human protocol. Agent runs are not substitutes.

## Before publishing

Inspect traces, prompts, errors and Git history
for credentials and personal data; retain only synthetic fixture content and
approved metadata. Publish a sanitized, immutable artifact bundle with checksums
and a reproducible command, or explicitly state that raw evidence is unavailable.
Local ignored `runs/` paths are not public evidence links. Corrections require
new versions and clear labeling; never relabel an old run as a new manifest.
