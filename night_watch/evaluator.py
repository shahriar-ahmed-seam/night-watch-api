import operator
import unicodedata
from dataclasses import dataclass

from .facts import REPORTED_FACTS, resolve


NUMERIC = {"gt": operator.gt, "gte": operator.ge, "lt": operator.lt, "lte": operator.le}
SEVERITY = {"APPROVE": 0, "HOLD": 1, "DECLINE": 2}


def equal(left, right):
    return type(left) is type(right) and left == right


def normalized(text):
    return unicodedata.normalize("NFC", text).lower()


def compare(actual, op, expected):
    if op == "is_missing":
        return actual is None
    if actual is None:
        return False
    if op in {"eq", "neq"}:
        return type(actual) is type(expected) and ((actual == expected) == (op == "eq"))
    if op in NUMERIC:
        return type(actual) is int and type(expected) is int and NUMERIC[op](actual, expected)
    if op in {"in", "not_in"}:
        if not isinstance(expected, list):
            return False
        return any(equal(actual, item) for item in expected) == (op == "in")
    if op == "contains_any":
        if type(actual) is not str or not isinstance(expected, list):
            return False
        haystack = normalized(actual)
        return any(type(item) is str and normalized(item) in haystack for item in expected)
    raise ValueError(f"Unknown comparison operator {op}")


def matches(condition, values):
    if "all" in condition:
        return all(matches(child, values) for child in condition["all"])
    if "any" in condition:
        return any(matches(child, values) for child in condition["any"])
    if "not" in condition:
        return not matches(condition["not"], values)
    return compare(values.get(condition["fact"]), condition["op"], condition.get("value"))


def dependencies(condition):
    if "fact" in condition:
        yield condition["fact"]
    elif "not" in condition:
        yield from dependencies(condition["not"])
    else:
        for child in condition.get("all", condition.get("any", [])):
            yield from dependencies(child)


@dataclass
class Evaluation:
    decision: str
    reasons: list[str]
    matched_rules: list[str]
    freeze: bool
    facts: dict


def evaluate(ledger, event, history):
    values = resolve(ledger.program["keys"], event, ledger, history)
    matched = []
    for rule in ledger.program["rules"]:
        if matches(rule["when"], values):
            matched.append(rule)
            if rule["stop"]:
                break
    facts = {key: value for key, value in values.items() if key in REPORTED_FACTS}
    if not matched:
        return Evaluation(ledger.default["decision"], [ledger.default["reason"]], [], False, facts)

    # Organizer-confirmed aggregation (plan section 8): strictest decision; reasons only from rules with that decision.
    outcomes = [rule["then"] for rule in matched]
    decision = max((outcome["decision"] for outcome in outcomes), key=SEVERITY.__getitem__)
    reasons = list(dict.fromkeys(
        outcome["reason"] for outcome in outcomes
        if outcome["decision"] == decision and outcome["reason"] != "NONE"
    ))
    freeze = any(outcome["decision"] == "DECLINE" and outcome["freeze"] for outcome in outcomes)
    return Evaluation(decision, reasons or ["NONE"], [rule["id"] for rule in matched], freeze, facts)
