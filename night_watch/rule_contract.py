"""Validate a rule tree before it becomes part of a session's live program."""


class CompilationError(ValueError):
    pass


DECISIONS = {"APPROVE", "HOLD", "DECLINE"}
SPOKEN_REASONS = {
    "account takeover": "ACCOUNT_TAKEOVER",
    "mule activity": "MULE_ACTIVITY",
    "social engineering scam": "SOCIAL_ENGINEERING_SCAM",
    "card testing": "CARD_TESTING",
    "dormant reactivation": "DORMANT_REACTIVATION",
    "no fraud reason": "NONE",
}
REASONS = frozenset(SPOKEN_REASONS.values())
OPERATORS = {"eq", "neq", "gt", "gte", "lt", "lte", "in", "not_in", "contains_any", "is_missing"}
SCALAR_TYPES = (str, int, bool, type(None))
MAX_GROUP_DEPTH = 5


def validate_condition(node, depth=0):
    if not isinstance(node, dict):
        raise CompilationError("Expected a condition object")
    keys = set(node)
    if len(keys) == 1 and keys <= {"all", "any", "not"}:
        if depth >= MAX_GROUP_DEPTH:
            raise CompilationError("Condition nesting exceeds five groups")
        key, children = next(iter(node.items()))
        if key == "not":
            return {"not": validate_condition(children, depth + 1)}
        if not isinstance(children, list):
            raise CompilationError(f"{key} requires a condition list")
        return {key: [validate_condition(child, depth + 1) for child in children]}

    if keys not in ({"fact", "op"}, {"fact", "op", "value"}):
        raise CompilationError("Expected one group or a comparison leaf")
    fact, op = node["fact"], node["op"]
    if not isinstance(fact, str) or not fact.strip():
        raise CompilationError("A comparison requires a fact name")
    if not isinstance(op, str) or op not in OPERATORS:
        raise CompilationError("Unknown comparison operator")
    if op == "is_missing":
        return {"fact": fact, "op": op, "value": None}
    if "value" not in node:
        raise CompilationError(f"{op} requires an operand")

    value = node["value"]
    if op in {"gt", "gte", "lt", "lte"} and type(value) is not int:
        raise CompilationError(f"{op} requires an integer operand")
    if op in {"eq", "neq"} and type(value) not in SCALAR_TYPES:
        raise CompilationError(f"{op} requires a scalar operand")
    if op in {"in", "not_in", "contains_any"}:
        accepted = (str,) if op == "contains_any" else SCALAR_TYPES
        if not isinstance(value, list) or any(type(item) not in accepted for item in value):
            raise CompilationError(f"{op} has an invalid list operand")
        value = list(value)
    return {"fact": fact, "op": op, "value": value}


def validate_outcome(outcome, *, allow_freeze=False):
    required = {"decision", "reason"}
    if not isinstance(outcome, dict) or not required <= outcome.keys():
        raise CompilationError("Missing decision or reason")
    allowed = required | {"freeze"} if allow_freeze else required
    if outcome.keys() - allowed:
        raise CompilationError("Unexpected outcome field")
    decision, reason = outcome["decision"], outcome["reason"]
    if not isinstance(decision, str) or decision not in DECISIONS:
        raise CompilationError("Unknown decision")
    if not isinstance(reason, str) or reason not in REASONS:
        raise CompilationError("Unknown reason")
    freeze = outcome.get("freeze", False)
    if type(freeze) is not bool or (freeze and decision != "DECLINE"):
        raise CompilationError("Only a decline can freeze an account")
    result = {"decision": decision, "reason": reason}
    if allow_freeze:
        result["freeze"] = freeze
    return result


def validate_rule(tree):
    if not isinstance(tree, dict) or set(tree) != {"when", "then", "stop"}:
        raise CompilationError("Expected a compiled condition, outcome and stop flag")
    if type(tree["stop"]) is not bool:
        raise CompilationError("The stop flag must be boolean")
    return {
        "when": validate_condition(tree["when"]),
        "then": validate_outcome(tree["then"], allow_freeze=True),
        "stop": tree["stop"],
    }
