from copy import deepcopy
from dataclasses import dataclass, field

from .events import MONEY_IN, MONEY_OUT


@dataclass(frozen=True)
class Reply:
    status: int
    body: dict


def error(code, status=400):
    return Reply(status, {"error": code})


def decision_body(decision, reason):
    return {"decision": decision, "reason_codes": [reason], "matched_rules": [], "actions": []}


@dataclass
class Ledger:
    balances: dict[str, int]
    capacity: int
    gap_ms: int
    default: dict
    holds: dict[str, dict] = field(default_factory=dict)
    hourly_holds: dict[str, int] = field(default_factory=dict)
    fraud_payees: dict[str, bool] = field(default_factory=dict)


def empty_program(ruleset):
    """Accept the default-only program for the first integration milestone."""
    default = ruleset.get("default")
    rules = ruleset.get("rules")
    return (
        isinstance(default, dict)
        and default.get("decision") in ("APPROVE", "HOLD", "DECLINE")
        and isinstance(default.get("reason"), str)
        and isinstance(rules, list)
        and all(isinstance(rule, dict) and rule.get("enabled") is False for rule in rules)
    )


def open_ledger(config):
    return Ledger(
        balances={row["account_id"]: row["balance"] for row in config["accounts"]},
        capacity=config["hold_capacity_per_hour"],
        gap_ms=config["gap_timeout_ms"],
        default=config["rules"].get("default", {"decision": "APPROVE", "reason": "NONE"}),
    )


def internal_recipient(event):
    if event.get("rail") == "INTERNAL":
        return event["counterparty"]["account_id"]
    return None


def resolve_verdict(ledger, event, referenced):
    if referenced is None:
        return
    fraud = event["verdict"] == "FRAUD"
    if fraud and referenced["type"] == "TRANSFER":
        ledger.fraud_payees[referenced["counterparty"]["account_id"]] = True
    hold = ledger.holds.pop(str(event["ref_seq"]), None)
    if hold is None:
        return
    if fraud:
        ledger.balances[hold["sender"]] += hold["amount"]
    elif hold["recipient"] is not None:
        ledger.balances[hold["recipient"]] += hold["amount"]


def apply_money(ledger, event):
    account = event["account_id"]
    amount = event["amount"]
    if event["type"] in MONEY_IN:
        ledger.balances[account] += amount
        body = decision_body("APPROVE", "NONE")
        explanation = "Incoming funds were credited."
    elif ledger.balances[account] < amount:
        body = decision_body("DECLINE", "INSUFFICIENT_FUNDS")
        explanation = "The available balance is below the payment amount."
    else:
        decision = ledger.default["decision"]
        reason = ledger.default["reason"]
        hour = event["ts"][:13]
        used = ledger.hourly_holds.get(hour, 0)
        explanation = "The active ruleset default determined the decision."
        if decision == "HOLD" and used >= ledger.capacity:
            decision, reason = "APPROVE", "HOLD_CAPACITY_EXCEEDED"
            explanation = "The hourly hold capacity was exhausted, so the payment was approved."

        recipient = internal_recipient(event)
        if decision in ("APPROVE", "HOLD"):
            ledger.balances[account] -= amount
        if decision == "HOLD":
            ledger.hourly_holds[hour] = used + 1
            ledger.holds[str(event["seq"])] = {
                "sender": account, "amount": amount, "recipient": recipient,
            }
        elif decision == "APPROVE" and recipient is not None:
            ledger.balances[recipient] += amount
        body = decision_body(decision, reason)
        body["facts"] = {}

    body["balance_after"] = ledger.balances[account]
    body["explanation"] = explanation
    return Reply(200, body)


def transition(before, event, referenced=None):
    kind = event["type"]
    if kind == "SESSION_START":
        ledger = open_ledger(event["config"])
        if not empty_program(event["config"]["rules"]):
            return ledger, error("COMPILATION_FAILED", 422)
    else:
        ledger = deepcopy(before)
        if kind == "RULES_UPDATE":
            if not empty_program(event["rules"]):
                return ledger, error("COMPILATION_FAILED", 422)
            ledger.default = event["rules"]["default"]
        elif kind == "ANALYST_VERDICT":
            resolve_verdict(ledger, event, referenced)
        elif kind in MONEY_IN | MONEY_OUT:
            return ledger, apply_money(ledger, event)
    return ledger, Reply(200, decision_body("ACK", "NONE"))
