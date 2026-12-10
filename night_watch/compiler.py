"""Deterministic parser for the first supported set of spoken rule forms."""

import json
import re
from functools import lru_cache

from .evaluator import dependencies
from .rule_contract import SPOKEN_REASONS, CompilationError, validate_outcome, validate_rule


OUTCOME = re.compile(
    r"(?P<decision>approve|hold|decline) it(?: for the analysts)? "
    r"(?:as (?:an? )?|with )(?P<reason>" + "|".join(SPOKEN_REASONS) + r")"
    r"(?P<freeze>(?:,| and) freeze the account)?"
)
STOP_WORDS = r"(don't check any further rules|keep checking the rest)"
STOP = re.compile(r"(?:[,.]?\s+(?:and |once that matches, )?)" + STOP_WORDS + r"[.]?$")
LEADING_STOP = re.compile(r",?\s+(?:and )?" + STOP_WORDS + r"(?=\s+when\s)")
QUOTED = re.compile(r'"(?:[^"\\]|\\.)*"')
NUMBER = r"(?P<number>-?[0-9]+)"
BOUND = r"(?:(?P<before>at_least|no_more_than|more_than|less_than) )?" + NUMBER
SUFFIX = r"(?: (?P<after>or_more|or_less))?"
OPERATORS = {
    "at_least": "gte", "or_more": "gte", "no_more_than": "lte",
    "or_less": "lte", "more_than": "gt", "less_than": "lt", None: "eq",
}
NUMERIC_FACTS = {
    "amount": "event.amount",
    "payment amount": "event.amount",
    "available balance": "account.balance",
    "account age in days": "event.customer.account_age_days",
    "days since the customer was last active": "event.customer.last_active_days",
    "hour in dhaka": "txn.hour",
    "risk score": "unknown.risk_score",
}


def leaf(fact, op, value=None):
    return {"fact": fact, "op": op, "value": value}


def numeric_leaf(fact, match):
    before, after = match.groupdict().get("before"), match.groupdict().get("after")
    if before and after:
        raise CompilationError("Comparison has two boundaries")
    return leaf(fact, OPERATORS[before or after], int(match["number"]))


def window_key(name, minutes):
    key = f"{name}_{minutes}m"
    if name == "failed_logins" and minutes == 25:
        key = "failed_25m"
    if name == "out_count" and minutes == 60:
        key = "out_cnt_60m"
    return f"f.{key}"


def atomic_condition(text, literals):
    if re.fullmatch(
        r"(?:it's|it is) a transfer to a payee (?:they have|this customer has|the customer has) never paid before",
        text,
    ):
        return leaf("counterparty.is_new", "eq", True)

    match = re.fullmatch(
        r"(?:(?:the customer's |their )(?:latest )?sim (?:swap was|was swapped)) "
        + BOUND + r" minutes ago" + SUFFIX, text,
    )
    if match:
        return numeric_leaf("f.mins_since_sim_swap", match)

    match = re.fullmatch(
        r"(?:the customer|this customer|they) (?:has|have) failed to log in "
        + BOUND + SUFFIX + r" times? in the (?P<window>[0-9]+) minutes before (?:this event|this one)",
        text,
    )
    if match:
        return numeric_leaf(window_key("failed_logins", int(match["window"])), match)

    match = re.fullmatch(
        r"(?:the|this|same) account (?:has )?already (?:sent|made) "
        + BOUND + SUFFIX + r" outgoing payments? \(four outgoing types\)"
        r" in the (?P<window>[0-9]+) minutes before (?:this event|this one)",
        text,
    )
    if match:
        return numeric_leaf(window_key("out_count", int(match["window"])), match)

    match = re.fullmatch(
        r"(?:the )?(?P<name>" + "|".join(NUMERIC_FACTS) + r") (?:is|equals) "
        + BOUND + r"(?: taka)?" + SUFFIX, text,
    )
    if match:
        return numeric_leaf(NUMERIC_FACTS[match["name"]], match)

    match = re.fullmatch(r"(?:the )?(?P<name>memo|payee name) is (?:equal to )?(?P<literal>@[0-9]+@)", text)
    if match:
        fact = {"memo": "event.memo", "payee name": "event.counterparty.name"}[match["name"]]
        return leaf(fact, "eq", literals[match["literal"]])

    match = re.fullmatch(r"(?:the )?(?P<name>memo|risk score) is missing or_null", text)
    if match:
        fact = {"memo": "event.memo", "risk score": "unknown.risk_score"}[match["name"]]
        return leaf(fact, "is_missing")
    return None


def condition(text, literals):
    text = text.strip(" ,.")
    if atom := atomic_condition(text, literals):
        return atom
    if text.startswith("it is not the case that "):
        return {"not": condition(text.removeprefix("it is not the case that "), literals)}
    if text == "all of an empty list of conditions are met, which is always true":
        return {"all": []}
    if text.startswith("either "):
        group, separator, following = text.removeprefix("either ").partition(", and ")
        alternatives = group.split(" or ")
        if len(alternatives) == 2:
            node = {"any": [condition(part, literals) for part in alternatives]}
            return {"all": [node, condition(following, literals)]} if separator else node
        raise CompilationError("Unsupported either group")
    if text.startswith("any one of these: "):
        return {"any": [
            condition(part, literals)
            for part in re.split(r",\s*(?:or )?|\s+or\s+", text.removeprefix("any one of these: "))
        ]}

    if text.startswith(("both ", "all of these: ")):
        return condition(re.sub(r"^(?:both |all of these: )", "", text), literals)
    if " either " in text:
        start = text.index(" either ")
        prefix = re.sub(r"(?:,| and)+$", "", text[:start].rstrip())
        return {"all": [condition(prefix, literals), condition(text[start:].strip(), literals)]}
    conjunctions = re.split(r",\s*(?:and )?|\s+and\s+", text)
    if len(conjunctions) > 1:
        return {"all": [condition(part, literals) for part in conjunctions]}
    raise CompilationError("Unsupported condition")


@lru_cache(maxsize=1024)
def compile_text(spoken):
    literals = {}

    def shield(match):
        key = f"@{len(literals)}@"
        try:
            literals[key] = json.loads(match[0])
        except ValueError as exc:
            raise CompilationError("Malformed quoted literal") from exc
        return key

    text = " ".join(QUOTED.sub(shield, spoken).lower().replace("’", "'").split())
    stop = STOP.search(text)
    clause = text[:stop.start()].strip(" ,.") if stop else text
    outcome = OUTCOME.match(clause)
    if outcome:
        condition_start = outcome.end()
        if stop is None:
            stop = LEADING_STOP.match(clause, condition_start)
            if stop is None:
                raise CompilationError("Missing stop instruction")
            condition_start = stop.end()
        prefix = re.match(
            r"\s+when\s+(?:(?:three|four|five|[0-9]+) things(?: come together)?:\s*)?",
            clause[condition_start:],
        )
        if not prefix:
            raise CompilationError("Missing condition after outcome")
        when = clause[condition_start + prefix.end():]
    else:
        if stop is None:
            raise CompilationError("Missing stop instruction")
        outcome = OUTCOME.search(clause)
        if not outcome or not clause.startswith("if ") or outcome.end() != len(clause):
            raise CompilationError("Unsupported outcome")
        when = re.sub(r"(?:,\s*|\s+)(?:then\s+)?$", "", clause[3:outcome.start()])

    when = re.sub(r"\band on top of both of those\s+", "and ", when)
    when = re.sub(
        r"\((?:a )?transfers?, mfs cash-outs?, card payments?(?:,)? (?:or|and) bill payments?\)",
        "(four outgoing types)", when,
    )
    idioms = r"no more than|at least|more than|less than|or more|or less|or null"
    when = re.sub(r"\b(?:" + idioms + r")\b", lambda match: match[0].replace(" ", "_"), when)
    return {
        "when": condition(when, literals),
        "then": {
            "decision": outcome["decision"].upper(),
            "reason": SPOKEN_REASONS[outcome["reason"]],
            "freeze": outcome["freeze"] is not None,
        },
        "stop": stop[1] == "don't check any further rules",
    }


def compile_ruleset(ruleset, *, translate=None):
    translate = compile_text if translate is None else translate
    try:
        enabled = []
        seen = set()
        if not isinstance(ruleset["rules"], list):
            raise CompilationError("Expected a rules list")
        for rule in ruleset["rules"]:
            active = rule["enabled"]
            if type(active) is not bool:
                raise CompilationError("The enabled flag must be boolean")
            if not active:
                continue
            rule_id, priority, text = rule["id"], rule["priority"], rule["text"]
            if not isinstance(rule_id, str) or type(priority) is not int or not isinstance(text, str):
                raise CompilationError("Invalid enabled rule metadata")
            if rule_id in seen:
                raise CompilationError("Duplicate enabled rule ID")
            seen.add(rule_id)
            enabled.append((priority, rule_id, text))
        rules = [
            {"id": rule_id, **validate_rule(translate(text))}
            for _, rule_id, text in sorted(enabled)
        ]
        keys = sorted({key for rule in rules for key in dependencies(rule["when"])})
        return {"rules": rules, "keys": keys}
    except CompilationError:
        raise
    except (KeyError, TypeError, ValueError, RecursionError) as exc:
        raise CompilationError("Malformed or unsupported ruleset") from exc


def ruleset_default(ruleset):
    return validate_outcome(ruleset.get("default"))
