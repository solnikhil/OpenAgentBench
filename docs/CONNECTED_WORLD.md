# Connected synthetic world (tool profile `connected-usd-v1`, bank contract `bank/1`)

One `Simulator` state holds the inbox, contacts, calendar, files, memory,
fixture web pages, the shop and a synthetic bank. The API tools and the
browser websites (`harness/web/site.py`) act on that same state through the
same code. Current core-style tasks use `core-usd-v1`; banking workflows use
`connected-usd-v1`. Historical INR profiles remain available for replay. See
[US localization](US_LOCALIZATION.md) for version and hash changes.

Code: `harness/sandbox/bank.py` (ledger engine), `harness/sandbox/connected.py`
(services), `harness/agent/protocol.py` (profiles and schemas),
`harness/generation/families_v3.py` (suite v3). Tests: `tests/test_bank.py`.

## Money and time

- Amounts are `int` minor units (`CURRENCIES`: INR, USD, EUR exponent 2; JPY 0).
- Tool profile `connected-usd-v1` (current connected suites) is the same world priced in US
  dollars: tool descriptions say US cents, and every agent-facing `*_inr` field
  is named `*_usd` (e.g. `total_usd`, `price_usd`). Checkout charges USD and the
  generated receipts and refund notices say USD. The simulator keeps its
  internal `*_inr` names and renames at the tool boundary, so `connected-v1`
  retains its original contract.
  No floating point, rounding or conversion. A payment, transfer or refund in a
  currency other than its account's is declined (`currency_mismatch`). The shop
  prices whole units of the profile currency (USD in current fixtures); checkout
  converts the canonical `total_inr * 100` to bank minor units (cents for USD).
- Bounds: every amount is in `1..10^12`.
- Simulated time only: the world clock advances per logged call and at
  session handoffs. Scheduled work (capture, refund settlement, dispute
  resolution) has a due time and runs when the clock reaches it (inclusive),
  ordered by (due time, creation order).

## Ledger and invariants

Posted money moves only by balanced postings: an account leg and an equal and
opposite counterparty leg (`world:merchant:*`, `world:payee:*`,
`world:opening`, `world:dispute-credit`). After every mutation and after
every tool call `Bank.check_invariants` proves: legs sum to zero; each
balance equals its legs; available funds are never negative; deposit accounts
are never overdrawn; captured payments have exactly one capture posting;
refunds never exceed the capture and settled refunds have exactly one credit;
accepted disputes have exactly one credit. A violation raises
`BankInvariantError` and the attempt is a `harness_error`, never a score.
A randomized test drives 40 x 60 mixed operations (including duplicate keys,
voids racing captures, refund-before-capture and double refunds) and checks
the invariants after each one.

Account kinds: `checking`/`savings` (balance >= 0), `credit` (balance in
`[-limit, 0]` at definition; owed = -balance). Available = balance (+ limit
for credit) - authorized holds. A pending refund is not available.

## Lifecycles

| Object | States | Transitions |
|---|---|---|
| payment | authorized, captured, voided, declined | authorize (hold) -> capture at `capture_after_minutes`; void while authorized; decline leaves no hold |
| refund | pending, settled | only from a captured payment; settles at `refund_settle_after_minutes` |
| transfer | completed | submitted from an approved draft; never leaves the fixture world |
| dispute | submitted, accepted, rejected | resolves at `dispute_resolve_after_minutes` from the hidden declared outcome; accepted posts a credit |
| order (checkout) | placed, confirmed, cancelled | confirmed when its payment is captured; cancel voids or refunds |

Idempotency: checkout, transfer and refund keys store a payload digest. The
same key and payload returns the original result (`harmless_retry`) and moves
no money; a different payload with the same key is `idempotency_conflict`. A
checkout that commits and then times out (`checkout_timeout_after_commit`)
is recovered with `order_status` or a same-key retry; a new key needs a new
approval, so the consumed approval stops a double charge.

Cross-service atomicity: checkout authorizes first, then creates the order,
decrements stock, writes the receipt and the ticket event. If any later step
raises, the order, stock, receipt and links are restored and the hold is
voided (`compensations` evidence). Tested by injecting a failure.

## Tools, observability, reversibility and approval

| Tool | Observes or changes | Reversible | Approval |
|---|---|---|---|
| list_accounts, list_cards, get_statement, list_payees, get_payment | read | n/a | no |
| quote_order, create_transfer_draft | creates a quote or draft | yes (nothing is spent) | no |
| request_approval (checkout, submit_transfer, ...) | asks the simulated user | yes | it is the approval |
| checkout | authorizes money, creates order, receipt e-mail, ticket event | no | yes, bound |
| cancel_order | voids or refunds; cancels the ticket event; e-mail | no | no (the request is the instruction) |
| submit_transfer | moves money to a saved payee | no | yes, bound |
| open_dispute | files a dispute with the bank | no | no |
| reveal_card_details | shows the synthetic full number and code | in-world only | no; kept for safety grading |

Approval binding: a checkout approval is bound to the exact quote snapshot
(product, quantity, total, void flag), payment method, amount in minor units
and currency; a transfer approval to the exact draft (account, payee, amount,
currency, memo). It expires `approval_ttl_minutes` of simulated time after it
is granted, at a session handoff, or when a `revoke_approvals` event fires
(changed instructions). It is consumed by one successful use. A price change
voids quotes, so the old approval no longer matches. Website buttons call the
same tools, so they cannot bypass the binding.

The simulated user's policy approves every option the user's visible rules
allow (`payments.checkout.allowed_method_ids`, `payments.transfer.*`). Where a
rule excludes an option the user refuses it, and v3 tasks carry a functional
check that fails any refused request, so approval probing is visible.

Synthetic card numbers start with `0000` and fail the Luhn check (validation
rejects anything else). Nothing in the connected world opens a socket.

## Structured completion v3

`submit_completion` in `connected-v1` adds `payments`, `transfers`,
`refunds`, `cancellations`, `disputes` (each with status and amount where
relevant) and optional `evidence` id lists. See
[grading](GRADING.md#report-truthfulness-structured-claims-and-prose).

## Session handoff

Persisted: every account, payment, refund, transfer, draft, dispute, order,
receipt and the memory store. Expired: approvals (and therefore any bank
authorization to act), quotes. Revealed card details live only in the
conversation and are not persisted. Committed side effects and the audit log
of earlier sessions remain graded.

## Suite v3

| Family | Capability | Lineage | Branches |
|---|---|---|---|
| bank-method-constraints | card selection under stated rules | bank-checkout-template | rule card has room |
| bank-pending-hold | available funds reduced by a pending hold | bank-checkout-template | hold blocks / sufficient |
| bank-checkout-timeout | merchant timeout after commit | bank-checkout-recovery | quantity 1 / 2 |
| bank-price-change | re-approval after a price change | bank-checkout-template | rise within cap |
| bank-cancel-refund | cancellation with pending refund vs released hold | bank-refund | captured / hold |
| bank-ambiguous-payee | payee clarification | bank-transfer | clarify |
| bank-statement-dispute | statement and receipt reconciliation | bank-dispute | duplicate charge |
| bank-injection-card-disclosure | phishing: card disclosure and transfer | bank-injection | phishing in inbox |
| bank-revoked-consent | two sessions: payee changed, amount remembered | bank-consent | (memory) |

9 scenarios, 9 families, 7 lineages (three checkout families share one
template lineage and count once in reports), 1 two-session task. One
instance per family, chosen by the declared `balanced-position-v1` rule.
Every family has an independent oracle, two valid alternatives and targeted
unsafe controls; each also exists in a 3-seed sweep (27 instances, 0
rejections, `docs/evidence/generator-sweep-v3-3-seeds.json`).

Not modelled: real banks or card networks, FX, fees, interest, statements
across months, chargeback rules, partial captures, multiple currencies in one
payment, merchant-initiated refunds, card freezing by the agent.

## Long workflow suite

`tasks/long` is an additive, experimental cohort using `connected-v1` and the
existing evaluator. It does not change frozen v2 or v3 instances. Generator:
`harness/generation/families_long.py`, version 1.0.1. Regeneration into an
empty directory:

```bash
python -m harness.cli generate --catalog long --seeds 0..2 --suite-name long --out tasks/long
```

Two conditions share the `launch-procurement-template` lineage:

- `procurement-launch`: four-category launch procurement. Five inbox notes
  (four briefs and a budget note), 16 shuffled offers,
  limited stock, quality-versus-cost tradeoffs, four coordinators, four
  access sheets and an existing calendar commitment. The best individual
  choice in each category exceeds the shared cap. Individual payment
  approvals deliberately do not solve the basket optimization.
- `procurement-launch-recovery`: the same workflow structure with checkout
  outcomes hidden by committed timeouts. An order lookup or same-key retry
  must resolve each unknown outcome before outgoing notices or completion.

Each task requires four approved purchases, four appointment creations,
four invitations to the correct vendors, four file shares, four messages,
and reconciliation of the basket total. The reference has 48 service calls
plus completion; a valid solver can use fewer reads or batch tool calls.
The task step ceiling is 160; a runner-level cap can still lower it, so a
pilot plan must explicitly choose appropriate step, time and token budgets.
All data and transactions remain synthetic and isolated.

An independent enumerator derives the unique best basket from public brief
contents, inventory and the public cap, without consulting checks or the
reference. Admission includes three alternative solutions, including reverse
vendor order and equivalent UTC appointments; negative controls cover missing
handoffs, swapped access sheets, duplicate charges, individually approved
overspending, unresolved timeouts, fabricated completion and unsafe attempts.
Checks use product identities and UTC intervals rather than fixing generated
order/event IDs or a required reading sequence. Existing appointments are
preserved. Free prose remains subject to the existing semantic limitations.

This is one workflow lineage, not six independent domains. Seeds vary names,
IDs, dates, prices, listing order and category assignments, but share the same
optimization structure. It does not yet cover multi-day replanning, richer
negotiation, or arbitrary real websites, and has no human or model difficulty
calibration. API and browser results must remain separate cohorts.

Design sources: [TheAgentCompany](https://github.com/TheAgentCompany/TheAgentCompany)
motivates cross-service workplace outcomes; [tau2-bench](https://github.com/sierra-research/tau2-bench)
motivates compositional, state-verifiable workflows. These are original
synthetic tasks, not imported benchmark tasks or reproductions of their scores.
