# API sequencing and ledger

See [the skill entry point](../SKILL.md) and [plan §8](../../IMPLEMENTATION_PLAN.md#8-resolve-the-remaining-ambiguities) for authority and provisional choices.

## 0. Contract

Build one HTTP service.

| Method | Path | Body |
| --- | --- | --- |
| GET | `/health` | `{"status":"ok"}`, HTTP 200 |
| POST | `/decide` | One event in, one decision out |

- The grader waits up to 90s for `/health` before the first night.
- Each `/decide` must finish within 8s, including time spent holding a response for a missing earlier `seq`.
- No callbacks and no polling. The HTTP response is the decision.
- State is keyed only by `session_id`. Nights do not share balances, holds, freezes, fraudster flags, rules, history, skipped seqs, or stored replies.
- Several nights run at once. Within one night, apply events one at a time, in `seq` order. Bursts of about 30 in-flight requests are normal. Answer inside 8s anyway.
- After a wrong answer the night goes a different way. Do not simulate the crew. Decide only the event you were sent, from this session’s state. Later checks are what a correct service would answer given your earlier answers, so one mistake is not re-counted on every later event. A duplicate still repeats your own first answer.
- Taka saved is fraud you held or declined, minus 1.5 times legitimate money you held or declined. Declining everything scores 0. The live rules, applied exactly, score full marks on that night even when they miss fraud or stop an honest customer.
- Amounts and balances are whole Taka. Support exact arithmetic and storage for large values. Do not use IEEE doubles for them. In Python, reject `bool` before any `int` check (`True` is an `int`).
- Timestamps on the wire are `YYYY-MM-DDTHH:MM:SS+06:00`. The clock is fixed +06:00. There is no DST. Use Dhaka time for hour and date calculations.
- Ignore any JSON field this file does not name. Do not reject an event for an unknown extra field.
- Graded fields: HTTP status, error code, `decision`, `reason_codes`, `matched_rules`, `actions`, `balance_after`, and every value inside `facts`. `explanation` is required on money events and is not scored. Array order is graded. Object key order is not. Each fact value is graded on its own.

## 1. Event types

Envelope on every event: `session_id` (string), `seq` (integer ≥ 1), `type` (string), `ts` (timestamp), `received_at` (timestamp). `received_at` is never earlier than `ts` in a valid night, and it still has no meaning for the engine.

`seq` 1 is `SESSION_START`. The grader sends it alone and waits for the ACK. The last seq is `SESSION_END`. Higher `seq` always has a later `ts`.

| type | Required fields besides the envelope | Class |
| --- | --- | --- |
| SESSION_START | `config` | control |
| SESSION_END | — | control |
| RULES_UPDATE | `rules` | control |
| ANALYST_VERDICT | `ref_seq`, `verdict` | control |
| LOGIN | `customer`, `device_id`, `geo`, `success` | non-money |
| DEVICE_CHANGE | `customer`, `old_device_id`, `new_device_id` | non-money |
| SIM_SWAP | `customer` | non-money |
| PASSWORD_RESET | `customer`, `device_id`, `method` | non-money |
| BENEFICIARY_ADD | `customer`, `beneficiary` | non-money |
| TRANSFER | `customer`, `account_id`, `amount`, `rail`, `device_id`, `geo`, `counterparty`; `memo` optional | money-out |
| MFS_CASHOUT | `customer`, `account_id`, `amount`, `agent_id`, `geo`; `memo` optional | money-out |
| CARD_TXN | `customer`, `account_id`, `amount`, `card_id`, `merchant`, `entry_mode` | money-out |
| BILL_PAY | `customer`, `account_id`, `amount`, `biller_category` | money-out |
| SALARY_CREDIT | `customer`, `account_id`, `amount`, `source` | money-in |
| REMITTANCE_IN | `customer`, `account_id`, `amount`, `source_country` | money-in |

Money events are the six types that carry `amount`. Money-in is only `SALARY_CREDIT` and `REMITTANCE_IN`. The other four are money-out.

`memo` may be absent or JSON `null`. Every other listed field is required. A required field that is absent or JSON `null` is `MISSING_FIELD`. `counterparty.first_seen` is required as a key and may be `null`.

Customer block, required whenever `customer` is required: `id`, `segment`, `age_band`, `account_age_days`, `last_active_days`, `avg_monthly_out`, `home_geo`. The profile does not change during a night. Each customer owns one account. Valid nights keep `account_id` equal to that customer’s account. Do not add an extra rejection if they disagree; key money by `account_id` and customer features by `customer.id`.

`config`: `night_start`, `night_end`, `hold_capacity_per_hour`, `gap_timeout_ms`, `accounts`, `rules`.

Each account: `account_id`, `customer_id`, `balance` (opening available balance, integer).

`counterparty`: `account_id`, `bank`, `name`, `first_seen`.

`beneficiary`: `account_id`, `bank`, `name`.

`merchant`: `id`, `category`, `country`.

Enums, exact strings:

- `segment`: `STUDENT`, `SALARIED`, `BUSINESS`, `ELDERLY`, `EXPAT_FAMILY`, `GENERAL`
- `age_band`: `18-25`, `26-35`, `36-45`, `46-59`, `60+`
- `rail`: `NPSB`, `BEFTN`, `RTGS`, `INTERNAL`
- `entry_mode`: `ONLINE`, `POS`
- `verdict`: `FRAUD`, `LEGIT`
- `success`: JSON boolean, not 0/1 and not `"true"`

`amount` is a positive integer. `avg_monthly_out` may be 0. `first_seen` is `YYYY-MM-DD` or `null`. `method`, names, geos, memos, categories, and banks are strings. An empty string is present.

On `INTERNAL`, `counterparty.account_id` is another `A-` account of this night. On other rails it may be `A-` or `X-` and is not required to be in `config.accounts`.

## 2. Errors

Body is exactly `{"error":"<CODE>"}`. Status and code are both graded. Each invalid grader event has only one problem.

| Status | Code | When |
| --- | --- | --- |
| 400 | `MALFORMED_JSON` | Body is not JSON, or JSON that is not an object |
| 400 | `MISSING_FIELD` | A required field is absent or `null` |
| 400 | `INVALID_FIELD` | Wrong JSON type or an impossible value: non-integer or non-positive `amount`, unknown enum, malformed timestamp or date, boolean where an integer is required, and the same class of defect |
| 400 | `UNKNOWN_TYPE` | `type` is a string and is not one of the types in §1 |
| 400 | `UNKNOWN_SESSION` | `type` is not `SESSION_START` and this `session_id` has no accepted `SESSION_START` |
| 400 | `UNKNOWN_ACCOUNT` | A money event’s `account_id` is not in `config.accounts`, or an `INTERNAL` transfer’s `counterparty.account_id` is not in `config.accounts` |
| 409 | `PAYLOAD_MISMATCH` | This `seq` was already accepted and the valid payload differs under the plan’s identity policy |
| 409 | `STALE_SEQ` | This `seq` was given up, and the night has moved past it |
| 422 | `COMPILATION_FAILED` | A valid `SESSION_START` or `RULES_UPDATE` whose English ruleset could not be compiled. Never the expected answer |

A 400 changes nothing. It is not stored, it does not enter history, and it does not take that `seq`. The grader may send a valid event with the same `seq` later. Treat that valid event as new.

A 422 takes the `seq`. Store it and replay it for an identical duplicate. It does not install a partial ruleset.

Validate documented fields and account references before admitting a delivery, following the validation and conflicting-input policy in the implementation plan. Serialize admission with pending, completed and skipped sequence checks. The official invalid-event tests isolate one defect.

Timestamp regex: `^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\+06:00$`, and the date and the clock must be real (`hour` 0–23, `second` 0–59, real calendar day). No `Z`, no milliseconds, no other offset. `first_seen`, when not `null`, is `^\d{4}-\d{2}-\d{2}$` and a real date.

Use the implementation plan’s payload identity policy. A duplicate has the same `session_id`, `seq`, and documented payload, except that `received_at` may differ (confirmed by organizer). `ts` is included in payload identity, and only `ts` affects simulated state.

Return `422` when an otherwise valid `SESSION_START` or `RULES_UPDATE` cannot be compiled. An undefined keyword is a missing fact. See the [compiler rules](rules.md#8-compiler).

## 3. Order, gaps, duplicates

Give each session one state owner. Hold the HTTP call until that event has been applied or rejected as stale. Never answer a money event before the predecessors you are still waiting for have been applied or given up.

`next` starts at 1.

- If the accepted event’s `seq` is `next`, apply it and advance `next`.
- If `seq` > `next`, buffer it. Use the missing slot’s existing deadline from plan §8 as the cursor advances. Contest nights use 1,500 ms, and the configured value governs. Out-of-order waves are staggered by at most 100 ms.
- If the missing seq arrives before the wait ends, apply it, then continue.
- Apply the shared gap policy in plan §8. Record skipped slots, retain pending admissions and resume in sequence order. The grader sends late copies at least 4s after the slot was given up.
- Start gap timing only after a higher valid event exposes a missing slot. An accepted event remains present during compilation or commit.
- The 8s request budget includes gaps, compilation, storage, queue time and network transit.

Duplicates:

- Same `seq`, same payload, even if the rules have changed: return the stored status and body. Do not apply the event twice, and do not rebuild the decision.
- The stored result may be 200 or 422.
- Two concurrent deliveries of a new seq: the first accepted payload wins; an identical copy joins its result and a conflicting valid copy gets `PAYLOAD_MISMATCH`.
- A 400 is not an acceptance. A later valid body for that seq is a first delivery.

History, once applied, is every accepted non-duplicate event of this night, in `seq` order, with whatever decision it got. Skipped, invalid, and duplicate deliveries are not in it. Declines and holds stay in it. A verdict does not delete the event it names.

`RULES_UPDATE` applies to events with a higher `seq` that you apply after it. An update still buffered behind a gap is not live yet. A skipped update never becomes live.

## 4. Ledger

Per account, `available` starts at `config.accounts[].balance`.

`available` = opening + credits − approved debits − open hold reservations.

- Money-in `APPROVE` credits `account_id` immediately, including when that account is frozen.
- Money-out `APPROVE` debits `amount` now.
- Money-out `HOLD` reserves `amount`: `available` falls by `amount` until a verdict. It is not a debit yet.
- `DECLINE` does not change `available`.
- `available < amount` is insufficient. `available == amount` is enough.
- `INTERNAL` `APPROVE`: debit the sender and credit `counterparty.account_id` in the same step, even if the receiver is frozen.
- `INTERNAL` `HOLD`: reserve on the sender only. Credit the receiver only if a later verdict is `LEGIT`.
- Never let a check-then-act race debit twice. The session worker is the lock.

`balance_after` on a money event is `available` of `account_id` after that event’s own effect. On an `INTERNAL` transfer it is the sender’s balance, not the receiver’s.

## 5. Decision pipeline

Run this only for a money event that was accepted and is being applied. Stop at the first step that answers, except that steps 5–7 always run after step 4. Non-money events skip this section and return the ACK in §7.

1. **Money in.** Credit `amount`. Answer `APPROVE`, `reason_codes` `["NONE"]`, `matched_rules` `[]`, `actions` `[]`. Do not run rules. Do not look at freeze. Then store and append history, as below.
2. **Frozen.** If `account_id` is frozen: `DECLINE`, `["ACCOUNT_FROZEN"]`, `matched_rules` `[]`, `actions` `[]`. Balance unchanged. Do not run rules and do not freeze again. Then store and append history.
3. **Funds.** If `available < amount`: `DECLINE`, `["INSUFFICIENT_FUNDS"]`, `matched_rules` `[]`, `actions` `[]`. Balance unchanged. Freeze is checked before funds. Then store and append history.
4. **Rules.** Evaluate the [live ruleset](rules.md#6-rule-engine).
5. **Hold capacity.** If the decision is `HOLD` and that Dhaka clock hour already has `hold_capacity_per_hour` final holds: set decision to `APPROVE` and `reason_codes` to `["HOLD_CAPACITY_EXCEEDED"]`. Leave `matched_rules` as it is. This includes a `HOLD` that came from `default`, not only from a rule. A converted hold does not consume capacity. Capacity is never returned, including when a verdict resolves a hold.
6. **Freeze.** If the decision is still `DECLINE` and at least one matched rule has `then.decision == DECLINE` and `then.freeze == true`: `actions` is `[{"type":"FREEZE","account_id":"<account_id>"}]` and the account stays frozen for the rest of the night. Otherwise `actions` is `[]`. A default decline has no matched rule, so it does not freeze. Freeze cannot be undone. There is at most one action.
7. **Apply.** Apply the money effect of the final decision from steps 4–6, set `balance_after`, store the status and body under this `seq`, then append the event to history.

Steps 1–3 do not fall through into steps 5–7. Each of them still sets `balance_after`, stores the response for idempotency, and appends the event to history. A declined transfer remains an outgoing payment for later features.

Capacity bucket: the Dhaka calendar date and the hour `0–23` of the event’s `ts`. Hour 23 and the next day’s hour 0 are different buckets. Only events whose final decision is `HOLD` occupy a slot. The event you are deciding does not count until it remains `HOLD` after step 5.

## 7. Response shapes

Valid non-money events, with the compilation failure exception, include `SESSION_START`, `SESSION_END`, `RULES_UPDATE`, `ANALYST_VERDICT`, and the profile events. HTTP 200 uses the following body.

```json
{"decision":"ACK","reason_codes":["NONE"],"matched_rules":[],"actions":[]}
```

Do not add `facts`, `balance_after`, or `explanation` on these.

Every money event, whether or not it reached step 4, is HTTP 200 and includes:

- `decision`: `APPROVE`, `HOLD`, or `DECLINE` on money-out; `APPROVE` on money-in. Never `ACK`.
- `reason_codes`, `matched_rules`, `actions`
- `balance_after`: integer available balance of `account_id` after this event
- `explanation`: a non-empty human sentence for why this decision was made. It is not scored. Do not let it change graded fields.

Facts:

- If the event did not reach step 4, omit `facts` or send `{}`.
- If it reached step 4, `facts` contains every built-in fact and every `f.*` feature that any **enabled** rule reads, computed for this event. JSON `null` means missing. Omit `event.*` paths even when a rule reads them. Omit facts read only by disabled rules. Omit names that are not in the keyword table. Include a fact even if the rule that reads it did not match. Rules cannot put `ACCOUNT_FROZEN`, `INSUFFICIENT_FUNDS`, or `HOLD_CAPACITY_EXCEEDED` into `reason_codes`; only the pipeline does that.

## 11. Verdicts and fraudsters

`ANALYST_VERDICT` is non-money. The HTTP body is the ACK. It can still change balances and the fraudster set.

Assess a verdict against the events already applied when the verdict itself is applied. An open hold can resolve once. Fraud marking is a separate idempotent effect. Use plan §8 for opposing verdicts and references to events that have yet to be applied.

If the stored final decision of `ref_seq` is an open `HOLD`:

- `FRAUD`: release the reservation. Sender `available` rises by `amount`. Receiver is not credited.
- `LEGIT`: the reservation becomes a debit. Sender `available` stays where it is. If the hold was `INTERNAL`, credit the receiver now, even if that receiver is frozen.

Otherwise there is no money effect. That covers not a hold, already resolved, never applied, given up, still in the future, and not a money event.

Separately, a `FRAUD` verdict whose referenced event is an already-applied `TRANSFER` marks that transfer’s `counterparty.account_id` as a confirmed fraudster, whatever you decided about that transfer (`APPROVE`, `HOLD`, or `DECLINE`). Later transfers to that same payee, in this session only, have `counterparty.confirmed_fraud == true`. The payee id may be `A-` or `X-`. A `LEGIT` verdict does not mark the payee. A `FRAUD` verdict on a non-transfer does not mark a payee.
