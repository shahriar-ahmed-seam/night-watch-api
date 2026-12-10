"""Deterministic compiler for the desk's spoken rules (Rule Language §1.7).

Pipeline for one rule text:

1. Shield double-quoted literals as ``@N@`` tokens, lower-case the rest.
2. Find the outcome (decision, reason, freeze, stop) anywhere in the text and cut it
   out; exactly one condition fragment must remain.
3. Normalise idioms ("at least" -> ``at_least``) and the four-kinds phrase.
4. Parse the condition with a memoised backtracking parser: groups ("both", "either",
   "all of these", "any one of these", "N things", "it is not the case that"), plain
   ``and`` chains, and leaves bound to keywords through ``vocabulary``.
"""

import json
import re
from functools import lru_cache

from .evaluator import dependencies
from .rule_contract import SPOKEN_REASONS, CompilationError, validate_outcome, validate_rule
from .vocabulary import bind, bind_enum

REASONS = SPOKEN_REASONS
QUOTED = re.compile(r'"(?:[^"\\]|\\.)*"')
CURLY_QUOTED = re.compile(r"“([^”]*)”")
DECISION = re.compile(
    r"\b(approve|hold|decline) (?:it|the (?:payment|transfer|event|transaction|cash[- ]?out|card payment|bill payment))\b"
    r"|\b(approve|hold|decline) (?=(?:for the analysts|as (?:an? )?|with )\b)"
)
REASON = re.compile(r"\b(?:as an?|as|with) (" + "|".join(REASONS) + r")\b")
ANALYSTS = re.compile(r"\b(?:for|to) the analysts\b")
FREEZE = re.compile(r"\bfreeze the account\b")
STOP = re.compile(r"\b(?:don't|do not) check any (?:further|more) rules\b|\bkeep checking the rest\b")

LEADING = re.compile(
    r"^(?:[\s,.;:]+|and\b|then\b|if\b|when\b|whenever\b|once (?:that|it|this) matches\b|"
    r"in that case\b|but only\b|only\b)+"
)
TRAILING = re.compile(
    r"(?:[\s,.;:]+|\band|\bthen|\bonce (?:that|it|this) matches|\bin that case|\bif so)+$"
)

IDIOMS = re.compile(r"\b(?:no more than|at least|more than|less than|or more|or less|or null)\b")
FOUR_PAREN = re.compile(
    r"\((?=[^)]*\btransfers?\b)(?=[^)]*\bcash[- ]?outs?\b)(?=[^)]*\bcard payments?\b)"
    r"(?=[^)]*\bbill payments?\b)[^)]*\)"
)
FOUR_BARE = re.compile(
    r"(?:an? )?transfers?, (?:an? )?(?:mfs )?cash[- ]?outs?, (?:an? )?card payments?,? (?:or|and) "
    r"(?:an? )?bill payments?"
)
BANGLA_DIGITS = str.maketrans("০১২৩৪৫৬৭৮৯", "0123456789")
WORD_NUMBERS = {"two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8}
LIST_INTRO = re.compile(
    r"(?P<kind>all of these|all of the following|each of these|every one of these|all these|"
    r"any one of these|any of these|at least one of these|any one of the following|any of the following|"
    r"(?P<count>[0-9]+|two|three|four|five|six|seven|eight) things(?: (?:come together|all hold|"
    r"are all true|hold|together|are true|happen together))?)(?: conditions)?(?: (?:is|are) (?:true|met))?:? "
)

LIST = r"@[0-9]+@(?:(?:, and |, or |, | and | or )@[0-9]+@)*"
NUMBER = r"-?[0-9]+"
COMPARATORS = {"at_least": "gte", "or_more": "gte", "no_more_than": "lte", "or_less": "lte",
               "more_than": "gt", "less_than": "lt"}
NUMERIC = re.compile(
    r"\b(?P<pre>at_least|no_more_than|more_than|less_than) (?P<a>" + NUMBER + r")(?: taka)?\b|"
    r"(?<![\w-])(?P<b>" + NUMBER + r")(?P<unit>(?: taka| minutes(?: ago)?)?) (?P<post>or_more|or_less)\b"
)
RESIDUAL = re.compile(r"\b(?:at_least|no_more_than|more_than|less_than|or_more|or_less)\b")
FILTERS = re.compile(
    r"\b(?:whose (?:payment )?amount is |of |for |worth )"
    r"(?:at_least [0-9]+|[0-9]+ (?:taka )?or_more|no_more_than [0-9]+|at most [0-9]+|[0-9]+ (?:taka )?or_less)"
    r"(?: taka)?\b"
)
CONNECTIVE = re.compile(r"\band\b|\bor\b|,|\beither\b|\bboth\b|;")
BOOLEAN_FACTS = {"counterparty.is_new", "txn.geo_is_home", "counterparty.confirmed_fraud", "event.success"}
TYPE_VALUES = {
    "login": "LOGIN", "device change": "DEVICE_CHANGE", "sim swap": "SIM_SWAP",
    "password reset": "PASSWORD_RESET", "beneficiary add": "BENEFICIARY_ADD", "transfer": "TRANSFER",
    "mfs cash-out": "MFS_CASHOUT", "mfs cashout": "MFS_CASHOUT", "mfs cash out": "MFS_CASHOUT",
    "card payment": "CARD_TXN", "bill payment": "BILL_PAY", "salary credit": "SALARY_CREDIT",
    "incoming remittance": "REMITTANCE_IN", "analyst verdict": "ANALYST_VERDICT",
}
ENUM_VALUES = {
    "npsb": "NPSB", "beftn": "BEFTN", "rtgs": "RTGS", "internal": "INTERNAL",
    "online": "ONLINE", "pos": "POS", "point of sale": "POS", "fraud": "FRAUD", "legit": "LEGIT",
    "student": "STUDENT", "salaried": "SALARIED", "business": "BUSINESS", "elderly": "ELDERLY",
    "expat family": "EXPAT_FAMILY", "general": "GENERAL",
    "18-25": "18-25", "26-35": "26-35", "36-45": "36-45", "46-59": "46-59", "60+": "60+",
    "aged 60 or_more": "60+",
}


def leaf(fact, op, value=None):
    return {"fact": fact, "op": op, "value": value}


# --------------------------------------------------------------------- outcome ----

def split_outcome(text):
    decisions = list(DECISION.finditer(text))
    reasons = list(REASON.finditer(text))
    stops = list(STOP.finditer(text))
    if len(decisions) != 1 or len(reasons) != 1 or len(stops) != 1:
        raise CompilationError("Outcome must name one decision, one reason and one stop phrase")
    freeze = bool(FREEZE.search(text))
    spans = [decisions[0].span(), reasons[0].span(), stops[0].span()]
    spans += [m.span() for m in FREEZE.finditer(text)] + [m.span() for m in ANALYSTS.finditer(text)]
    marked = list(text)
    for start, end in spans:
        for index in range(start, end):
            marked[index] = "\0"
    fragments = [clean(part) for part in re.split("\0+", "".join(marked))]
    fragments = [part for part in fragments if part]
    if len(fragments) != 1:
        raise CompilationError("Could not isolate one condition from the outcome")
    decision_word = (decisions[0][1] or decisions[0][2]).upper()
    outcome = {
        "decision": decision_word,
        "reason": REASONS[reasons[0][1]],
        "freeze": freeze,
    }
    return fragments[0], outcome, stops[0][0] != "keep checking the rest"


def clean(fragment):
    previous = None
    while previous != fragment:
        previous = fragment
        fragment = LEADING.sub("", fragment)
        fragment = TRAILING.sub("", fragment)
        fragment = fragment.strip()
    return fragment


def normalise(condition):
    condition = FOUR_PAREN.sub("(four outgoing types)", condition)
    condition = FOUR_BARE.sub("outgoing payments (four outgoing types)", condition)
    condition = re.sub(r"\b(?:and )?on top of (?:both of )?(?:those|that|these)\b,?", "and", condition)
    condition = re.sub(r"\band and\b", "and", condition)
    condition = IDIOMS.sub(lambda match: match[0].replace(" ", "_"), condition)
    condition = re.sub(r"\bis missing or_null\b", "is missing_or_null", condition)
    return " ".join(condition.split())


# ------------------------------------------------------------------- parsing ----

class Parser:
    def __init__(self, literals):
        self.literals = literals
        self.memo = {}

    def parse(self, text, chain=True):
        text = text.strip(" ,.;:")
        key = (text, chain)
        if key not in self.memo:
            self.memo[key] = None  # Guards against pathological recursion on the same text.
            self.memo[key] = self._parse(text, chain)
        return self.memo[key]

    def _parse(self, text, chain):
        if not text:
            return None
        # A spoken list ("any one of these: a, b, or c") runs to the end of its text.
        if LIST_INTRO.match(text):
            group = self.group(text)
            if group is not None:
                return group
        # A single list-operator leaf ("is one of these: elderly, business") must not be
        # split on commas into an "all" chain.
        if chain and re.search(r"\b(?:is|are|was) (?:one|none) of\b|\bcontains? any of\b", text):
            found = self.leaf(text, allow_unknown=False)
            if found is not None and found.get("op") in {"in", "not_in", "contains_any"}:
                return found
        # A chain of complete conditions wins over one long leaf, so a subject phrase can
        # never swallow a following "and ..." clause.
        if chain:
            items = self.sequence(text, (", and ", " and ", ", ", "; ", ". "), minimum=2)
            if items is not None:
                return {"all": items}
        group = self.group(text)
        if group is not None:
            return group
        found = self.leaf(text, allow_unknown=False)
        if found is not None:
            return found
        return self.leaf(text, allow_unknown=True)

    def group(self, text):
        if text in {"all of an empty list of conditions are met, which is always true",
                    "all of an empty list of conditions is met, which is always true"}:
            return {"all": []}
        if re.fullmatch(r"(?:any one|any|either one) of an empty list of conditions (?:is|are) met, "
                        r"which is never true", text):
            return {"any": []}

        if text.startswith("it is not the case that "):
            inner = self.parse(text[len("it is not the case that "):], chain=False)
            if inner is not None:
                return {"not": inner}

        if text.startswith("both "):
            pair = self.split_pair(text[5:], " and ")
            if pair is not None:
                return {"all": pair}
        if text.startswith("either "):
            pair = self.split_pair(text[7:], " or ")
            if pair is not None:
                return {"any": pair}

        match = LIST_INTRO.match(text)
        if match:
            body = text[match.end():]
            anyof = match["kind"].startswith(("any", "at least one"))
            separators = (", or ", " or ", ", ") if anyof else (", and ", " and ", ", ", "; ")
            items = self.sequence(body, separators, minimum=1)
            if items is None:
                return None
            if match["count"]:
                count = WORD_NUMBERS.get(match["count"]) or int(match["count"])
                if len(items) != count:
                    items = self.sequence(body, separators, minimum=count, exact=count)
                    if items is None:
                        return None
            return {"any" if anyof else "all": items}
        return None

    def split_pair(self, text, separator):
        for match in re.finditer(re.escape(separator), text):
            left = self.parse(text[:match.start()], chain=False)
            if left is None:
                continue
            right = self.parse(text[match.end():], chain=False)
            if right is not None:
                return [left, right]
        return None

    def sequence(self, text, separators, minimum, exact=None):
        """Split ``text`` into units on the separators, left to right, with backtracking."""
        pattern = re.compile("|".join(re.escape(sep) for sep in separators))
        cuts = [(m.start(), m.end()) for m in pattern.finditer(text)]

        @lru_cache(maxsize=None)
        def solve(start):
            rest = text[start:]
            results = []
            whole = self.parse(rest, chain=False)
            if whole is not None:
                results.append([whole])
            for begin, end in cuts:
                if begin <= start:
                    continue
                head = self.parse(text[start:begin], chain=False)
                if head is None:
                    continue
                for tail in solve(end):
                    results.append([head, *tail])
                    break
            return results

        for items in solve(0):
            if len(items) >= minimum and (exact is None or len(items) == exact):
                return items
        return None

    # ------------------------------------------------------------- leaves ----

    def value(self, text):
        text = text.strip(" ,.")
        if re.fullmatch(r"@[0-9]+@", text):
            return True, self.literals[text]
        match = re.fullmatch(r"the string (@[0-9]+@)", text)
        if match:
            return True, str(self.literals[match[1]])
        match = re.fullmatch(r"the (?:number|integer) (" + NUMBER + r")", text)
        if match:
            return True, int(match[1])
        if text in {"true", "false"}:
            return True, text == "true"
        if text == "null":
            return True, None
        match = re.fullmatch(r"(" + NUMBER + r")(?: taka| minutes)?", text)
        if match:
            return True, int(match[1])
        word = re.sub(r"^(?:an?|the) ", "", text)
        if word in TYPE_VALUES:
            return True, TYPE_VALUES[word]
        if text in ENUM_VALUES:
            return True, ENUM_VALUES[text]
        return False, None

    def values(self, text):
        text = text.strip(" ,.")
        if not re.fullmatch(LIST, text):
            return None
        return [self.literals[token] for token in re.findall(r"@[0-9]+@", text)]

    def in_values(self, text):
        text = text.strip(" ,.")
        if not text:
            return None
        parts = re.split(r",\s*(?:and|or)\s+|,\s*|\s+(?:and|or)\s+", text)
        result = []
        for part in parts:
            ok, item = self.value(part)
            if not ok:
                return None
            result.append(item)
        return result

    def subject(self, text):
        text = text.strip(" ,.")
        text = re.sub(r"\s+(?:is|was|are|were|equals|is equal to|has been|of|for|by|to be)$", "", text)
        return text.strip(" ,.")

    def bound(self, subject, allow_unknown):
        """Keyword for a subject phrase; unknown only when allowed and the phrase is atomic."""
        if not subject or "@" in subject or "\0" in subject:
            return None
        if RESIDUAL.search(FILTERS.sub(" ", subject)):
            return None
        fact = bind(subject)
        if fact.startswith("unknown."):
            atomic = not CONNECTIVE.search(subject.replace("(four outgoing types)", ""))
            if not (allow_unknown and atomic):
                return None
        return fact

    def leaf(self, text, allow_unknown):
        candidates = list(self.leaf_candidates(text))
        for kind, subject, op, value in candidates:
            if kind == "enum":
                return leaf(value[0], op, value[1])
            if kind == "type":
                return leaf("event.type", op, value)
            if kind == "bool":
                return leaf(subject, op, value)
            fact = self.bound(subject, allow_unknown=False)
            if fact is not None:
                return leaf(fact, op, value)
        if allow_unknown:
            for kind, subject, op, value in candidates:
                if kind != "compare":
                    continue
                fact = self.bound(subject, allow_unknown=True)
                if fact is not None:
                    return leaf(fact, op, value)
        return None

    def leaf_candidates(self, text):
        # Plain-word enums: "the customer is elderly", "sent by RTGS", "aged 60 or more".
        enum = bind_enum(text)
        if enum is not None:
            yield "enum", None, "eq", enum
        # "it is a card payment": the event type.
        match = re.fullmatch(r"(?:it is|it's|this is|the event is|this event is|the payment is) an? (.+)", text)
        if match and match[1] in TYPE_VALUES:
            yield "type", None, "eq", TYPE_VALUES[match[1]]

        match = re.fullmatch(r"(?P<s>.+?) (?:is|are|was) missing_or_null", text)
        if match:
            yield "compare", self.subject(match["s"]), "is_missing", None

        match = re.fullmatch(
            r"(?P<s>.+?) contains? any of (?:these|the following|these words|these values)"
            r"(?:,? ignoring case)?:? (?P<v>" + LIST + r")", text)
        if match:
            yield "compare", self.subject(match["s"]), "contains_any", self.values(match["v"])
        if re.search(r"contains? any of an empty list", text):
            match = re.fullmatch(r"(?P<s>.+?) contains? any of an empty list.*", text)
            if match:
                yield "compare", self.subject(match["s"]), "contains_any", []

        match = re.fullmatch(r"(?P<s>.+?) (?:is|are|was) (?P<neg>none|one) of an empty list of values.*", text)
        if match:
            yield "compare", self.subject(match["s"]), "not_in" if match["neg"] == "none" else "in", []
        match = re.fullmatch(
            r"(?P<s>.+?) (?:is|are|was) (?P<neg>none|one) of "
            r"(?:(?:these|the following|these values|the values)(?: values)?:?\s+)?(?P<v>.+)", text)
        if match:
            items = self.in_values(match["v"])
            if items is not None:
                yield "compare", self.subject(match["s"]), "not_in" if match["neg"] == "none" else "in", items

        for match in NUMERIC.finditer(text):
            number = int(match["a"] if match["a"] is not None else match["b"])
            op = COMPARATORS[match["pre"] or match["post"]]
            unit = (match["unit"] or "").strip()
            keep = " minutes ago " if unit == "minutes ago" else (" minutes " if unit == "minutes" else " ")
            remainder = text[:match.start()] + keep + text[match.end():]
            subject = " ".join(remainder.split())
            subject = re.sub(r"\s+(?:taka)\b", "", subject)
            yield "compare", self.subject(subject), op, number

        for match in re.finditer(r"\b(?P<verb>is not equal to|is something other than|does not equal|"
                                 r"is not exactly|was not exactly|"
                                 r"is equal to|is exactly|was exactly|equals|is|was|are)\b ", text):
            ok, value = self.value(text[match.end():])
            if not ok:
                continue
            negative = match["verb"] in {
                "is not equal to", "is something other than", "does not equal",
                "is not exactly", "was not exactly",
            }
            yield "compare", self.subject(text[:match.start()]), "neq" if negative else "eq", value

        # A bare boolean statement: "it's a transfer to a payee they have never paid before".
        fact = bind(text)
        if fact in BOOLEAN_FACTS:
            yield "bool", fact, "eq", True


# --------------------------------------------------------------------- entry ----

@lru_cache(maxsize=1024)
def compile_text(spoken):
    literals = {}

    def shield_json(match):
        key = f"@{len(literals)}@"
        try:
            literals[key] = json.loads(match[0])
        except ValueError as exc:
            raise CompilationError("Malformed quoted literal") from exc
        return key

    def shield_curly(match):
        key = f"@{len(literals)}@"
        literals[key] = match[1]
        return key

    text = QUOTED.sub(shield_json, spoken)
    text = CURLY_QUOTED.sub(shield_curly, text)
    text = text.lower().replace("’", "'").replace("‘", "'")
    # Outside quotes only (literals are already shielded): Bangla digits and units.
    text = text.translate(BANGLA_DIGITS)
    text = re.sub(r"(?<=[0-9]) ?(?:টাকা|tk\.?)(?=\W|$)", " taka", text)
    text = re.sub(r"(?<=[0-9]) ?মিনিট(?=\W|$)", " minutes", text)
    text = " ".join(text.split())
    condition, outcome, stop = split_outcome(text)
    tree = Parser(literals).parse(normalise(condition))
    if tree is None:
        raise CompilationError("Unsupported condition")
    return {"when": flatten(tree), "then": outcome, "stop": stop}


def flatten(node):
    """Merge directly nested groups of the same kind; meaning is unchanged, depth shrinks."""
    if "not" in node:
        return {"not": flatten(node["not"])}
    for kind in ("all", "any"):
        if kind in node:
            children = []
            for child in map(flatten, node[kind]):
                children.extend(child[kind] if kind in child else [child])
            return {kind: children}
    return node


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
    except Exception as exc:  # Any parser defect must become a 422, never a failed night.
        raise CompilationError("Malformed or unsupported ruleset") from exc


def ruleset_default(ruleset):
    return validate_outcome(ruleset.get("default"))
