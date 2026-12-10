> **Superseded.** `night_watch/compiler.py` was rebuilt on `night_watch/vocabulary.py` and passes both blind sets (`tests/test_blind.py`). §0 below describes the old seven-shape compiler. Use this prompt only to generate *extra test cases* (Artifact 4); do not drop a generated `grammar.py` over the current parser.

# Task: design a deterministic grammar for a spoken fraud-rule language

You are designing the parser for a bank's fraud-rule engine. A risk desk speaks each rule in English. Our service must turn each text into exactly one compiled rule tree, deterministically, with plain Python 3.12 (standard library only: `re`, `unicodedata`, `json`). No LLM runs at parse time. Your job is to produce the **grammar, the lexicon and a test corpus** that our Python parser will implement.

Everything you need is in this prompt. Do not invent keywords, windows, operators or outcome words that are not listed here.

## 0. The parser that already exists (build on it, do not replace it)

`night_watch/compiler.py` already does the following, and your output must plug into it:

1. **Pre-processing of each rule text**, in this order:
   - every double-quoted literal is parsed with `json.loads` and replaced by a token `@0@`, `@1@`, … (the original value is kept in a `literals` dict, case and Bangla intact);
   - the remaining text is **lower-cased**, curly `’` becomes `'`, and runs of whitespace become one space;
   - the stop phrase ("don't check any further rules" / "keep checking the rest") is cut off the end;
   - the outcome ("decline it as an account takeover, freeze the account") is cut off the front ("… when …", optionally "N things (come together):") or the back ("if … , then …");
   - "and on top of both of those" becomes "and";
   - the four-kinds parenthetical "(transfers, mfs cash-outs, card payments or bill payments)" and its singular form become the token `(four outgoing types)`;
   - these idioms get underscores so they are not split on "and"/"or": `at_least`, `no_more_than`, `more_than`, `less_than`, `or_more`, `or_less`, `or_null`.
2. **`condition(text, literals)`** splits the remaining text into a tree and calls **`atomic_condition(text, literals) -> leaf | None`** on each piece. A leaf is `{"fact": keyword, "op": op, "value": value}`.
3. An undefined concept becomes a fact named **`unknown.<snake_case_name>`** (for example `unknown.risk_score`, `unknown.failed_logins_17m`). It evaluates as missing and is never reported. Never round an unsupported window to a real one.
4. Compilation failure is signalled by raising `CompilationError`.

Today `atomic_condition` recognises only about seven sentence shapes (SIM swap minutes, new payee, failed logins in N minutes, outgoing count in N minutes, a few numeric event fields, memo/payee-name equality, `is missing or null`). These valid desk sentences all fail today and must work after your change:

- "If the amount is more than 20000 Taka and the payment was sent by RTGS, hold it for the analysts as a social engineering scam and keep checking the rest."
- "Decline it as card testing when the card has been used 3 or more times in the 5 minutes before this one. Don't check any further rules."
- "If the memo contains any of these, ignoring case: \"gift\", \"invest\", then hold it as a social engineering scam, and keep checking the rest."
- "If it is not the case that the merchant's country is one of these: \"BD\", decline it as card testing and keep checking the rest."
- "Hold it for the analysts as mule activity when the payee account has received transfers from 3 or more different accounts in the 30 minutes before this one, including this one, and keep checking the rest."
- "If the customer is elderly and the amount is at least 10000 Taka, hold it for the analysts as a social engineering scam, and keep checking the rest."
- "If both the customer's account was last active 365 or more days before tonight and the amount is at least 5000 Taka, decline it as a dormant reactivation, freeze the account, and don't check any further rules."

Known weaknesses of the current `condition()` splitter that your procedure must fix:
- `either X or Y` is split on every " or ", so it breaks when X or Y contains "or" (a list, "or_more" is safe, but "is one of @0@ or @1@" is not);
- `both X and Y` just strips "both" and re-splits on every "and", so the group does not end at the right place inside a longer chain;
- `any one of these:` / `all of these:` lists are split on commas, which collides with comma-separated literal lists;
- `N things (come together):` is only understood right after an outcome that comes first;
- `it is not the case that` swallows everything after it instead of exactly one group;
- lists of literals ("is one of these: @0@, @1@ and @2@", "is none of these: @0@") are not parsed at all.

---

## 1. Target: the compiled rule

```
compiled rule { "id": string,
                "when": condition,
                "then": { "decision": "APPROVE"|"HOLD"|"DECLINE",
                          "reason": "ACCOUNT_TAKEOVER"|"MULE_ACTIVITY"|"SOCIAL_ENGINEERING_SCAM"|"CARD_TESTING"|"DORMANT_REACTIVATION"|"NONE",
                          "freeze": boolean },
                "stop": boolean }

condition { "fact": keyword, "op": operator, "value": value }
        | { "all": [ condition, ... ] }
        | { "any": [ condition, ... ] }
        | { "not": condition }
```

`id` comes from JSON, never from the text. Nesting is at most 5 levels. Operators:

| op | value | meaning |
| --- | --- | --- |
| `eq`, `neq` | same JSON type as fact | exact equality / inequality |
| `gt`, `gte`, `lt`, `lte` | integer | numeric compare |
| `in`, `not_in` | array | fact equals one / none of the elements |
| `contains_any` | array of strings | case-insensitive substring after NFC |
| `is_missing` | ignored (use `null`) | fact missing or null |

## 2. How the desk speaks (guaranteed conventions)

The wording is free and changes between rulesets (outcome first or last, one sentence or two), but these conventions always hold:

| What | How it is said |
| --- | --- |
| Names | Never a code name (no `f.*`, no `event.*`, no event-type keyword like `TRANSFER`, no rule id). Every fact is named by its meaning, with enough detail that exactly one keyword fits. Example: "the number of outgoing payments (transfers, MFS cash-outs, card payments or bill payments) from the same account in the 10 minutes before this one" is `f.out_count_10m`. Outgoing payments are **always** said with their four kinds. |
| Numbers | Digits exactly: `50000`, `60`, `-5`. Never spelled out, rounded, abbreviated (`50k`, "an hour") or with separators. "Taka" or "minutes" may follow. |
| Open text values | Memo words, names, places, merchant and biller categories, reset methods: in ASCII double quotes, exact case, spacing and Bangla kept: `"Cash"`, `"GROCERY"`. |
| Published enum values | Rails, segments, age bands, entry modes, verdicts may be said in plain words that fit exactly one value: "sent by RTGS", "elderly customers", "aged 60 or more" means `"60+"` (NOT `gte 60`). |
| Types | Booleans are `true` / `false`; null is `null`. When a value's type differs from the fact's type, the type is named: "the number 1" means JSON `1`, "the string \"7000\"" means JSON `"7000"`. Keep the named type, never coerce. |
| Boundaries | `gte`: "X or more", "at least X". `lte`: "X or less", "no more than X". `gt`: "more than X". `lt`: "less than X". Never "over", "under", "above", "below", "up to", "within", "between", "around", "about". |
| Not and missing | `neq`: "is not equal to", "is something other than". `not`: "it is not the case that …", said once over the whole group it covers. `is_missing`: "is missing or null". "Unless" is never used. |
| Lists | Every element, in order: "is one of", "is none of" (also for one element: "is none of these: \"BD\""). "is not equal to" is only ever `neq`. `contains_any`: "contains any of these, ignoring case: …". Empty list/group is said with what it gives: "one of an empty list of values, which is never true" (`in []`), "all of an empty list of conditions are met, which is always true" (`{"all": []}`). |
| Grouping | Never a bare "A and B or C". Nested all/any are said as "both … and …", "either … or …", "all of these: …", "any one of these: …", or a spoken list ("three things: …", "three things come together: …"). |
| Nothing extra | Every part of the condition is said, and nothing else: no purpose, no extra condition. |

**Outcome**, said completely, once, with these exact words (form may vary, the word never does):

| Part | Words |
| --- | --- |
| Decision | "approve it" · "hold it" (may add "for the analysts") · "decline it". Said even when it equals the default. |
| Reason | "as an account takeover", "as mule activity", "as a social engineering scam", "as card testing", "as a dormant reactivation"; NONE: "with no fraud reason". |
| Freeze | `true`: "and freeze the account" (or "freeze the account"). Otherwise nothing. |
| Stop | `true`: "don't check any further rules". `false`: "keep checking the rest". Always said, possibly in its own sentence ("Once that matches, don't check any further rules."). |

The words "stop", "block", "reject", "flag" and "allow" are never used for an outcome.

A rule may, on purpose, mention something the keyword table does not define (a risk score, a window that does not exist such as 17 minutes or a 25-minute out-count). That leaf must compile to an **undefined fact** named `unknown.<snake_case_name>` (see §0), which evaluates as missing. It must never be rounded to the nearest real window and must never make compilation fail.

## 3. Keyword table (the only facts that exist)

### 3.1 Event types (for `event.type` and for naming types inside features)
login `LOGIN` · device change `DEVICE_CHANGE` · SIM swap `SIM_SWAP` · password reset `PASSWORD_RESET` · beneficiary add `BENEFICIARY_ADD` · transfer `TRANSFER` · MFS cash-out `MFS_CASHOUT` · card payment `CARD_TXN` · bill payment `BILL_PAY` · salary credit `SALARY_CREDIT` · incoming remittance `REMITTANCE_IN` · analyst verdict `ANALYST_VERDICT`. (Also exist but never compared: `SESSION_START`, `SESSION_END`, `RULES_UPDATE`.)

### 3.2 Event fields (read from the current event)
| Keyword | Meaning |
| --- | --- |
| event.type | the event type |
| event.amount | amount in whole Taka (money events) |
| event.account_id | the customer's own account |
| event.customer.id | the customer |
| event.customer.segment | STUDENT, SALARIED, BUSINESS, ELDERLY, EXPAT_FAMILY, GENERAL |
| event.customer.age_band | 18-25, 26-35, 36-45, 46-59, 60+ |
| event.customer.account_age_days | days since the account was opened |
| event.customer.last_active_days | days since the customer was last active before tonight |
| event.customer.avg_monthly_out | average monthly outgoing amount in Taka |
| event.customer.home_geo | the customer's usual city or district |
| event.geo | where this event was made |
| event.device_id | the device used |
| event.rail | NPSB, BEFTN, RTGS, INTERNAL |
| event.memo | free text the customer wrote on a transfer or MFS cash-out |
| event.counterparty.account_id / .bank / .name | payee account / bank / name (transfer) |
| event.counterparty.first_seen | date this customer first paid this payee, or null |
| event.agent_id | the MFS agent who paid the cash out |
| event.card_id | the card used |
| event.merchant.id / .category / .country | merchant id / what it sells / its country |
| event.entry_mode | ONLINE or POS |
| event.biller_category | what kind of bill |
| event.source | who paid the salary |
| event.source_country | where the remittance came from |
| event.success | whether the login worked |
| event.old_device_id / event.new_device_id | device before / after the change |
| event.method | how the password was reset |
| event.beneficiary.account_id / .bank / .name | the saved payee's account / bank / name |
| event.ref_seq | seq the verdict is about |
| event.verdict | FRAUD or LEGIT |

### 3.3 Built-in facts
| Keyword | Type | Meaning |
| --- | --- | --- |
| account.balance | integer | what the customer could still spend from the account just before this event |
| txn.hour | integer | hour a clock in Dhaka showed when the event happened, 0–23 |
| txn.geo_is_home | boolean | the event's place is exactly the customer's home city/district |
| txn.amount_pct_of_monthly_avg | integer | floor(amount × 100 / max(1, avg monthly outgoing)) |
| counterparty.is_new | boolean | a transfer to a payee this customer has never paid before |
| counterparty.first_seen_days | integer | how many days ago (Dhaka calendar) the customer first paid this payee |
| counterparty.confirmed_fraud | boolean | analysts have confirmed this payee as a fraudster |
| counterparty.mins_since_beneficiary_add | integer | full minutes since this customer last added this payee as a beneficiary |

### 3.4 Features (history aggregates)
Columns: aggregation · event types counted · grouping key (shared with the current event) · window in minutes ("all" = whole night, latest event) · whether the current event also counts · filter.

| Keyword | Agg | Types | Key | Window | Cur | Filter |
| --- | --- | --- | --- | --- | --- | --- |
| f.agents_90m | distinct agent_id | MFS_CASHOUT | account | 90 | yes | — |
| f.bills_20m | count | BILL_PAY | account | 20 | no | — |
| f.card_30m | count | CARD_TXN | card | 30 | no | — |
| f.card_cnt_5m | count | CARD_TXN | card | 5 | no | — |
| f.card_count_10m | count | CARD_TXN | card | 10 | no | — |
| f.card_max_120m | max amount | CARD_TXN | card | 120 | yes | — |
| f.card_max_30m | max amount | CARD_TXN | card | 30 | no | — |
| f.card_txn_15m | count | CARD_TXN | card | 15 | no | — |
| f.cash_count_60m | count | MFS_CASHOUT | customer | 60 | no | — |
| f.cash_max_45m | max amount | MFS_CASHOUT | account | 45 | no | — |
| f.cashouts_10m | count | MFS_CASHOUT | account | 10 | no | — |
| f.cp_senders_30m | distinct sender account_id | TRANSFER | payee account | 30 | yes | — |
| f.cust_amt_60m | sum amount | TRANSFER, LOGIN | customer | 60 | no | — |
| f.dev_big_60m | count | TRANSFER, MFS_CASHOUT | device | 60 | no | amount ≥ 10000 |
| f.dev_fail_30m | count | LOGIN | device | 30 | no | success = false |
| f.dev_people_60m | distinct customer.id | LOGIN, TRANSFER | device | 60 | no | — |
| f.devices_60m | distinct device_id | LOGIN | customer | 60 | no | — |
| f.failed_25m | count | LOGIN | customer | 25 | no | success = false |
| f.failed_logins_20m / _30m / _45m / _60m | count | LOGIN | customer | 20 / 30 / 45 / 60 | no | success = false |
| f.last_memo | latest memo | TRANSFER | account | all | no | — |
| f.last_out_memo | latest memo | TRANSFER, MFS_CASHOUT | account | all | no | — |
| f.last_reset_method | latest method | PASSWORD_RESET | customer | all | no | — |
| f.mins_since_device_change | minutes since latest | DEVICE_CHANGE | customer | all | no | — |
| f.mins_since_fail | minutes since latest | LOGIN | customer | all | no | success = false |
| f.mins_since_login | minutes since latest | LOGIN | customer | all | no | success = true |
| f.mins_since_out | minutes since latest | 4 outgoing | account | all | no | — |
| f.mins_since_reset | minutes since latest | PASSWORD_RESET | customer | all | no | — |
| f.mins_since_sim_swap | minutes since latest | SIM_SWAP | customer | all | no | — |
| f.new_device | latest new_device_id | DEVICE_CHANGE | customer | all | no | — |
| f.out_cnt_60m | count | 4 outgoing | account | 60 | no | — |
| f.out_count_10m / _15m / _20m / _25m / _30m | count | 4 outgoing | account | 10/15/20/25/30 | no | — |
| f.out_new_sum_90m | sum amount | TRANSFER | account | 90 | no | payee never paid before (first_seen null) |
| f.out_sum_30m_inc | sum amount | 4 outgoing | account | 30 | **yes** | — |
| f.out_sum_15m / _30m / _60m / _90m | sum amount | 4 outgoing | account | 15/30/60/90 | no | — |
| f.payers_60m | distinct sender account_id | TRANSFER | payee account | 60 | no | — |
| f.senders_15m | distinct sender account_id | TRANSFER | payee account | 15 | yes | — |
| f.senders_to_cp_60m | distinct sender account_id | TRANSFER | payee account | 60 | yes | — |
| f.small_card_10m | count | CARD_TXN | card | 10 | no | amount ≤ 100 |
| f.tr_max_60m | max amount | TRANSFER | account | 60 | no | — |

"4 outgoing" = transfers, MFS cash-outs, card payments and bill payments, always spoken together.

No other window exists. Traps: there is no `f.failed_logins_25m` (25 is `f.failed_25m`), no `f.out_count_60m` (60 is `f.out_cnt_60m`), card counts have irregular names (5 → `card_cnt_5m`, 10 → `card_count_10m`, 15 → `card_txn_15m`, 30 → `card_30m`), `f.payers_60m` excludes the current transfer while `f.senders_to_cp_60m` includes it, `f.out_sum_30m_inc` includes the current event while `f.out_sum_30m` does not. "already", "earlier", "before this one" mean the current event is excluded unless the text also says it counts ("including this one", "this event also counts"). "It's a transfer to a payee they have never paid before" is `counterparty.is_new eq true`, not `event.type`. "SIM was swapped 60 minutes ago or less" is `f.mins_since_sim_swap lte 60`. "N or more times in the M minutes" is a count feature `gte N`.

## 4. Worked examples (ground truth)

Text A: "If the customer's SIM was swapped 60 minutes ago or less, and it's a transfer to a payee they have never paid before, and on top of both of those either the amount is 50000 Taka or more or the account has already sent 1 or more outgoing payments (transfers, MFS cash-outs, card payments or bill payments) in the 10 minutes before this one, then decline it as an account takeover, freeze the account, and don't check any further rules."

Text B (same rule, other words): "Decline it as an account takeover and freeze the account when three things come together: the customer's latest SIM swap was 60 minutes ago or less, it's a transfer to a payee this customer has never paid before, and either the amount is at least 50000 Taka or this account already made at least 1 outgoing payment (a transfer, MFS cash-out, card payment or bill payment) in the 10 minutes before this one. Once that matches, don't check any further rules."

Both compile to:
```json
{"when": {"all": [
   {"fact": "f.mins_since_sim_swap", "op": "lte", "value": 60},
   {"fact": "counterparty.is_new", "op": "eq", "value": true},
   {"any": [ {"fact": "event.amount", "op": "gte", "value": 50000},
             {"fact": "f.out_count_10m", "op": "gte", "value": 1} ]} ]},
 "then": {"decision": "DECLINE", "reason": "ACCOUNT_TAKEOVER", "freeze": true},
 "stop": true}
```

Text C: "If the customer has failed to log in 2 or more times in the 45 minutes before this event, and their SIM was swapped 60 minutes ago or less, hold it for the analysts as an account takeover, and keep checking the rest."
```json
{"when": {"all": [
   {"fact": "f.failed_logins_45m", "op": "gte", "value": 2},
   {"fact": "f.mins_since_sim_swap", "op": "lte", "value": 60} ]},
 "then": {"decision": "HOLD", "reason": "ACCOUNT_TAKEOVER", "freeze": false},
 "stop": false}
```

## 5. What to produce

Produce five artifacts, each in its own fenced block, in this order. Be exhaustive and precise; we will implement them literally. **Every regex you write must match the pre-processed text described in §0**: lower case, single spaces, literals as `@N@` tokens, the underscored idioms, and `(four outgoing types)`. Use Python `re` syntax and `re.fullmatch` semantics for leaves.

### Artifact 1: `pipeline.md` — the parsing procedure
A numbered, deterministic procedure our Python code will follow, covering at least:
1. Normalisation (whitespace, curly quotes/apostrophes to ASCII, keep text inside double quotes byte-exact).
2. Masking quoted literals and numbers before any splitting.
3. Extracting the outcome (decision, reason, freeze, stop) whether it comes first, last, or in a separate sentence, and removing it so only the condition remains. Define how to find the boundary words ("If", "when", "then", ",", "Once that matches").
4. Splitting the condition into a tree: how to recognise "both … and …", "either … or …", "all of these:", "any one of these:", "N things (come together):", "it is not the case that …", "on top of both of those", plain chains joined by "and", and how far each group extends. Explain precedence and how to find the end of an inner group (e.g. the inner "either … or …" swallows the rest of its clause).
5. Parsing one leaf into (subject phrase, operator, value), including enum words, typed values ("the number 1", "the string \"7000\""), lists, empty lists, `is missing or null`, `true`/`false`/`null`.
6. Binding the subject phrase to a keyword (see Artifact 2) and the fallback to `unknown.<…>`.
7. Failure conditions that must produce a compile failure (no decision, no reason, no stop phrase, or leftover unparsed words).

### Artifact 2: `lexicon.json` — phrase → meaning
One JSON object with these keys:
- `"outcome"`: regexes (Python `re` syntax, case-insensitive) for each decision, each reason, freeze, stop-true and stop-false.
- `"operators"`: regexes for each comparator phrase, ordered so longer phrases win ("50000 or more" before "more than").
- `"enum_values"`: plain-word phrases → `[field keyword, value]` for segment, age band, rail, entry mode, verdict, event type.
- `"feature_attributes"`: phrase regexes that set each attribute used for feature lookup: `agg` (count / distinct / sum / max / latest / minutes_since), `types` (sets of event types, including the four-outgoing phrase), `key` (account / customer / card / device / payee account), `window` (number + "minutes"), `cur` (included vs excluded wording), `filter` (failed / successful login, amount ≥ 10000, amount ≤ 100, never-paid-before payee).
- `"direct_facts"`: regexes for every event field and every built-in fact in §3.2–3.3, each mapped to its keyword. Include several realistic paraphrases per entry.

### Artifact 3: `signatures.json` — feature lookup table
A JSON array with one entry per concrete feature keyword (expand every `{N}` window; there are 49): `{"keyword", "agg", "types", "key", "window", "cur", "filter"}`. The parser extracts these attributes from a phrase and picks the single entry that matches all of them; if none or several match, the leaf is `unknown.<snake_case_name>`. State any tie-breaking or defaulting rules explicitly (for example: what `cur` defaults to when the text says neither "earlier" nor "including this one").

### Artifact 4: `cases.jsonl` — test corpus
At least 80 lines, each `{"text": "...", "expected": <compiled rule without id>}`. Cover:
- every outcome form (first, last, separate stop sentence), every reason, freeze on and off, stop on and off;
- every operator, including `contains_any` with Bangla/Banglish memo words, `is_missing`, empty `in`/`not_in`, empty `all`/`any`;
- every grouping form, nesting to depth 4–5, `not` over a group;
- at least one case per feature family and the traps in §3.4 (irregular card names, 25 vs 45 minutes, `_inc` vs non-inc, payers vs senders_to_cp);
- typed values ("the number 1" against a boolean fact), negative numbers, enum plain words ("aged 60 or more" → `age_band eq "60+"`);
- undefined concepts (a "risk score", a 17-minute window, an outgoing count over 60 minutes said with `out_count` wording) mapping to `unknown.…` or to the right irregular keyword;
- texts A, B and C above verbatim, and the seven failing sentences in §0.

Write each test text the way a risk officer would actually say it, following §2 strictly. Vary the wording; do not reuse one template. `text` is the original spoken rule (before pre-processing), with real quotes.

### Artifact 5: `grammar.py` — drop-in code
One Python 3.12 module, standard library only, that implements Artifacts 1–3 and exposes exactly:

```python
def atomic_condition(text: str, literals: dict) -> dict | None: ...
def condition(text: str, literals: dict) -> dict: ...
```

with the same contracts as §0 (pre-processed input; return a leaf or group; `None` from `atomic_condition` when the text is not one leaf; raise `CompilationError` — import it as `from .compiler import CompilationError` is NOT allowed because of a circular import, so define `class CompilationError(ValueError)` in the module and we will unify it). Load the lexicon and signatures as Python constants inside the module, not from files. No `eval`, no network, no third-party packages. Keep every function deterministic and fast (a ruleset of 20 rules must compile in well under 100 ms).

## 6. Rules for your answer
- Use only the keywords, operators and outcome words listed above.
- Never output prose between artifacts beyond one-line headers.
- If something in this spec seems ambiguous, add a section `## Open questions` at the very end listing it, with the choice you made.
