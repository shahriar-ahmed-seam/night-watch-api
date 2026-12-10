# Night Watch implementation plan

Build a deterministic service that can explain every Taka and reproduce every response. The first milestone is an HTTP replay of a synthetic night with an empty ruleset. The second is the complete Night 0 replay with the real English compiler. The release candidate must then survive unseen wording, concurrent deliveries, missing events and recovery tests.

The highest leverage is getting the **meaning of each rule** and **the order of state changes** right. A single mistranslation can change several graded facts, the decision, the balance and the next attack. A single duplicate debit can corrupt a whole night. Give both problems independent test teams from the start.

## 1 Set the scoring targets

| Scored dimensions | Marks | Evidence to collect |
| --- | ---: | --- |
| Facts and features 18, rule engine 14 | 32 | Compare every fact and ordered match against independently calculated answers. |
| Concurrency 12, out of order 12, idempotency 9, isolation 6 | 39 | Replay the same night under different delivery schedules and compare each response and final state. |
| Ledger 10, consequences 12 | 22 | Reconcile balances and reproduce decisions on labelled fraud scenarios, including repeat attacks. |
| Validation | 7 | Exercise every status and error code, then prove the effect on the next valid event. |

Optimize for exact enforcement of the supplied rules. The Taka calculation rewards fraud stopped and subtracts 1.5 times the value of legitimate payments held or declined. The reference decisions earn full consequence credit even when the rules miss fraud. Adding an independent fraud score can lower both correctness and Taka saved.

Use Problem Statement §§5–12 for HTTP, money and scoring, Rule Language §§1–2 for semantics, and Night 0 for the published example. Keep the supplied pack private. Record organizer clarifications alongside the affected tests. Treat the acceptance thresholds below as team targets.

## 2 Agree on the architecture and interfaces

Use Python, Starlette with Uvicorn, one asynchronous application worker and SQLite on a persistent local filesystem. Give each session one owner. Bound database and compiler queues. Run short database transactions on a dedicated writer and CPU-heavy compilation in a bounded worker pool. Avoid holding a database transaction open while waiting for compilation or a missing sequence.

Enforce one active instance with a process-level lock tied to the data directory, one host and one worker. Disable reload, overlapping replacement and autoscaling. Let the supervisor restart the pinned process and let readiness wait for recovery. The host and disk are single points of failure. Stage a restore drill and keep recoverable backups on separate storage. [Python asynchronous queues](https://docs.python.org/3/library/asyncio-queue.html) · [SQLite write-ahead logging](https://sqlite.org/wal.html)

### Shared contracts

| Interface | Responsibility |
| --- | --- |
| `validate(raw, session)` | Return a typed event and canonical payload or the exact HTTP error. |
| `submit(event, arrival)` | Return a future for the stored HTTP reply. Own ordering, retries and gap deadlines. |
| `compile(ruleset)` | Return an immutable rule tree, ordered rules and the union of all enabled fact dependencies, or a compilation failure. |
| `resolve(keys, event, before)` | Read a frozen view of prior state. Return typed values with a distinct internal missing marker. |
| `evaluate(program, values)` | Return ordered matches, reasons, proposed decision and freeze evidence. |
| `transition(before, event, program)` | Produce the reply and one change set covering ledger, history and configuration. |
| `commit(session, seq, changes, reply)` | Store changes and the exact reply atomically. Publish the new state and resolve waiters only after success. |

Define common types for the envelope, 15 event variants, JSON scalars, rule nodes, outcomes, replies and state changes. Keep simulated event time, request arrival time and sequence number separate. Use integer Taka throughout. The integrator owns these shared types and one executable example per interface.

**First integration check** — Start a synthetic session with 100 Taka, approve a debit of 70, replay that debit, then attempt another 70. Both copies must return 30 remaining. The final debit must decline for insufficient funds and leave 30. Exercise this through real HTTP with an empty ruleset.

## 3 Dispatch parallel work

After the contracts land, give each workstream a separate branch or worktree and its own tests. Run all rows concurrently. Use fixed contract fixtures where a dependency is still in progress. One integrator reviews shared changes and runs the combined suite on every merge.

| Owner | Deliverable | Handoff test |
| --- | --- | --- |
| Integration | Shared types, entry point, build commands and CI | Clean checkout runs the synthetic night. |
| HTTP | Raw JSON decoder, schemas, errors and serialization | Invalid delivery followed by corrected same sequence succeeds. |
| Sequencing | Session ownership, pending requests, deadlines and duplicate cache | Random schedules agree with serial execution. |
| Storage | Journal, recovery, snapshots and retention | Kill after commit, retry and get the original reply. |
| Ledger | Credits, debits, holds, verdicts, capacity and freezes | Reconcile both sides of an internal transfer. |
| Facts | Keyword catalog, history indexes and built-ins | Every supported key agrees with a slow history scan. |
| Compiler | English grammar, binding and compilation cache | Recover both published rule trees and unseen paraphrases. |
| Evaluator | Typed operators, rule order, stopping and conflict policy | Truth tables and overlapping rules pass. |
| Language challenge team | Independently written English examples with expected trees | Keep a blind set away from compiler development. |
| Simulator | Independent reference engine and concurrent HTTP driver | Produce a minimal reproducible trace for each failure. |
| Operations and demo | Deployment, load tests, recovery drill, README and video | Reproduce the deployed build and demonstrate a live replay. |

Merge the HTTP, sequencing, storage and ledger path first. In parallel, test the evaluator and facts against hand-authored trees. Join the compiler only after those pass. This makes a wrong answer traceable to translation, feature calculation, rule evaluation or state changes.

## 4 Make delivery deterministic

### Validate before consuming a sequence

Read the raw body. Reject malformed JSON, non-object roots and non-JSON numeric constants. Distinguish absent or null required fields from type and value errors. Check exact enums, real dates, whole-second timestamps with the required offset, positive integer amounts, nested blocks, sessions and both accounts of an internal transfer. Keep booleans distinct from integers. Allow a missing or null memo and a required but nullable `first_seen`. Ignore unlisted fields for domain logic. [Python JSON decoding](https://docs.python.org/3/library/json.html)

Return errors as a single JSON object, for example `{"error":"MISSING_FIELD"}`. Use the six specified 400 codes exactly — `MALFORMED_JSON`, `MISSING_FIELD`, `INVALID_FIELD`, `UNKNOWN_TYPE`, `UNKNOWN_SESSION` and `UNKNOWN_ACCOUNT`. Each leaves the slot available. Test that the framework never substitutes its own validation body. A valid start registers the session exactly once, even under concurrent retries.

### Process each sequence once

1. Validate the body and event before accepting it into a slot. Serialize acceptance under the session owner and compare the canonical documented payload with any pending or completed copy.
2. An identical pending copy joins the same result. An identical completed copy gets the original status and body even after a rule change, verdict or session end. A conflicting valid copy gets 409 `PAYLOAD_MISMATCH`. A valid delivery for a skipped slot gets 409 `STALE_SEQ`.
3. Buffer higher sequences and keep accepting arrivals. Use a monotonic clock for gap deadlines. Process the next available sequence and drain contiguous events in order.
4. Expire overdue absent slots together using the policy in section 8. A later arrival does not extend an existing deadline. A valid event arriving before expiry remains present even if validation, processing or durable acknowledgment finishes later. Resolve races using the observed complete-body arrival time and a single serialized decision about slot acceptance. Register complete bodies before expensive validation and classify candidates that arrived before the deadline before marking the slot skipped. Test a valid body that arrives before expiry and finishes validation and durable admission afterward.
5. Commit each transition once and retain replies after `SESSION_END`. A client disconnect detaches that waiter from the shared result. The owner still resolves the accepted event and persists the reply for retries.

**Check** — Send sequence 4 before 3, two copies of 4 while it waits, a changed copy, a missing slot, a late copy and a retry after the session ends. Repeat with identical customer, account and rule IDs in two sessions. Verify the exact statuses, history membership and balances.

### Recover without repeating effects

Persist pending admissions before treating them as durable. Store documented payload identity, acceptance time and deadline information, including enough information to reconstruct each gap. Commit the event’s effects, compiled program or failure, reply, cursor and affected pending or skipped records together. Publish the new in-memory state and reply only after success. If commit outcome is uncertain, check the durable record before repeating any transition.

Use WAL with `synchronous=FULL` for durable acknowledgments. Keep the database and its WAL on the same local volume. Pin a maintained SQLite build with upstream WAL fixes. Store unbounded integers in exact encodings such as canonical decimal text or JSON text where bounds are unspecified. Verify values beyond the signed 64-bit range round-trip through persistence. Record live timer deadlines with a monotonic clock and persist a recoverable deadline using boot identity and UTC as needed. After recovery, resume overdue slots against the original deadline while preserving every admitted event. [SQLite WAL and durability](https://sqlite.org/wal.html)

Restore active sessions by replaying committed state or versioned snapshots and journal entries. Store reply bodies and compiled programs so recovery can reuse them directly. Exercise process termination before commit, after commit but before reply, and during a buffered wave. Also exercise client disconnect, restart on the same volume and restore from a consistent backup onto a clean host. The grader applies no money effect when its request times out. A commit alone cannot prove delivery. Reserve time for the durable commit and network reply before starting expensive work, and test a disconnect immediately after commit. Preserve the committed response for retries after an ambiguous disconnect.

## 5 Implement the bank and its history

### Apply the money pipeline in order

1. Acknowledge valid non-money events with `ACK`, `["NONE"]`, empty matches and empty actions, subject to the compilation failure rule in section 6. Apply their specific effects, including ruleset replacement, history changes and analyst verdicts.
2. Always credit salary and remittance events, including credits into frozen accounts. For outflows, check a frozen source before checking available funds. Return the appropriate system decline immediately when either fails.
3. For eligible outflows, resolve facts from the pre-event state and evaluate the live rules. If a proposed hold exceeds the session’s capacity for that Dhaka calendar hour, approve it with `HOLD_CAPACITY_EXCEEDED` and preserve the matches and facts.
4. Freeze the source once when the final decision is decline and a matched decline rule requests it. A freeze lasts for the night. Apply an approved debit, reserve a hold, or leave the funds available on decline. Credit the destination of an approved internal transfer in the same commit.
5. Return the available `balance_after` and a faithful explanation on every money event. Include the ordered matches, reasons and actions. Retain the accepted event in history even when it was declined before rules ran.

Only final holds consume capacity. Track open holds by original sequence. A fraud verdict releases the reservation. A legitimate verdict captures it without a second debit and credits an internal recipient once. Resolving a hold never restores hourly capacity. Independently, a fraud verdict on any processed transfer marks its payee as confirmed fraud for subsequent transfers, even if the original decision was approve or decline. Repeated verdicts cannot move the money again.

**Ledger proof** — With balances of 100 and 20, hold an internal transfer of 60. Available balances become 40 and 20. A legitimate verdict produces 40 and 80. On a separate replay, a fraud verdict produces 100 and 20 and marks the payee. Repeat both verdicts. Also test the last hold slot, hour rollover, a midnight boundary and a salary paid into a frozen account.

### Compute the complete fact set

Turn Rule Language §2 into a reviewed catalog. It contains **8 built-in facts and 49 concrete history features** after expanding the windows. Each entry records the exact key, applicable events, grouping key, filter, aggregation, window, current-event inclusion and empty result. Include a separate allowlist for event paths. Have a second agent verify every row against the table.

- Index processed events by account, customer, card, device and payee. Keep history across rule changes, including previously unused features. Use `ts` for inclusive windows and floor elapsed minutes. Use Dhaka calendar dates for first-seen days. Ignore `received_at` for decisions and ordering.
- A missing grouping key gives a missing fact. With a valid key and no qualifying history, counts and sums give zero. Maxima and latest values can be missing. A latest transfer with no memo supersedes an older memo. Include the current event only for catalog entries that say so.
- Compute balance before the debit, local hour, home geography, integer percentage of monthly outgoing average with a denominator of at least one, and the four payee facts. Keep beneficiary timing specific to the customer and payee.
- Return the union of built-ins and features used by **all enabled rules**, including rules after a stopping match and branches skipped during evaluation. Emit missing values as JSON null. Exclude event fields, disabled-only dependencies and unused keys. Treat unsupported keywords and windows as missing.

Start with a direct history scan in the independent reference engine. Compare the production indexes against it at each boundary, one second inside and one second outside. Check all 49 keys, including similarly named windows that differ only in current-event inclusion.

## 6 Compile English and evaluate rules

### Build the compiler around meaning

1. Protect quoted literals before interpreting punctuation or logical words. Retain exact text, type, spacing, Bangla and negative numbers. Extract the outcome, reason, freeze and stop instructions whether the outcome comes first or last.
2. Link phrases to the catalog by event family, measure, grouping key, filter, window and inclusion. Preserve an explicit unknown fact when the desk names an unsupported concept. A 17-minute window must never silently become 15 or 20.
3. Parse comparisons, membership, substring tests, missing checks and nested `all`, `any` and `not` groups into a typed syntax tree. Cover empty lists, spoken lists, multi-sentence rules and nesting through five levels. Check that every condition phrase, threshold and quoted literal is accounted for.
4. Validate the complete tree and precompute dependencies. Cache successful translations by exact text and compiler revision. Compose the active program from the full ruleset, including current metadata, default and enabled flags. Reusing an ID or version must never revive old logic.
5. Compile on session start and rule replacement only. Work on a candidate program separately. Install it atomically at the right sequence. Keep all subsequent decisions deterministic and local.

Treat the deterministic parser as the release baseline. The compiler workstream may qualify a pinned, local, schema-constrained model for unresolved English. Supply rule text and the catalog. Validate its proposed tree against the source literals, comparisons, outcome and allowed keys. Enable it only after it improves a blind set and passes cold-cache concurrent latency and memory tests. Preload it and bound queue and execution time against the oldest affected request. Disable it in the release configuration if it fails any of those checks.

A genuinely uncompiled ruleset receives 422 `COMPILATION_FAILED`. Consume the sequence and cache that response. A failed start keeps its accounts and default. A failed update retains the previous program. Test both through injected failures. Every valid ruleset in the release corpus should compile.

### Evaluate deterministically

Sort enabled rules by ascending priority, then ID by code point. Evaluate until a matching stop rule. Store every match in evaluation order. Use the default only when nothing matches. Keep the policy for combining matches in one small function.

Implement all ten operators with strict JSON types. Missing or incompatible values make comparisons false, including `neq` and `not_in`, except that `is_missing` recognizes null or absence. Apply group negation afterwards. Compare exact strings for equality. For `contains_any`, normalize both sides to Unicode NFC and lowercase them. Test empty strings, empty collections, booleans versus numbers and values larger than 32 bits.

### Prove the compiler can generalize

The challenge team starts from reviewed trees and writes fresh English without seeing parser patterns. Hold out entire wording families. Give each leaf witnesses that flip its result. Mutate one detail at a time, such as “at least” to “more than”, customer to account, or earlier to including this payment. Compare dependencies, outcomes, stop behavior and truth tables. Equivalent trees may differ structurally.

For Night 0, the first rule must mean a recent SIM swap **and** a new payee **and** either a large amount or a prior outgoing payment. The update restates this rule and adds a failed-login rule. A translation that treats either alternative as sufficient by itself must fail the test.

## 7 Build a grader that can find our mistakes

Use a separate serial reference implementation with hand-authored trees, a scan of raw history and simple ledger arithmetic. Keep its feature calculations, ordering expectations and money logic independent from production. Record the first differing field, prior state, compiled tree, event and delivery schedule. Shrink failures into permanent regression cases.

### Published replay

Load `Night_Watch_Night_0.json` from the local pack and read its wave metadata. Start request 4 before 3, then send 3 while 4 is pending. Replay all seven deliveries through HTTP. Compare statuses, ordered arrays, exact types and every graded field. Require a faithful explanation without requiring the sample’s exact wording.

At sequence 6, the transfer of 15,000 must produce `HOLD`, reason `ACCOUNT_TAKEOVER`, only `R-ATO-03`, no action and a balance of **65,000**. The four facts must be `f.mins_since_sim_swap = 15`, `counterparty.is_new = true`, `f.out_count_10m = 0` and `f.failed_logins_45m = 2`. Those two failures predate the rule update.

### Adversarial replay

| Scenario | Required observation |
| --- | --- |
| 30 simultaneous debits of 10 against 100, default approve | The first ten in sequence approve. The other twenty decline. Final balance is zero. |
| Concurrent identical and changed copies | One effect, identical original replies, exact conflict errors. |
| Dropped slots, invalid replacements and late copies | Invalid input consumes no slot. Expired slots stay stale. Buffered responses finish on time. |
| Rules change during a burst | Earlier events use the old rules. Later events see all history. Old duplicates keep their original response. |
| Two sessions reuse every business identifier | No balances, timers, holds, facts, fraud labels or cached replies leak across sessions. |
| Fraud and legitimate branches | Generate follow-up attacks from the service’s actual earlier decisions. Compare the next answer against the resulting state. |
| Crash, retry and slow compilation | One committed effect per sequence. Healthy sessions continue progressing. |

**Release targets** — Pass every published delivery, every catalog and operator case, and the blind language suite. Run at least 10,000 seeded synthetic nights with zero unexplained differences on specified behavior. Repeat representative nights over real HTTP with randomized waves and several concurrent sessions. Track pass rates by dimension and raw Taka separately. Hidden-test performance remains unknown.

## 8 Resolve the remaining ambiguities

The team lead owns organizer clarifications. Until clarified, use this table as the shared policy for implementation and examples. Keep approved alternatives in diagnostic tests and record any decision change here before updating expectations. Night 0 does not distinguish these cases.

| Open question | Provisional decision and test |
| --- | --- |
| Several rules match with different decisions | **Confirmed by organizer:** Use the strictest matched decision: `DECLINE > HOLD > APPROVE`. Stop evaluation on a matching stop rule. Test a leading APPROVE followed by a stopping DECLINE. |
| Several matched reasons | **Confirmed by organizer:** `reason_codes` contains reasons only from matched rules whose decision equals the winning rule-engine decision, deduplicated in first-seen order (`["NONE"]` if none). Keep every matching rule ID. Test mixed-decision matches and NONE. |
| Several missing sequences precede a buffered request | A slot’s deadline is its first higher valid delivery’s observed arrival plus the configured gap wait. Expire adjacent overdue missing slots together. A valid arrival strictly before the deadline is eligible. Test six consecutive gaps, staggered discovery and arrival on both sides of expiry. |
| A duplicate differs only in `received_at` or an unlisted field | **Confirmed by organizer:** Duplicates have the same `session_id`, `seq`, and documented payload, except `received_at` may differ. Compare documented keys excluding `received_at` (keep `ts`). Ignore object key order and preserve array order, absent versus null, exact strings and boolean versus number. Test a changed `received_at`, an extra-field change, and a changed `ts`. |
| Delivery has both an invalid body and a sequence conflict | Return the 400 after validating the documented event and account references. Apply sequence checks to valid deliveries. Official invalid test events have one defect. |
| Sequence 1 carries another event type | After field validation, an unknown session gets UNKNOWN_SESSION. In an existing session, a different payload for the accepted start gets PAYLOAD_MISMATCH. SESSION_START outside sequence 1 is INVALID_FIELD. A new event past SESSION_END is INVALID_FIELD. |
| Verdicts disagree on a previously assessed transfer | Resolve an open hold at most once. A repeated FRAUD marking is idempotent, and a FRAUD on a processed transfer marks its payee even after LEGIT. A verdict applied before its target exists has no deferred effect. Test opposing verdicts and verify the separate ledger and fraud-marker effects. |

Use an injected clock to test boundary order and a real HTTP run to measure it. A pending event undergoing compilation or commit remains present.

## 9 Prove the deployed service is ready

1. Build once in CI from a clean checkout with locked dependencies. Record the Git SHA, image digest, configuration checksum, SQLite and compiler versions and model artifact checksum if enabled. Promote that image and configuration from staging. Run tests, a dependency and image scan, and a tracked-file check for secrets and private contest files before making the repository public.
2. Run the single worker on an always-on host with stable public HTTPS, a writable persistent local volume, resource limits and a supervisor. Verify disk mount and free space at startup. Bind the application privately behind the proxy, preserve exact JSON errors, disable POST retries and caching, and set upstream timeouts above the 8-second grader budget. Load readiness only after database recovery and required compiler resources succeed. [Reverse proxy timeout and retry settings](https://nginx.org/en/docs/http/ngx_http_proxy_module.html)
3. Run the full replay through HTTPS from outside the host. Check DNS and certificate validity through the freeze window, exact paths and status bodies, and availability without authentication or redirect. Run bursts of about 30 requests per busy session with several concurrent sessions. Combine uncached compilation, gaps, duplicate deliveries and slow storage. Target readiness within 30 seconds, ordinary p99 below 250 ms and every stressed reply below 6 seconds. Measure at the external client and report the worst reply.
4. Rehearse graceful drain and forced restart on staging. Stop admitting traffic during drain, finish accepted work within the shutdown budget and preserve pending admissions for recovery. Probe an intentional second instance, a restart during a gap, commit uncertainty, and disk exhaustion. Restored replies and balances must match the replay. Dry-run host recovery from a consistent SQLite online backup and the original image and configuration. Record recovery time and backup age. Same-volume restart must retain all acknowledged writes. Host-loss restore may lose writes after the last backup. Report any lost interval and escalate before serving a potentially rolled-back night. [SQLite online backup](https://sqlite.org/backup.html)
5. Maintain an external uptime check and a small external synthetic replay on staging. Alert on consecutive readiness failures, unexpected 5xx and 422 rates, request age near the deadline, queue growth, disk/WAL size, failed backups and restarts. Keep request bodies, memos, rules and secrets out of routine logs. Identify the on-call owner and verify receipt of a test alert before submission.
6. Record a release receipt with the final HTTPS URL, Git SHA, image digest, configuration checksum, measured latencies, replay logs and recovery evidence. Disable deployment hooks, scheduled image refreshes, scale-to-zero and automatic application updates. During the freeze, recover the submitted build and state after an outage and use organizer guidance before changing the image, configuration or host.

**Release decision** — Resolve every unexplained mismatch, timing violation, lost write or session leak before submission. Re-run the affected suite and the complete HTTP replay after each fix. The team lead owns the final release decision.

## 10 Submit and preserve the evaluated build

All dates below use Bangladesh time. Use the release checks to drive implementation and respect the contest deadlines.

- [ ] Complete the README with setup, stack, test commands, architecture, assumptions, AI tools used and the reason for one serving worker. Keep secrets, journals and the private problem pack out of Git. Have every team member explain a trace.
- [ ] Record a short explanation video. Show 4 arriving before 3, the rule update counting earlier logins, the 65,000 balance, then a duplicate and a concurrent debit test. Close with the deployed health check and measured results. The problem statement ranks total score, then Taka saved, then the video.
- [ ] Before **10 December 2026 at 10:00 PM**, the team lead submits the public HTTPS base URL, repository link, deployed commit hash where requested and working video link. Verify access and save the submission confirmation.
- [ ] Follow the announcement’s visibility instructions. Keep the repository private until 10:00 PM and make it public by 10:05 PM. Prepare the final commit and deployment before the lock. Changing visibility requires no new commit.
- [ ] From 10:00 PM onward, keep the submitted service and code fixed. Monitor availability through **14 December at 10:00 PM**. The statement specifies a 48-hour grading window ending 12 December. The announcement requires the service to remain live and unchanged until finalists are announced on 14 December. Plan for the longer period.

## Definition of done

The team can reproduce the submitted build from its commit, demonstrate the expected result of every published delivery, explain the failure cases found by the independent simulator, and show that the public service meets its deadlines under concurrent load. The submission receipt, verification results and video all refer to the same build.
