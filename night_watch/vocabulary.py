"""Spoken-phrase vocabulary: binds the desk's descriptions to keyword-table keys.

Input is a *subject phrase* after the compiler's pre-processing (lower case, single
spaces, quoted literals as ``@N@``, idioms with underscores, the four-kinds
parenthetical as ``(four outgoing types)``) with the comparison and its value
already removed. ``bind`` returns a keyword, or ``unknown.<name>`` when the phrase
names something the table does not define. History features are found by
signature, so a window or inclusion that does not exist never rounds to a real key.
"""

import re

from .facts import FEATURES

OUTGOING = frozenset({"TRANSFER", "MFS_CASHOUT", "CARD_TXN", "BILL_PAY"})

# Filter labels for the features whose definition has one (Rule Language §2).
FILTERS = {
    "dev_big_60m": "amount_gte_10000",
    "dev_fail_30m": "failed",
    "failed_25m": "failed",
    "failed_logins_20m": "failed",
    "failed_logins_30m": "failed",
    "failed_logins_45m": "failed",
    "failed_logins_60m": "failed",
    "mins_since_fail": "failed",
    "mins_since_login": "succeeded",
    "out_new_sum_90m": "new_payee",
    "small_card_10m": "amount_lte_100",
}
AGGREGATES = {"count": "count", "distinct": "distinct", "sum": "sum", "max": "max",
              "latest": "latest", "elapsed": "elapsed"}


def signature(name, feature):
    measured = feature.field if feature.kind in {"distinct", "latest"} else None
    return (
        feature.kind, measured, frozenset(feature.types), feature.key,
        feature.minutes, feature.include_current, FILTERS.get(name),
    )


SIGNATURES = {signature(name, feature): f"f.{name}" for name, feature in FEATURES.items()}
assert len(SIGNATURES) == len(FEATURES) == 49, "feature signatures must be unique"

# --- event types -----------------------------------------------------------------
TYPE_WORDS = [
    (r"\(four outgoing types\)|outgoing payments?", OUTGOING),
    (r"\bmfs cash[- ]?outs?\b|\bcash[- ]?outs?\b|\bcashed out\b", {"MFS_CASHOUT"}),
    (r"\bcard payments?\b|\bcard transactions?\b|\bcard (?:has been |was )?used\b|"
     r"\bcharges? on (?:the|this|that) card\b|\bpaid with (?:the|this|that) card\b", {"CARD_TXN"}),
    (r"\bbill payments?\b|\bbills? paid\b|\bpaid (?:a |any )?bills?\b", {"BILL_PAY"}),
    (r"\btransfers?\b|\btransferred\b|\bsent money\b", {"TRANSFER"}),
    (r"\blog(?:ged)? in\b|\blogins?\b|\blog-ins?\b|\bsign(?:ed)? in\b", {"LOGIN"}),
    (r"\bsim (?:card )?(?:swaps?|was swapped|was replaced)\b|\bswapped (?:their |the )?sim\b",
     {"SIM_SWAP"}),
    (r"\bdevice changes?\b|\bchanged (?:their |the |to a new )?device\b|"
     r"\bmoved (?:the|their) account to a new device\b|\bswitched devices?\b", {"DEVICE_CHANGE"}),
    (r"\bpassword resets?\b|\bpassword was reset\b|\breset (?:their |the )?password\b",
     {"PASSWORD_RESET"}),
    (r"\bbeneficiar(?:y|ies)\b|\bsaved (?:the |this )?payee\b|\badded (?:the |this )?payee\b",
     {"BENEFICIARY_ADD"}),
]

# Keys, most specific first: a payee account outranks "account".
KEY_WORDS = [
    ("counterparty.account_id",
     r"\b(?:same|this|that|the) payee(?: account)?\b|\bpayee account\b|\bto (?:the same|that|this) account\b|"
     r"\breceiving account\b|\bsent to (?:the same|that|this) payee\b"),
    ("card_id", r"\b(?:same|this|that|the) card\b"),
    ("device_id", r"\b(?:same|this|that|the) device\b|\bon one device\b"),
    ("account_id", r"\b(?:same|this|that|the|their|customer's) account\b|\bfrom the account\b"),
    ("customer.id", r"\b(?:same|this|that|the) customer\b|\bcustomer's\b|\b(?:they|their|them)\b"),
]

DISTINCT_FIELDS = [
    ("agent_id", r"\bagents?\b"),
    ("customer.id", r"\bcustomers?\b|\bpeople\b|\bpersons?\b|\busers?\b"),
    ("device_id", r"\bdevices?\b"),
    ("account_id", r"\baccounts?\b|\bsenders?\b|\bpayers?\b"),
]

THIS = r"(?:this|the current|the present) (?:one|event|payment|transfer|cash[- ]?out|card payment|bill payment)"
EXCLUDED = re.compile(
    r"\b(?:not (?:counting|including)|excluding|without|apart from|other than|except(?: for)?) " + THIS + r"\b|"
    r"\b" + THIS + r" (?:is not|isn't|does not|doesn't|not) (?:included|counted|count)\b"
)
CURRENT = re.compile(
    r"\b(?:including|counting|plus|with|along with|together with) " + THIS + r"\b|"
    r"\b" + THIS + r" (?:is |being )?(?:included|counted)\b|"
    r"\b" + THIS + r" (?:also |too )?(?:counts?|counting)\b|"
    r"\b" + THIS + r" (?:as well|too)\b"
)
WINDOW = re.compile(r"\b(?:in|during|over) the (?:last |past )?(-?[0-9]+) minutes\b|"
                    r"\b(-?[0-9]+) minutes before\b")
ELAPSED = re.compile(r"\bminutes ago\b|\bminutes (?:since|have passed|passed)\b|\bminutes after\b|"
                     r"\bwhole minutes\b|\bhow (?:many minutes|long) ago\b")
DISTINCT = re.compile(r"\bdifferent\b|\bdistinct\b|\bunique\b")
SUM = re.compile(r"\btotal\b|\bsum\b|\bcombined\b|\badd(?:ed)? up\b|\baltogether\b")
MAX = re.compile(r"\blargest\b|\bbiggest\b|\bhighest\b|\bmaximum\b|\blargest single\b")
LATEST_FIELDS = [
    ("memo", r"\bmemo\b|\bnote\b"),
    ("method", r"\bmethod\b|\bhow (?:the|their) password was reset\b|\breset method\b"),
    ("new_device_id", r"\bnew device\b|\bdevice (?:they|the customer) (?:moved|changed|switched) to\b"),
]
FAILED = re.compile(r"\bfail(?:ed|ure|ures)?\b|\bunsuccessful\b|\bdid not (?:work|succeed)\b")
SUCCEEDED = re.compile(r"\bsuccessful(?:ly)?\b|\bsucceeded\b|\bworked\b")
NEW_PAYEE = re.compile(r"\bnever (?:paid|sent (?:money )?to) before\b|\bnew payees?\b|"
                       r"\bpayees? (?:they|the customer|this customer) (?:had|has|have) never paid\b|"
                       r"\bfirst[- ]time payees?\b|\bfirst[- ]seen(?: date)? is missing_or_null\b")
BIG = re.compile(
    r"\b(?:whose (?:payment )?amount is |with (?:an? )?amount (?:of )?|of |for |worth )?"
    r"(?:at_least 10000|10000 (?:taka )?or_more)(?: taka)?\b"
)
SMALL = re.compile(
    r"\b(?:whose (?:payment )?amount is |with (?:an? )?amount (?:of )?|of |for |worth )?"
    r"(?:no_more_than 100|at most 100|100 (?:taka )?or_less)(?: taka)?\b"
)


def event_types(text):
    text = re.sub(r"\(four outgoing types\)", " outgoing payments ", text)
    found = set()
    for pattern, kinds in TYPE_WORDS:
        if re.search(pattern, text):
            found |= set(kinds)
            if kinds is OUTGOING:
                # The four kinds are always spoken together; their own words are part of it.
                text = re.sub(pattern, " ", text)
    return frozenset(found)


def first_key(text):
    for key, pattern in KEY_WORDS:
        if re.search(pattern, text):
            return key
    return None


def feature_attributes(text):
    """Return (signature, reason) for a history-feature phrase, or (None, reason)."""
    filter_label = None
    if BIG.search(text):
        filter_label, text = "amount_gte_10000", BIG.sub(" ", text)
    elif SMALL.search(text):
        filter_label, text = "amount_lte_100", SMALL.sub(" ", text)
    types = event_types(text)
    if not types:
        return None, "no event type"
    if filter_label is None and NEW_PAYEE.search(text) and types == {"TRANSFER"}:
        filter_label = "new_payee"
    if filter_label is None and types == {"LOGIN"}:
        if FAILED.search(text):
            filter_label = "failed"
        elif SUCCEEDED.search(text):
            filter_label = "succeeded"

    window_match = WINDOW.search(text)
    window = None
    if window_match:
        window = int(window_match[1] or window_match[2])

    measured = None
    if ELAPSED.search(text) and window is None:
        kind = "elapsed"
    elif DISTINCT.search(text):
        kind = "distinct"
        for field, pattern in DISTINCT_FIELDS:
            # Strip the grouping phrase so "same account" does not read as "accounts".
            stripped = re.sub(r"\b(?:same|this|that|the) (?:payee )?(?:account|device|card|customer)\b",
                              " ", text)
            if re.search(pattern, stripped):
                measured = field
                break
    elif SUM.search(text):
        kind = "sum"
    elif MAX.search(text):
        kind = "max"
    elif window is None and re.search(r"\b(?:latest|last|most recent|previous)\b", text):
        kind = "latest"
        for field, pattern in LATEST_FIELDS:
            if re.search(pattern, text):
                measured = field
                break
    else:
        kind = "count"

    key = first_key(text)
    if kind == "distinct" and measured == "account_id" and "TRANSFER" in types and key == "account_id":
        key = "counterparty.account_id"
    include = bool(CURRENT.search(EXCLUDED.sub(" ", text)))
    return (kind, measured, types, key, window, include, filter_label), None


# --- event fields and built-ins ----------------------------------------------------
# Patterns use re.fullmatch on the subject phrase, after leading "the"/"whether" is removed.
DIRECT = [
    ("event.amount", r"(?:payment |transfer |transaction |cash[- ]?out |bill |card payment )?amount"
                     r"(?: of (?:this|the) (?:payment|transfer|event|one|transaction))?|"
                     r"amount (?:being )?(?:sent|paid|taken out|withdrawn)"),
    ("event.account_id", r"(?:customer's )?(?:own |source )?account id|"
                         r"(?:customer's )?own account(?: at the bank)?"),
    ("account.balance", r"(?:available |account |current )?balance(?: of the account)?"
                        r"(?: (?:just )?before (?:this|the) (?:one|event|payment))?|"
                        r"(?:amount )?(?:what )?the customer could still spend(?: from the account)?"
                        r"(?: (?:just )?before (?:this|the) (?:one|event|payment))?"),
    ("txn.hour", r"hour(?: of the day)?(?: (?:in|on a clock in|that a clock in|a clock in) dhaka(?: showed)?)?"
                 r"(?: when (?:it|the event|the payment) happened)?|"
                 r"dhaka (?:clock )?hour(?: of the event)?|hour on a dhaka clock"),
    ("txn.geo_is_home", r"(?:event|payment|transfer|cash[- ]?out)?\s?(?:was )?made in the customer's home "
                        r"(?:city|district|city or district)|"
                        r"place (?:of (?:the|this) (?:event|payment) )?is (?:exactly )?the customer's home "
                        r"(?:city|district|city or district)|it happened in the customer's home (?:city|district)|"
                        r"geo is (?:exactly )?customer(?:'s)? home geo"),
    ("txn.amount_pct_of_monthly_avg",
     r"amount as a percentage of (?:the customer's )?(?:average monthly outgoing|monthly average)"
     r"(?: amount)?|percentage of (?:the customer's )?average monthly outgoing(?: amount)? "
     r"(?:that|which) (?:this|the) amount (?:is|represents)"),
    ("counterparty.is_new", r"payee is new|(?:the )?payee is one (?:they|the customer|this customer) "
                            r"(?:have|has|had) never paid(?: before)?|"
                            r"(?:(?:this |it |the event )?is |it's |this is |it is )?a (?:transfer|payment) to "
                            r"(?:a|the) (?:new )?payee (?:that |whom |who )?(?:they|the customer|this customer) "
                            r"(?:have|has|had) never (?:paid|sent (?:money )?to)(?: before)?|"
                            r"(?:(?:this |it )?is |it's |this is |it is )?a (?:transfer|payment) to a new payee"),
    ("counterparty.first_seen_days",
     r"(?:how many |number of )?days (?:ago|since)(?:,? counted on a calendar in dhaka,?)? "
     r"(?:the customer|they|this customer) first paid (?:this|the) payee"),
    ("counterparty.confirmed_fraud",
     r"payee (?:has been|is|was) confirmed (?:as )?(?:a )?fraudster(?: by the (?:bank's )?analysts)?|"
     r"(?:bank's )?analysts have confirmed (?:this|the) payee as a fraudster"),
    ("counterparty.mins_since_beneficiary_add",
     r"(?:number of )?(?:full |whole )?minutes (?:since|after) (?:the customer|they|this customer) "
     r"(?:last |most recently )?(?:added|saved) (?:this|the|that) payee as a beneficiary|"
     r"(?:full |whole )?minutes that (?:had )?passed(?:,? when this event happened,?)? since "
     r"(?:the customer|they|this customer) (?:last |most recently )?(?:added|saved) (?:this|the|that) payee as a beneficiary|"
     r"(?:the customer|they|this customer|customer) (?:last |most recently )?(?:added|saved) (?:this|the|that) "
     r"payee as a beneficiary(?: (?:full |whole )?minutes ago)?|"
     r"(?:this|the|that) payee was (?:last )?(?:added|saved) as a beneficiary(?: by (?:the|this) customer)?"
     r"(?: (?:full |whole )?minutes ago)?"),
    ("event.customer.segment", r"customer(?:'s)? segment|segment of the customer"),
    ("event.customer.age_band", r"customer(?:'s)? age band|age band(?: of the customer)?"),
    ("event.customer.account_age_days",
     r"(?:number of )?days since the (?:customer's )?account was opened|account age(?: in days)?"),
    ("event.customer.last_active_days",
     r"(?:number of )?days since the customer was last active(?: before tonight)?"),
    ("event.customer.avg_monthly_out",
     r"(?:customer's )?average monthly outgoing(?: amount)?(?: in taka)?"),
    ("event.customer.home_geo", r"customer's (?:usual|home) (?:city|district|city or district)"),
    ("event.customer.id", r"customer(?: id)?"),
    ("event.geo", r"(?:city or district|city|district|place|location) (?:where )?(?:the|this) (?:event|payment|transfer|"
                  r"cash[- ]?out|login) (?:was made|happened)(?: from)?|event's (?:city|location)"),
    ("event.device_id", r"device(?: used)?(?: id)?"),
    ("event.rail", r"(?:transfer )?rail"),
    ("event.memo", r"(?:customer's )?memo|note the customer wrote"),
    ("event.counterparty.account_id", r"payee(?:'s)? account(?: id)?"),
    ("event.counterparty.bank", r"payee(?:'s)? bank"),
    ("event.counterparty.name", r"payee(?:'s)? name"),
    ("event.counterparty.first_seen",
     r"date (?:this |the )?customer first paid (?:this |the )?payee|payee(?:'s)? first[- ]seen(?: date)?"),
    ("event.agent_id", r"(?:mfs )?agent(?: id)?(?: who paid the cash[- ]?out)?"),
    ("event.card_id", r"card(?: id)?(?: used)?"),
    ("event.merchant.id", r"merchant(?: id)?"),
    ("event.merchant.category", r"merchant(?:'s)? category|category of the merchant|what the merchant sells"),
    ("event.merchant.country", r"merchant(?:'s)? country|country of the merchant"),
    ("event.entry_mode", r"(?:card )?entry mode|how the card was used"),
    ("event.biller_category", r"biller(?:'s)? category|(?:what )?(?:kind|type|category) of bill"),
    ("event.source", r"(?:salary )?source|who paid the salary|salary payer"),
    ("event.source_country", r"(?:remittance )?source country|country the remittance came from"),
    ("event.success", r"login (?:worked|succeeded|success)|whether the login (?:worked|succeeded)"),
    ("event.old_device_id", r"(?:old |previous )?device(?: id)? before the change|old device(?: id)?"),
    ("event.new_device_id", r"(?:new )?device(?: id)? after the change|new device id"),
    ("event.method", r"(?:password )?reset method|how the password was reset"),
    ("event.beneficiary.account_id", r"(?:saved )?beneficiary(?:'s)? account(?: id)?"),
    ("event.beneficiary.bank", r"beneficiary(?:'s)? bank"),
    ("event.beneficiary.name", r"beneficiary(?:'s)? name"),
    ("event.verdict", r"(?:analysts'? )?verdict"),
    ("event.ref_seq", r"(?:referenced|earlier) event(?:'s)? (?:seq|sequence number)"),
    ("event.type", r"(?:event )?type(?: of (?:the|this) event)?|kind of event"),
]
DIRECT_COMPILED = [(key, re.compile(pattern)) for key, pattern in DIRECT]

# Plain words for published enum values: (pattern, fact, value).
ENUM_WORDS = [
    (r"(?:it is |it's |this is )?(?:the )?(?:customer is (?:in the )?|customers? (?:who are |that are )?)?(?:an? )?elderly(?: customers?| segment)?",
     "event.customer.segment", "ELDERLY"),
    (r"(?:it is |it's |this is )?(?:the )?(?:customer is (?:in the )?|customers? (?:who are |that are )?)?(?:a )?students?(?: customers?| segment)?",
     "event.customer.segment", "STUDENT"),
    (r"(?:it is |it's |this is )?(?:the )?(?:customer is (?:in the )?|customers? (?:who are |that are )?)?salaried(?: customers?| segment)?",
     "event.customer.segment", "SALARIED"),
    (r"(?:it is |it's |this is )?(?:the )?(?:customer is (?:in the )?|customers? (?:who are |that are )?)?(?:a )?business(?: customers?| segment)?",
     "event.customer.segment", "BUSINESS"),
    (r"(?:it is |it's |this is )?(?:the )?(?:customer is (?:in the )?|customers? (?:who are |that are )?)?(?:an? )?expat famil(?:y|ies)(?: customers?| segment)?",
     "event.customer.segment", "EXPAT_FAMILY"),
    (r"(?:it is |it's |this is )?(?:the )?(?:customer is (?:in the )?|customers? (?:who are |that are )?)?general(?: customers?| segment)?",
     "event.customer.segment", "GENERAL"),
    (r"(?:the customer is )?aged 60 or_more", "event.customer.age_band", "60+"),
    (r"(?:the customer is )?aged (18-25|26-35|36-45|46-59)", "event.customer.age_band", None),
    (r"(?:it was |it's |it is |it |the (?:transfer|payment|money) (?:was |is )?|this transfer (?:was |is )?)?"
     r"(?:sent|made|paid|going) (?:by|over|via|on|through|using) (?:the )?(npsb|beftn|rtgs|internal)(?: rail)?",
     "event.rail", None),
    (r"(?:the card was used |it was |it's |it is |the card payment (?:was |is )?)?(?:made )?online",
     "event.entry_mode", "ONLINE"),
    (r"(?:the card was used |it was |it's |it is |the card payment (?:was |is )?)?(?:made )?(?:at (?:a|the) )?"
     r"(?:point of sale|pos)", "event.entry_mode", "POS"),
]


def undefined_window_name(attributes):
    """Name a known feature family read over a window the table does not define.

    "outgoing payments in the 17 minutes before" becomes ``f.out_count_17m``: the
    family whose other attributes match, with the most defined windows. The name is
    still undefined, so it evaluates as missing and is never reported.
    """
    kind, measured, types, key, window, include, filter_label = attributes
    if window is None:
        return None
    families = {}
    for (k, m, t, g, w, i, f), name in SIGNATURES.items():
        if (k, m, t, g, i, f) == (kind, measured, types, key, include, filter_label) and w is not None:
            stem = re.sub(r"_[0-9]+m(?=$|_)", "_{N}m", name)
            families[stem] = families.get(stem, 0) + 1
    if not families:
        return None
    stem = max(sorted(families), key=families.get)
    return stem.replace("{N}", str(window))


def strip_subject(text):
    text = text.strip(" ,.")
    return re.sub(r"^(?:whether |the |its |this |it's )+", "", text)


def bind(subject):
    """Map a subject phrase to a keyword, or to ``unknown.<name>``."""
    text = strip_subject(subject)
    for key, pattern in DIRECT_COMPILED:
        if pattern.fullmatch(text):
            return key
    # Features keep the determiners: "the card", "this account" name the grouping key.
    attributes, _ = feature_attributes(subject.strip(" ,."))
    if attributes is not None:
        key = SIGNATURES.get(attributes)
        if key is not None:
            return key
        family = undefined_window_name(attributes)
        if family is not None:
            return family
    name = re.sub(r"[^a-z0-9]+", "_", text).strip("_")[:60] or "phrase"
    return f"unknown.{name}"


def bind_enum(phrase):
    """Return (fact, value) for a plain-word enum phrase, or None."""
    text = phrase.strip(" ,.")
    for pattern, fact, value in ENUM_WORDS:
        match = re.fullmatch(pattern, text)
        if match:
            if value is None:
                value = match[1].upper()
            return fact, value
    return None
