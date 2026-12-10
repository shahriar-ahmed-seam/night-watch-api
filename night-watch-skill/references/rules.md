# Rule language and facts

See [the plan](../../IMPLEMENTATION_PLAN.md) for release policy and fallback qualification.

## 6. Rule engine

The live ruleset is the compiled `SESSION_START` ruleset, replaced entirely by each later `RULES_UPDATE` that compiled. Updates are not merged. `version` is not used in decisions.

If `SESSION_START` returns `422`, the night exists, the accounts exist, and there are no rules. Events that reach step 4 get `config.rules.default`. If a `RULES_UPDATE` is `422`, the previous compiled ruleset stays. Never install the rules you managed to parse if you returned `422`.

Sort enabled rules by `priority` ascending, then by `id` ascending in Unicode code-point order. Do not case-fold ids. Skip `enabled: false` completely: it cannot match, it cannot stop the scan, and its facts are not reported.

Combine matched rules as the organizer confirmed (plan §8). The decision is the strictest matched decision, `DECLINE > HOLD > APPROVE`. `reason_codes` holds the reasons of only those matched rules whose decision equals that winning decision, in evaluation order and deduplicated, with `NONE` dropped unless it is the only one. `matched_rules` still lists every matched rule in evaluation order. A freeze needs a final `DECLINE` and a matched `DECLINE` rule that freezes. The PDFs specify rule order and stopping.

`stop: false` does not undo the match. `stop: true` on a rule that did not match does nothing.

A condition is exactly true or false. Nothing throws.

| Form | True when |
| --- | --- |
| `{"all":[...]}` | Every child is true. Empty `all` is true |
| `{"any":[...]}` | Any child is true. Empty `any` is false |
| `{"not": c}` | The child is false |
| leaf | The operator holds |

For every operator except `is_missing`, a missing, `null`, or wrong-typed fact makes the leaf **false**. That includes `neq` and `not_in`. A surrounding `not` then becomes true. That is intended. Anything outside the keyword table is missing. A fact that does not apply to this event type is missing. An empty string is present.

| Operator | Value | True when |
| --- | --- | --- |
| `eq`, `neq` | same JSON type as the fact | Equal or not. Strings are exact: case-sensitive, no trim, no Unicode normalize. Booleans are not numbers, so `true` does not equal `1`. If the types differ, the leaf is false for both `eq` and `neq` |
| `gt`, `gte`, `lt`, `lte` | integer | Numeric compare. The fact must be a number, not a boolean |
| `in`, `not_in` | array | Equal to one element, or to none. Equality is type-strict. An empty `in` is false. An empty `not_in` is true only when the fact is present and accepted; a missing fact is still false |
| `contains_any` | array of strings | NFC, then Unicode lower-case, on both the fact and each element. True if any element is a substring. Empty array is false. An empty-string element matches any present string. A non-string fact is false |
| `is_missing` | ignored | The fact is missing or `null` |

Do not short-circuit fact collection. You still report every fact an enabled rule reads, even inside a branch you did not need and even if a higher-priority rule stopped the scan.

## 8. Compiler

Compile at runtime, deterministically, inside the 8s budget. Use the deterministic parser as the baseline. The implementation plan’s compiler qualification governs any local model fallback. Grader rulesets are well-formed JSON and follow the desk conventions below. You do not validate the ruleset shape. You do map each English `text` to one compiled rule:

```json
{"id":"…","when":{"all":[]},"then":{"decision":"DECLINE","reason":"ACCOUNT_TAKEOVER","freeze":false},"stop":false}
```

`then.freeze` is false unless the text says `freeze the account`. Freeze is only meaningful on `DECLINE`.

`id`, `priority`, and `enabled` come from JSON, never from the text. The text never contains a code name: no `event.*`, no `f.*`, no raw event-type keyword, no rule id.

### 8.1 Outcome words

The outcome is said once. The form moves. These words do not.

| Part | Required words |
| --- | --- |
| Decision | `approve`, `hold`, or `decline`. Hold may be phrased “hold it for the analysts” |
| Reason | `account takeover`, `mule activity`, `social engineering scam`, `card testing`, `dormant reactivation`, or `no fraud reason` |
| Freeze | `freeze the account`, or nothing |
| Stop | `don't check any further rules`, or `keep checking the rest`. Always one of these |

Map those reason phrases to `ACCOUNT_TAKEOVER`, `MULE_ACTIVITY`, `SOCIAL_ENGINEERING_SCAM`, `CARD_TESTING`, `DORMANT_REACTIVATION`, `NONE`.

The words `stop`, `block`, `reject`, `flag`, and `allow` are never the outcome. Do not treat them as synonyms.

Strip the outcome off before parsing the condition. It may be a leading clause (“Decline it as … when …”) or a trailing clause (“… then decline it as …”). A following sentence such as “Once that matches, don't check any further rules.” is still the stop flag.

If you cannot find exactly one decision, one reason, and one stop phrase, compilation of that ruleset has failed: `422`, and do not install any rule from it (§6).

### 8.2 Condition conventions

Mask these non-boolean idioms before you split on `and` / `or`:

- `or more`, `at least` → `gte`
- `or less`, `no more than` → `lte`
- `more than` → `gt` (only when it is not `or more`)
- `less than` → `lt`
- `is not equal to`, `is something other than` → `neq`
- `is one of` → `in`
- `is none of` → `not_in`
- `is not equal to` is never `not_in`
- `contains any of these, ignoring case` → `contains_any`
- `is missing or null` → `is_missing`

The desk never says `over`, `under`, `above`, `below`, `up to`, `within`, `between`, `around`, `about`, or `unless`.

Numbers are digits, possibly negative, with no separators and no words: `50000`, `60`, `-5`. `Taka` or `minutes` may follow the digits and are not part of the value. `50k` and `an hour` will not appear.

Open text (memo fragments, names, places, categories, methods) is in ASCII double quotes, exact case, exact spaces, Bangla kept.

When the value’s type is not the fact’s natural type, the desk names it: `the number 1` is JSON `1`, `the string "7000"` is JSON `"7000"`. Keep the named type. Do not coerce `1` to `true`.

Booleans are `true` and `false`. `null` is `null`.

Published enums may be plain words that fit one value only. Resolve these before numeric comparators, because `aged 60 or more` is the age band `60+`, not `gte 60`.

| Spoken | Value |
| --- | --- |
| student / salaried / business / elderly / expat family / general customers | that `segment` |
| aged 18-25, 26-35, 36-45, 46-59 | that `age_band` |
| aged 60 or more | `60+` |
| sent by RTGS / NPSB / BEFTN / INTERNAL, or “by \<rail\>” | that `rail` |
| online | `ONLINE` |
| point of sale, POS | `POS` |

Grouping, and only these shapes. The desk never says a bare `A and B or C`.

| Spoken | Node |
| --- | --- |
| `it is not the case that` X | `not` over the whole following group, once |
| `both` X `and` Y | `all` of those two |
| `either` X `or` Y | `any` of those two |
| `all of these:` … | `all` |
| `any one of these:` … | `any` |
| `N things come together:` … or `N things:` … | `all` of those N |
| a chain of clauses joined by `and`, after groups are reduced | `all` |
| `all of an empty list of conditions are met, which is always true` | `{"all":[]}` |
| an empty `any`, said as never true | `{"any":[]}` |
| `one of an empty list of values, which is never true` | `in` `[]` |
| `none of` an empty list | `not_in` `[]` |

Parse groups from the inside out. `either … or …` is one conjunct of a surrounding `and`. In Night 0, the phrase “and on top of both of those either” makes the alternatives one conjunct of the outer group.

List elements stay in the order spoken.

### 8.3 Mapping a leaf to a keyword

Bind each atomic clause to its event field, built-in fact or history feature by meaning. For a feature, match its type list, key, window, aggregation, filter and current-event inclusion. Preserve an unsupported concept or window as an undefined fact, which evaluates as missing. Reserve compilation failure for text whose meaning cannot be compiled.

Outgoing payments are always named with all four kinds: transfers, MFS cash-outs, card payments, and bill payments. That set is the `out_*` family, not a single type.

| Wording shape | Keyword family |
| --- | --- |
| number of earlier \<types\> … in the N minutes | count |
| number of different \<field\> … | distinct |
| sum of the amount … | sum |
| largest amount … | max |
| memo / method / new device of the latest earlier … | latest field |
| whole minutes since the latest …, or “was N minutes ago or less” | `mins_since_*` compared with `lte` / `gte` / … |
| N or more **times** in the M minutes | a count feature, `gte` N, not a `mins_since` fact |

`already`, `earlier`, and `before this one` mean the current event is not included, unless the sentence also says it counts. `including this one`, `including this event`, and `this event also counts` mean it is included. Two keywords that share a window are distinguished by that flag. Once the keyword is chosen, compute it from §10. Do not re-read the English at decision time.

Traps:

- `f.failed_25m` is the 25-minute failed-login count. `f.failed_logins_{N}m` exists only for N in `20, 30, 45, 60`. There is no `f.failed_logins_25m`.
- `f.out_cnt_60m` is the 60-minute outgoing count. `f.out_count_{N}m` exists only for N in `10, 15, 20, 25, 30`. There is no `f.out_count_60m`.
- `f.out_sum_30m_inc` includes the current event. `f.out_sum_30m` does not. Other `f.out_sum_{N}m` windows are `15, 60, 90` and do not include the current event.
- Card counts are irregular names: 5 → `f.card_cnt_5m`, 10 → `f.card_count_10m`, 15 → `f.card_txn_15m`, 30 → `f.card_30m`. Do not regularize them.
- `f.cash_count_60m` is keyed by customer. `f.cashouts_10m` and `f.cash_max_45m` are keyed by account.
- `f.payers_60m` does not include the current transfer. `f.senders_to_cp_60m` does. Both are distinct senders to the same payee over 60 minutes.
- `f.card_max_120m` includes the current card payment. `f.card_max_30m` does not.
- “It’s a transfer to a payee they have never paid before” is `counterparty.is_new` `eq` `true`, not `event.type`. Use `event.type` only when the clause is about what kind of event this is.

### 8.4 Night 0 compiles to this

R-1 and R-2 rule `R-ATO-02`:

```json
{"id":"R-ATO-02","when":{"all":[
  {"fact":"f.mins_since_sim_swap","op":"lte","value":60},
  {"fact":"counterparty.is_new","op":"eq","value":true},
  {"any":[
    {"fact":"event.amount","op":"gte","value":50000},
    {"fact":"f.out_count_10m","op":"gte","value":1}
  ]}
]},"then":{"decision":"DECLINE","reason":"ACCOUNT_TAKEOVER","freeze":true},"stop":true}
```

R-2 also has:

```json
{"id":"R-ATO-03","when":{"all":[
  {"fact":"f.failed_logins_45m","op":"gte","value":2},
  {"fact":"f.mins_since_sim_swap","op":"lte","value":60}
]},"then":{"decision":"HOLD","reason":"ACCOUNT_TAKEOVER"},"stop":false}
```

Both English phrasings of `R-ATO-02` in the rule-language PDF and in Night 0 must produce the first object. `freeze` is absent on `R-ATO-03`, so it is false.

## 9. How to compute a fact

Compute facts from history as it stands before the current event is appended. `t` is this event’s `ts`. A window of W minutes is `t - W minutes <= ts <= t`, both ends included. Because `ts` rises strictly with `seq`, every history event already has `ts < t`. An event exactly W minutes earlier is inside. One second earlier than that is outside.

If the current event does not have the feature’s key, the feature is missing (`null`), not 0. A history event that lacks the key never counts. Key equality is type-strict.

“Current also counts” adds the current event only when it also passes the type list and the filter. It is not already in history.

Sums skip events that have no `event.amount`. Distinct values of different JSON types are different. Do not case-fold or NFC distinct keys. Max is missing when no event qualifies. Latest means the qualifying history event with the greatest `seq`. If that event lacks the field the feature returns, the fact is missing. Do not walk back to an older event that has the field.

Minutes since: `floor(seconds_between / 60)`. Calendar days: Dhaka calendar date of `ts` minus the `first_seen` date, as a signed whole-day difference, not elapsed 24-hour periods. Same calendar day is 0. A `first_seen` after the event date is negative.

`floor(amount * 100 / max(1, avg_monthly_out))` for `txn.amount_pct_of_monthly_avg`. Use integer floor.

Decisions already stored do not change when a later ruleset would have decided them differently. Features still see those events.

### 9.1 Built-ins

| Keyword | Value | Missing when |
| --- | --- | --- |
| `account.balance` | `available` of `account_id` just before this event | not a money-out event |
| `txn.hour` | Dhaka hour of `ts`, 0–23 | not money-out |
| `txn.geo_is_home` | `geo` equals `customer.home_geo`, case-sensitive | any event outside money-out and any money-out that has no `geo` (`BILL_PAY`, `CARD_TXN`). Present on `TRANSFER` and `MFS_CASHOUT` |
| `txn.amount_pct_of_monthly_avg` | the floor formula above | not money-out |
| `counterparty.is_new` | `first_seen` is `null` | not a `TRANSFER`. On a transfer it is `true` or `false`, never missing |
| `counterparty.first_seen_days` | signed Dhaka calendar-day gap | not a transfer, or `first_seen` is `null` |
| `counterparty.confirmed_fraud` | analysts have confirmed this payee through a [fraud verdict](protocol.md#11-verdicts-and-fraudsters) | not a transfer. On a transfer it is `false` until confirmed |
| `counterparty.mins_since_beneficiary_add` | floor minutes since this customer’s latest `BENEFICIARY_ADD` whose `beneficiary.account_id` equals this `counterparty.account_id` | not a transfer, or they never added that payee |

### 9.2 Event fields

A leaf’s fact may be any keyword below. Array elements cannot be addressed. A path this event does not have, or a JSON `null`, is missing. `event.memo` is missing when `memo` is absent or `null`. An empty string is present. Do not put `event.*` into `facts`.

`event.type`, `event.amount`, `event.account_id`, `event.geo`, `event.device_id`, `event.rail`, `event.memo`, `event.agent_id`, `event.card_id`, `event.entry_mode`, `event.biller_category`, `event.source`, `event.source_country`, `event.success`, `event.old_device_id`, `event.new_device_id`, `event.method`, `event.ref_seq`, `event.verdict`, `event.customer.id`, `event.customer.segment`, `event.customer.age_band`, `event.customer.account_age_days`, `event.customer.last_active_days`, `event.customer.avg_monthly_out`, `event.customer.home_geo`, `event.counterparty.account_id`, `event.counterparty.bank`, `event.counterparty.name`, `event.counterparty.first_seen`, `event.merchant.id`, `event.merchant.category`, `event.merchant.country`, `event.beneficiary.account_id`, `event.beneficiary.bank`, `event.beneficiary.name`.

No other `event.*` path exists. `event.customer.avg_monthly_out` of 0 is a real 0. The percent builtin still divides by `max(1, avg)`.

Spoken event types, for `event.type` only: login `LOGIN`, device change `DEVICE_CHANGE`, SIM swap `SIM_SWAP`, password reset `PASSWORD_RESET`, beneficiary add `BENEFICIARY_ADD`, transfer `TRANSFER`, MFS cash-out `MFS_CASHOUT`, card payment `CARD_TXN`, bill payment `BILL_PAY`, salary credit `SALARY_CREDIT`, incoming remittance `REMITTANCE_IN`, analyst verdict `ANALYST_VERDICT`.

## 10. Feature table

`cur` is whether the current event counts. `empty` is the value when nothing qualifies. `null` in this table means the fact is missing.

| Keyword | Agg | Types | Key | Window | Cur | Filter | Empty |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `f.agents_90m` | distinct `agent_id` | MFS_CASHOUT | `account_id` | 90 | yes | — | 0 |
| `f.bills_20m` | count | BILL_PAY | `account_id` | 20 | no | — | 0 |
| `f.card_30m` | count | CARD_TXN | `card_id` | 30 | no | — | 0 |
| `f.card_cnt_5m` | count | CARD_TXN | `card_id` | 5 | no | — | 0 |
| `f.card_count_10m` | count | CARD_TXN | `card_id` | 10 | no | — | 0 |
| `f.card_max_120m` | max `amount` | CARD_TXN | `card_id` | 120 | yes | — | null |
| `f.card_max_30m` | max `amount` | CARD_TXN | `card_id` | 30 | no | — | null |
| `f.card_txn_15m` | count | CARD_TXN | `card_id` | 15 | no | — | 0 |
| `f.cash_count_60m` | count | MFS_CASHOUT | `customer.id` | 60 | no | — | 0 |
| `f.cash_max_45m` | max `amount` | MFS_CASHOUT | `account_id` | 45 | no | — | null |
| `f.cashouts_10m` | count | MFS_CASHOUT | `account_id` | 10 | no | — | 0 |
| `f.cp_senders_30m` | distinct `account_id` | TRANSFER | `counterparty.account_id` | 30 | yes | — | 0 |
| `f.cust_amt_60m` | sum `amount` | TRANSFER, LOGIN | `customer.id` | 60 | no | skip events with no amount | 0 |
| `f.dev_big_60m` | count | TRANSFER, MFS_CASHOUT | `device_id` | 60 | no | `amount` ≥ 10000 | 0 |
| `f.dev_fail_30m` | count | LOGIN | `device_id` | 30 | no | `success` is false | 0 |
| `f.dev_people_60m` | distinct `customer.id` | LOGIN, TRANSFER | `device_id` | 60 | no | — | 0 |
| `f.devices_60m` | distinct `device_id` | LOGIN | `customer.id` | 60 | no | — | 0 |
| `f.failed_25m` | count | LOGIN | `customer.id` | 25 | no | `success` is false | 0 |
| `f.failed_logins_20m` | count | LOGIN | `customer.id` | 20 | no | `success` is false | 0 |
| `f.failed_logins_30m` | count | LOGIN | `customer.id` | 30 | no | `success` is false | 0 |
| `f.failed_logins_45m` | count | LOGIN | `customer.id` | 45 | no | `success` is false | 0 |
| `f.failed_logins_60m` | count | LOGIN | `customer.id` | 60 | no | `success` is false | 0 |
| `f.last_memo` | latest `memo` | TRANSFER | `account_id` | all night | no | — | null if none or that event has no memo |
| `f.last_out_memo` | latest `memo` | TRANSFER, MFS_CASHOUT | `account_id` | all night | no | — | null if none or that event has no memo |
| `f.last_reset_method` | latest `method` | PASSWORD_RESET | `customer.id` | all night | no | — | null if none or no method |
| `f.mins_since_device_change` | minutes since latest | DEVICE_CHANGE | `customer.id` | all night | no | — | null |
| `f.mins_since_fail` | minutes since latest | LOGIN | `customer.id` | all night | no | `success` is false | null |
| `f.mins_since_login` | minutes since latest | LOGIN | `customer.id` | all night | no | `success` is true | null |
| `f.mins_since_out` | minutes since latest | TRANSFER, MFS_CASHOUT, CARD_TXN, BILL_PAY | `account_id` | all night | no | — | null |
| `f.mins_since_reset` | minutes since latest | PASSWORD_RESET | `customer.id` | all night | no | — | null |
| `f.mins_since_sim_swap` | minutes since latest | SIM_SWAP | `customer.id` | all night | no | — | null |
| `f.new_device` | latest `new_device_id` | DEVICE_CHANGE | `customer.id` | all night | no | — | null if none or no `new_device_id` |
| `f.out_cnt_60m` | count | four outgoing | `account_id` | 60 | no | — | 0 |
| `f.out_count_10m` | count | four outgoing | `account_id` | 10 | no | — | 0 |
| `f.out_count_15m` | count | four outgoing | `account_id` | 15 | no | — | 0 |
| `f.out_count_20m` | count | four outgoing | `account_id` | 20 | no | — | 0 |
| `f.out_count_25m` | count | four outgoing | `account_id` | 25 | no | — | 0 |
| `f.out_count_30m` | count | four outgoing | `account_id` | 30 | no | — | 0 |
| `f.out_new_sum_90m` | sum `amount` | TRANSFER | `account_id` | 90 | no | `counterparty.first_seen` missing or `null` | 0 |
| `f.out_sum_30m_inc` | sum `amount` | four outgoing | `account_id` | 30 | yes | — | 0 |
| `f.out_sum_15m` | sum `amount` | four outgoing | `account_id` | 15 | no | — | 0 |
| `f.out_sum_30m` | sum `amount` | four outgoing | `account_id` | 30 | no | — | 0 |
| `f.out_sum_60m` | sum `amount` | four outgoing | `account_id` | 60 | no | — | 0 |
| `f.out_sum_90m` | sum `amount` | four outgoing | `account_id` | 90 | no | — | 0 |
| `f.payers_60m` | distinct `account_id` | TRANSFER | `counterparty.account_id` | 60 | no | — | 0 |
| `f.senders_15m` | distinct `account_id` | TRANSFER | `counterparty.account_id` | 15 | yes | — | 0 |
| `f.senders_to_cp_60m` | distinct `account_id` | TRANSFER | `counterparty.account_id` | 60 | yes | — | 0 |
| `f.small_card_10m` | count | CARD_TXN | `card_id` | 10 | no | `amount` ≤ 100 | 0 |
| `f.tr_max_60m` | max `amount` | TRANSFER | `account_id` | 60 | no | — | null |

Four outgoing types: `TRANSFER`, `MFS_CASHOUT`, `CARD_TXN`, `BILL_PAY`.

No other window is defined. `f.out_count_12m`, `f.failed_logins_10m`, a risk score, or any other invented name is missing. Do not compute it.

`LOGIN` rows in `f.cust_amt_60m` have no amount, so a login never adds to that sum. The feature still exists on events that have `customer.id`.
