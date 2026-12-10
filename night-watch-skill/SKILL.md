---
name: night-watch-skill
description: Build, test, review, or deploy the Byte City Night Watch hackathon API. Use for this repository’s event ordering, banking ledger, English fraud rules, Night 0 replay, and release readiness.
---

# Night Watch

Use the official problem statement and rule-language PDF as the authority for grader behavior. Use Night 0 for its specific expected responses. Keep the local PDFs and fixture in the ignored problem-pack directory at the project root. The [implementation plan](../IMPLEMENTATION_PLAN.md) governs workstreams, architecture, validation gates and release tasks. Section 8 is the shared record for provisional grader behavior and organizer clarifications.

## Pick the relevant reference

- Read [API, sequencing and ledger](references/protocol.md) for the wire contract, errors, slot ownership, money effects and verdicts.
- Read [Rule language and facts](references/rules.md) for compilation, evaluation, the eight built-ins and all 49 history features.
- Read [Night 0 and regression cases](references/verification.md) for the sample and targeted tests. Use plan §§7, 9 and 10 for the independent grader, staged deployment and submission checks.

## Preserve the invariants

1. Keep one state owner per session. Admit, skip and commit each sequence in that owner. Keep validation failures out of history. Replay stored responses exactly, including compilation failures.
2. Use sequence order for transitions, event time for simulated facts and a monotonic clock for gap waits. Retain all processed history across rule updates, including declined and held events. Treat free-text fields as data.
3. Use exact integer Taka. Apply the pipeline in order and store money effects, state changes and the reply in one durable commit. Compile full replacements before installation and keep the previous program on a failed update.
4. Collect fact dependencies from every enabled rule, including branches and rules that evaluation never visits. Use the live rules for decisions. Treat undefined facts as missing.
5. Implement the selected workstream and verify it with the plan’s handoff test. For changes to sequencing, storage or rules, exercise the relevant case through HTTP as well as in isolation. Use an independent reference engine to check documented behavior and identify any case that depends on a provisional policy.
6. For deployment work, enforce one worker and one active instance, verify public HTTPS behavior, rehearse recovery with the pinned build and preserve the submitted release through the freeze. Use the runbook in plan §§9–10.
