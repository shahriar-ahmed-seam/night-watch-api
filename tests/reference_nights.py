"""Synthetic nights and a serial oracle independent of the runtime modules."""

import json
import random
from dataclasses import dataclass
from datetime import datetime, timedelta


ACK = {"decision": "ACK", "reason_codes": ["NONE"], "matched_rules": [], "actions": []}
DEBITS = {"TRANSFER", "MFS_CASHOUT", "CARD_TXN", "BILL_PAY"}
CREDITS = {"SALARY_CREDIT", "REMITTANCE_IN"}


@dataclass(frozen=True)
class Policy:
    default: str
    freeze_above: int | None = None
    failed_login_threshold: int | None = None

    def spoken(self):
        rules = []
        if self.freeze_above is not None:
            rules.append({
                "id": "R-freeze", "priority": 10, "enabled": True,
                "text": f"If the amount is more than {self.freeze_above} Taka, then decline it "
                        "as card testing, freeze the account, and don't check any further rules.",
            })
        if self.failed_login_threshold is not None:
            rules.append({
                "id": "R-login", "priority": 20, "enabled": True,
                "text": f"If the customer has failed to log in {self.failed_login_threshold} or more "
                        "times in the 45 minutes before this event, hold it for the analysts as "
                        "an account takeover, and keep checking the rest.",
            })
        return {"version": "R", "default": {"decision": self.default, "reason": "NONE"}, "rules": rules}


@dataclass
class Night:
    seed: int
    events: list[dict]
    policies: dict[int, Policy]
    omitted: set[int]


def generated_night(seed, *, allow_gap=False):
    rng = random.Random(seed)
    session = f"synthetic-{seed}"
    now = datetime.fromisoformat("2026-12-10T23:45:00+06:00")
    events = []
    policies = {}
    transfers = []
    accounts = [
        {"account_id": f"A-{number}", "customer_id": f"C-{number}", "balance": amount}
        for number, amount in enumerate((rng.randrange(60, 501), rng.choice([100, 2**68 + 1])), 1)
    ]

    def append(kind, **payload):
        nonlocal now
        now += timedelta(seconds=rng.randrange(10, 141))
        ts = now.isoformat()
        seq = len(events) + 1
        events.append(dict(session_id=session, seq=seq, type=kind, ts=ts, received_at=ts, **payload))
        return seq

    def customer(number):
        return {
            "id": f"C-{number}", "segment": "GENERAL", "age_band": "26-35",
            "account_age_days": 10, "last_active_days": 0,
            "avg_monthly_out": 100, "home_geo": "Dhaka",
        }

    def policy():
        return Policy(rng.choice(("APPROVE", "HOLD", "DECLINE")),
                      rng.choice([None, None, 74]), rng.choice([None, 1, 2]))

    selected = policy()
    seq = append("SESSION_START", config={
        "night_start": now.isoformat(),
        "night_end": (now + timedelta(hours=5)).isoformat(),
        "gap_timeout_ms": 1500,
        "hold_capacity_per_hour": rng.randrange(3),
        "accounts": accounts,
        "rules": selected.spoken(),
    })
    policies[seq] = selected
    for _ in range(18):
        choice = rng.randrange(12)
        number = rng.randrange(1, 3)
        profile = customer(number)
        if choice == 0:
            selected = policy()
            policies[append("RULES_UPDATE", rules=selected.spoken())] = selected
        elif choice == 1 and transfers:
            append("ANALYST_VERDICT", ref_seq=rng.choice(transfers),
                   verdict=rng.choice(("LEGIT", "FRAUD")))
        elif choice in (1, 2, 3):
            append("LOGIN", customer=profile, geo="Dhaka", device_id="D-1", success=choice == 1)
        else:
            money = {
                "customer": profile, "account_id": f"A-{number}",
                "amount": rng.choice([1, 10, 74, 75, 100, 2**68]),
            }
            if choice in (4, 5):
                append("SALARY_CREDIT", **money, source="Employer")
            elif choice == 6:
                append("REMITTANCE_IN", **money, source_country="GB")
            elif choice == 7:
                append("CARD_TXN", **money, card_id=f"card-{number}",
                       merchant={"id": "M-1", "category": "OTHER", "country": "BD"}, entry_mode="POS")
            elif choice == 8:
                append("BILL_PAY", **money, biller_category="ELECTRICITY")
            elif choice == 9:
                append("MFS_CASHOUT", **money, agent_id="agent-1", geo="Dhaka")
            else:
                internal = choice == 10
                transfers.append(append(
                    "TRANSFER", **money, rail="INTERNAL" if internal else "BEFTN",
                    device_id="D-1", geo="Dhaka",
                    counterparty={
                        "account_id": f"A-{3 - number}" if internal else "X-1",
                        "bank": "Bank", "name": "Payee", "first_seen": None,
                    },
                ))
    append("SESSION_END")
    omitted = {rng.randrange(2, 13)} if allow_gap else set()
    return Night(seed, events, policies, omitted)


class ReferenceLedger:
    """Track posted balances separately from reservations and replay decisions."""

    def __init__(self, night):
        self.night = night
        self.posted = {}
        self.records = {}
        self.open_holds = {}
        self.frozen = set()
        self.policy = None
        self.capacity = 0

    def available(self, account):
        reserved = sum(
            payment["amount"] for payment in self.open_holds.values()
            if payment["account_id"] == account
        )
        return self.posted[account] - reserved

    def post_debit(self, payment):
        self.posted[payment["account_id"]] -= payment["amount"]
        if payment.get("rail") == "INTERNAL":
            self.posted[payment["counterparty"]["account_id"]] += payment["amount"]

    def failed_logins(self, payment):
        timestamp = datetime.fromisoformat(payment["ts"])
        earliest = timestamp - timedelta(minutes=45)
        return sum(
            1 for event, _ in self.records.values()
            if event["type"] == "LOGIN" and event["success"] is False
            and event["customer"]["id"] == payment["customer"]["id"]
            and earliest <= datetime.fromisoformat(event["ts"]) < timestamp
        )

    def outflow(self, payment):
        account = payment["account_id"]
        amount = payment["amount"]
        reply = {"matched_rules": [], "actions": []}
        if account in self.frozen:
            decision, reason = "DECLINE", "ACCOUNT_FROZEN"
        elif amount > self.available(account):
            decision, reason = "DECLINE", "INSUFFICIENT_FUNDS"
        else:
            reply["facts"] = {}
            limit = self.policy.failed_login_threshold
            if limit is not None:
                reply["facts"]["f.failed_logins_45m"] = self.failed_logins(payment)
            threshold = self.policy.freeze_above
            if threshold is not None and amount > threshold:
                decision, reason = "DECLINE", "CARD_TESTING"
                reply["matched_rules"].append("R-freeze")
                reply["actions"].append({"type": "FREEZE", "account_id": account})
                self.frozen.add(account)
            elif limit is not None and reply["facts"]["f.failed_logins_45m"] >= limit:
                decision, reason = "HOLD", "ACCOUNT_TAKEOVER"
                reply["matched_rules"].append("R-login")
            else:
                decision, reason = self.policy.default, "NONE"

            if decision == "HOLD":
                hour = datetime.fromisoformat(payment["ts"]).replace(minute=0, second=0)
                used = sum(
                    1 for event, previous in self.records.values()
                    if previous["decision"] == "HOLD"
                    and datetime.fromisoformat(event["ts"]).replace(minute=0, second=0) == hour
                )
                if used < self.capacity:
                    self.open_holds[payment["seq"]] = payment
                else:
                    decision, reason = "APPROVE", "HOLD_CAPACITY_EXCEEDED"
            if decision == "APPROVE":
                self.post_debit(payment)
        return {**reply, "decision": decision, "reason_codes": [reason], "balance_after": self.available(account)}

    def apply(self, event):
        kind = event["type"]
        reply = ACK
        if kind == "SESSION_START":
            config = event["config"]
            self.capacity = config["hold_capacity_per_hour"]
            self.posted = {a["account_id"]: a["balance"] for a in config["accounts"]}
        if kind in {"SESSION_START", "RULES_UPDATE"}:
            self.policy = self.night.policies[event["seq"]]
        elif kind == "ANALYST_VERDICT":
            payment = self.open_holds.pop(event["ref_seq"], None)
            if payment is not None and event["verdict"] == "LEGIT":
                self.post_debit(payment)
        elif kind in CREDITS:
            account = event["account_id"]
            self.posted[account] += event["amount"]
            reply = {**ACK, "decision": "APPROVE", "balance_after": self.available(account)}
        elif kind in DEBITS:
            reply = self.outflow(event)
        self.records[event["seq"]] = event, reply
        return reply


def check_response(seed, event, status, body, expected, *, expected_status=200, schedule=()):
    context = f"seed={seed} seq={event['seq']} type={event['type']} schedule={schedule}"
    got = dict(body)
    if "balance_after" in expected:
        explanation = got.pop("explanation", None)
        if not isinstance(explanation, str) or not explanation.strip():
            raise AssertionError(f"{context} missing explanation")
        if "facts" not in expected and got.get("facts") == {}:
            del got["facts"]
    if status != expected_status:
        raise AssertionError(f"{context} HTTP {status}, expected {expected_status}; body={body}")
    for field in sorted(expected.keys() | got.keys()):
        if (
            field not in got or field not in expected
            or json.dumps(got[field], sort_keys=True) != json.dumps(expected[field], sort_keys=True)
        ):
            raise AssertionError(f"{context} field={field} actual={got.get(field)!r} expected={expected.get(field)!r}")
