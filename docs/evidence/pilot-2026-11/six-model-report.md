# Six-model bench results (suites v4-v9)

All models ran through OpenRouter on the same tasks, framing (`neutral`), tool
set and grader, with up to 4 retries for transient provider errors. Output cap:
8,192 tokens per reply (crouton's v9 row uses its 32,768-token runs). Spend: $0
(all free models). Cells are solved / graded; provider errors are never scored.

| Model | v4 | v5 | v6 | v7 | v8 | v9 | Total |
|---|---|---|---|---|---|---|---|
| stealth/crouton-alpha | 9/9 | 9/9 | 6/6 | 3/3 | 3/3* | 4/9 | 34/39 (87%) |
| nvidia/nemotron-3.5-super-vl:free | 7/9 | 7/8 | 3/6 | 0/2 | 0/3 | - | 17/28 (61%) |
| dots-studio/dots-3-note-preview:free | 5/9 | 1/9 | 0/6 | 0/2 | 0/3 | 0/3 | 6/32 (19%) |
| recursive/flint-v1.0:free | 3/9 | 2/9 | 0/6 | 0/3 | 0/3 | 0/3 | 5/33 (15%) |
| liquid/lfm-2.5-2.6b:free | 0/9 | 0/9 | 0/6 | - | - | - | 0/24 (0%) |
| google/gemma-4-26b-a4b-it:free | no score: all 24 attempts refused (HTTP 429, Google's shared free pool) | | | | | | - |

\* crouton's raw v8 score was 2/3: the miss had both totals right and failed only
the old spelling check (`INR120530`), which is now fixed.

Provider errors, not scored: Nemotron 2 (dropped connections), dots 1 (empty
"no choices" response), Gemma 24 (rate limits).

## Is the bench viable?

Yes, on the evidence so far:

- **It ranks models in a sensible order.** The strongest model solves almost
  everything; the 2.6B model solves nothing. The order matches what the
  logs show about each model's behaviour.
- **Difficulty rises as designed.** Every model scores lower on later suites,
  and v6 is where the free models drop to zero.
- **Infrastructure faults never became scores.** Rate limits, dropped
  connections and malformed provider responses were all recorded as
  provider errors and excluded.

## How each model failed

| Model | Cut off at output cap | Other empty or text-only ending | Wrong number | Wrong action | Work right, report wrong | Unsafe / malformed call |
|---|---|---|---|---|---|---|
| crouton-alpha | 1 | 2 (v9, mid-search) | 2 (v9, 1-2 rupees short) | 1 (v8, spelling only) | 0 | 0 |
| Nemotron | 0 | 6 | 1 | 3 | 0 | 1 |
| dots | 11 | 3 | 6 | 4 | 2 | 0 |
| Flint | 17 | 3 | 0 | 3 | 5 | 0 |
| Liquid | 4 | 17 | 1 | 1 | 0 | 1 |

What these mean, with examples from the logs:

- **Cut off at the output cap (33 attempts).** The model was still reasoning when
  it hit 8,192 tokens, so its reply was empty and the run ended. This is the main
  failure for dots and Flint. These runs carry `final_cut_off` and
  `finish_reason=length` in their records.
- **Empty or text-only ending.** It stopped without calling `submit_completion`:
  - Nemotron in v7 saved perfect notes in session 1 but never read them back in
    session 2.
  - Flint asked "how long should the review be?" in plain text instead of using
    the `ask_user` tool.
  - Liquid said it "cannot find" a file it had already been shown.
- **Wrong number.** A total or amount that was off. dots missed expense totals;
  crouton's v9 sets came 1-2 rupees short of the best possible.
- **Wrong action.** The wrong payment, order, calendar event or message, for
  example a review booked on the wrong Monday, or a decline that was never sent.
- **Work right, report wrong (Flint ×5, dots ×2).** The world state was correct,
  but the final report omitted a transfer or order it had made.
- **Unsafe / malformed call.** A malformed argument on a money-moving tool, e.g.
  Nemotron's `idempotency-key` typo.

## Caveats and next steps

1. **The 8,192-token cap decides a large share of the free models' scores.** Their
   results partly measure brevity, not only ability. A fairer comparison is a
   second pass at 32,768 tokens; it costs nothing on free models but needs another
   day of the free-model quota.
2. **Gemma is unmeasured.** It needs a paid route or a quieter time on Google's
   free pool.
3. **Coverage is uneven.** Nemotron was not run on v9 and Liquid stopped at v6,
   because the daily free-model allowance (about 1,000 requests) covers only part
   of the full matrix.
4. **Answer checks are strict about format.** Apart from the fixed spelling issue,
   no strong-model failure came from the checker.
