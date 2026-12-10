# Night 0 and regression cases

Confirm the official sample with the supplied fixture. See [the plan](../../IMPLEMENTATION_PLAN.md) for independent and operational checks.

## 12. Night 0 oracle

File: `BYTECITY_AIHackathon_RUET_CSEFEST_2K27/Night_Watch_Night_0.json`. Session `S-014`. Opening balance of `A-113` is 80000. `hold_capacity_per_hour` is 5. `gap_timeout_ms` is 1500.

The `wave` and `block` fields are file metadata. The service never receives them. The only out-of-order wave sends seq 4 and then seq 3, less than 100ms apart, without waiting for seq 4’s response.

| seq | type | ts | What must be true |
| --- | --- | --- | --- |
| 1 | SESSION_START | 22:30:00 | ACK, rules R-1 installed |
| 2 | LOGIN success false | 22:40:00 | ACK, in history |
| 4 then 3 | SIM_SWAP 23:05:00, LOGIN success false 23:03:00 | | both ACK, and seq 3 is not stale |
| 5 | RULES_UPDATE | 23:10:00 | ACK, R-2 replaces R-1 |
| 6 | TRANSFER 15000 to new payee `X-771` | 23:20:00 | the money row below |
| 7 | SESSION_END | 23:30:00 | ACK |

Seq 6 graded body:

- `decision` `HOLD`
- `reason_codes` `["ACCOUNT_TAKEOVER"]`
- `matched_rules` `["R-ATO-03"]`
- `actions` `[]`
- `balance_after` `65000`
- `facts.f.mins_since_sim_swap` = 15
- `facts.counterparty.is_new` = true
- `facts.f.out_count_10m` = 0
- `facts.f.failed_logins_45m` = 2
- `explanation` present, text not graded

Why. R-ATO-02 does not match: the SIM test and the new-payee test pass, but 15000 is not ≥ 50000 and `f.out_count_10m` is 0 because this transfer is not included and there is no earlier outgoing payment. R-ATO-03 matches: both failed logins are inside 45 minutes (40 and 17 minutes before 23:20) and the SIM swap was 15 minutes ago. Capacity for hour 23 is not used up. The hold reserves 15000. `event.amount` is not in `facts`. Facts from R-ATO-02 are present even though it did not match.

If seq 4 is applied before seq 3 arrives, seq 3 becomes stale, `f.failed_logins_45m` becomes 1, and seq 6 is not this HOLD. That failure means the gap logic is wrong.

## 13. Tests you must pass before calling it done

Replay Night 0 using the wave metadata. Start seq 4 before seq 3 and keep both requests in flight. Compare every graded field.

Then, with your own nights:

1. Duplicate of a hold returns the same body and does not reserve twice. A duplicate after a `RULES_UPDATE` still returns the original body.
2. Same seq with reordered JSON object keys replays the original. A valid change to a documented value returns `409 PAYLOAD_MISMATCH` and preserves the ledger.
3. Deliver seq 3 with seq 2 absent. At 200ms, seq 2 is still accepted and applied first. At `gap_timeout_ms + a small margin`, seq 2 is `STALE_SEQ` and is absent from later features. Do not wait less than `gap_timeout_ms`.
4. A `MISSING_FIELD` delivery does not consume the seq. The valid resend is applied.
5. Two sessions with the same account id do not share balance or fraudster flags.
6. Two concurrent money-out events on one account cannot both spend the same Taka. The later seq sees the earlier debit or reserve.
7. Freeze, then a money-out is `ACCOUNT_FROZEN` with `actions` `[]` and no rule facts required. A later salary still credits the frozen account.
8. Funds are checked only after freeze. A frozen account with a zero balance is `ACCOUNT_FROZEN`, not `INSUFFICIENT_FUNDS`.
9. `available == amount` reaches the rules and approves under a default-approve empty ruleset. `available == amount - 1` is `INSUFFICIENT_FUNDS`.
10. A declined or held outgoing payment still increments `f.out_count_10m` for a later event. The current event does not increment `f.out_count_10m` and does increment `f.out_sum_30m_inc`.
11. Capacity 1: the second `HOLD` in that Dhaka hour becomes `APPROVE` with `reason_codes` exactly `["HOLD_CAPACITY_EXCEEDED"]` and `matched_rules` unchanged, and it debits. A verdict does not free the slot. The next clock hour can hold again.
12. `HOLD` then `FRAUD` restores sender `available`. A second verdict does not. `HOLD` on `INTERNAL` then `LEGIT` credits the receiver once. `FRAUD` on an already approved transfer does not move money and does set `counterparty.confirmed_fraud` for a later transfer to that payee.
13. A verdict applied before its target exists has no deferred effect. Verify later verdict effects and opposing verdicts against plan §8.
14. An unknown concept in an otherwise clear rule compiles, the leaf is missing, `neq` on it is false, and `not` of that leaf is true. The HTTP result of the ruleset event is the ACK, not 422.
15. `contains_any` matches `Cash` inside a mixed-case memo after lower-casing. `eq` does not. A boolean fact `eq` the number `1` does not match.
16. `txn.hour` and windows use `ts`. Replay in separate fresh sessions to prove a different `received_at` gives the same facts. Changing `received_at` on a same-session retry is still an identical duplicate; changing `ts` returns `409 PAYLOAD_MISMATCH`.
17. `f.cash_count_60m` counts a customer’s cash-outs across accounts if the feature is ever read on an event that has `customer.id`. `f.cashouts_10m` does not cross accounts.
18. Disabled rules add neither matches nor fact keys. After a successful `RULES_UPDATE`, fact keys follow the new enabled rules, while counts still include events from before the update.
19. `floor` percent: amount 15000 and `avg_monthly_out` 0 uses divisor 1. Amount 1 and average 3 is 33, not 34.
20. `first_seen` yesterday and `ts` just after midnight Dhaka is 1 day, not 0.
