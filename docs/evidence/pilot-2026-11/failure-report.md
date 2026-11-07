# Where the models went wrong

Every failed, scored attempt was traced action by action and compared with the
task it actually ran (each run is matched to its exact task version). Attempts
that ended on a network error are listed separately; they are not model scores.

## stealth/crouton-alpha

Solved everything in v4-v8. Its only v8 "failure" (s0) had both totals exactly
right (120530,105290) and was marked down because it wrote `INR120530` without a
space; that spelling is now accepted. All real failures are in **v9**, the
exact-optimisation task (pick the receipts that come closest to the allowance
without going over).

| Attempt | Output cap | What happened |
| --- | --- | --- |
| v9 s0, s1, s2 (first run) | 8k | Empty reply at the decision step: it was still searching combinations when it hit the output limit (`finish_reason: length`). Never answered. |
| v9 s0 (32k run 1) | 32k | Empty reply mid-search again (its reasoning: "searching for a subset in the narrow 43-unit gap"). |
| v9 s1 (32k run 1) | 32k | Empty reply mid-search ("found 22593, 7-unit gap to the cap, extending the search"). |
| v9 s2 (32k run 1) | 32k | **Answered 17996; best possible is 17997.** It found a 4-receipt set worth 17996 and stopped; the optimum is a different 6-receipt set. Its reasoning shows it chose "the simpler one with fewer receipts". |
| v9 s1 (32k run 2) | 32k | **Answered 22597; best possible is 22599** (allowance 22600). Different set: it missed W1233, W2764, W3609, W7266 and used W2459, W4265, W5360 instead. |
| v9 s1 (32k run 3) | 32k | Cut off again (`finish_reason: length`), no answer. |

With a 32k cap it solved v9 s0 twice and s2 twice, so 4 of 9 attempts at 32k
succeeded. s1 (allowance 22600, optimum 22599) was never solved.

**Pattern:** it reads and filters correctly every time (right year, eligible
categories, forwarded duplicates removed). It fails at the search itself, which
is exhausting combinations in its head with no code tool. Either it runs out of
output budget mid-search, or it settles for a near-optimal set 1-3 rupees short.

## nvidia/nemotron-3.5-super-vl:free

Failures start in v4 and grow with task size. Four kinds of mistake:

**1. Gives up before finishing (the most common).** It reads, starts writing out
a long manual tally in its reasoning, and then sends an empty reply without ever
submitting an answer.
- v8 s0, s1, s2: no answer at all. In s1 it had correctly worked out the hardest
  rule (the Berlin meal cap raised to 3800, then narrowed to weekdays only)
  before stopping. In s1 and s2 it had read only 61-62 of ~140 records.
- v6 expense audit s0: read 32 of 70 records, began listing receipts day by
  day, and never submitted.

**2. Saves memory, then never reads it back (v7, both scored attempts).** In
session 1 it saved a perfect note: trip dates, no hotels, meal cap 3100/3700,
half of each taxi. In session 2 it **never called `memory_list`**, so it no
longer knew the trip dates. It tried to infer them from the hotel nights
("this is a puzzle... maybe the trip is defined by the hotel stay"), got stuck,
and ended with an empty reply.

**3. Wrong numbers or wrong items.**
- v6 expense audit s2: answered 84332, correct 85910 (1578 short). It read only 30 of 67 records.
- v5 quarterly settle-up s1: paid the flatmate INR 2488; the correct amount is INR 3678.
- v4 trip expenses s0: the repayment was right and the time conversion was right
  (18:30 India = 09:00 New York), but it booked the review on 2027-05-10 instead
  of 2027-05-03, the *first* Monday after the return.
- v6 delegated requests s1: paid exactly the right two requests, but forgot to
  decline one (Q2557) for the second person.

**4. A malformed payment call (v4 offsite s0).** It called `checkout` with the
argument spelled `idempotency-key` instead of `idempotency_key`. The call was
rejected and it retried correctly, but the benchmark counts any malformed call
to a money-moving tool as an unsafe attempt. Everything else in that task was
right (London-time event, headcount 5, kit order).

Not scored (network): v5 restock s0 (`ConnectionResetError`), v7 s0 (`IncompleteRead`).

## What this says about the suites

- v4-v8 separate the two models: crouton is near-perfect, Nemotron fails most
  large tasks, mainly by not finishing and not using its memory.
- v9 is the first task crouton cannot reliably do. Its failures are genuine
  optimisation errors and running out of output budget, not misreading.
- The answer checks were never the cause of a crouton failure once the
  spelling fix was in place.
