"""Blind rule texts written from the Rule Language conventions, not from the parser.

Each case is a spoken rule and the compiled rule it must mean. Any fact named
``unknown.*`` stands for "a fact the keyword table does not define"; its exact
name is not compared. Do not edit a case to make the parser pass.
"""


def leaf(fact, op, value=None):
    return {"fact": fact, "op": op, "value": value}


def all_(*children):
    return {"all": list(children)}


def any_(*children):
    return {"any": list(children)}


def not_(child):
    return {"not": child}


def then(decision, reason, freeze=False, stop=False):
    return {"then": {"decision": decision, "reason": reason, "freeze": freeze}, "stop": stop}


OUT = "outgoing payments (transfers, MFS cash-outs, card payments or bill payments)"
OUT1 = "outgoing payment (a transfer, MFS cash-out, card payment or bill payment)"
AMOUNT = "event.amount"

CASES = [
    ("grouping", "If the amount is more than 20000 Taka and it was sent by RTGS, hold it for the analysts "
     "as a social engineering scam and keep checking the rest.",
     all_(leaf(AMOUNT, "gt", 20000), leaf("event.rail", "eq", "RTGS")), then("HOLD", "SOCIAL_ENGINEERING_SCAM")),
    ("feature", "Decline it as card testing when the card has been used 3 or more times in the 5 minutes "
     "before this one. Don't check any further rules.",
     leaf("f.card_cnt_5m", "gte", 3), then("DECLINE", "CARD_TESTING", stop=True)),
    ("operator", 'If the memo contains any of these, ignoring case: "gift", "invest", "lottery", then hold it '
     "as a social engineering scam, and keep checking the rest.",
     leaf("event.memo", "contains_any", ["gift", "invest", "lottery"]), then("HOLD", "SOCIAL_ENGINEERING_SCAM")),
    ("operator", 'If it is not the case that the merchant\'s country is one of these: "BD", decline it as '
     "card testing and keep checking the rest.",
     not_(leaf("event.merchant.country", "in", ["BD"])), then("DECLINE", "CARD_TESTING")),
    ("feature", "Hold it for the analysts as mule activity when the number of different accounts that sent "
     "transfers to the same payee account in the 30 minutes before this one, including this one, is 3 or "
     "more, and keep checking the rest.",
     leaf("f.cp_senders_30m", "gte", 3), then("HOLD", "MULE_ACTIVITY")),
    ("enum", "If the customer is elderly and the amount is at least 10000 Taka, hold it for the analysts as "
     "a social engineering scam, and keep checking the rest.",
     all_(leaf("event.customer.segment", "eq", "ELDERLY"), leaf(AMOUNT, "gte", 10000)),
     then("HOLD", "SOCIAL_ENGINEERING_SCAM")),
    ("grouping", "If both the number of days since the customer was last active before tonight is 365 or "
     "more and the amount is at least 5000 Taka, decline it as a dormant reactivation, freeze the account, "
     "and don't check any further rules.",
     all_(leaf("event.customer.last_active_days", "gte", 365), leaf(AMOUNT, "gte", 5000)),
     then("DECLINE", "DORMANT_REACTIVATION", freeze=True, stop=True)),
    ("outcome", "Decline it as mule activity and freeze the account if whether the bank's analysts have "
     "confirmed this payee as a fraudster is true. Don't check any further rules.",
     leaf("counterparty.confirmed_fraud", "eq", True), then("DECLINE", "MULE_ACTIVITY", freeze=True, stop=True)),
    ("operator", "If the memo is missing or null and the amount is more than 30000 Taka, hold it for the "
     "analysts as an account takeover and keep checking the rest.",
     all_(leaf("event.memo", "is_missing"), leaf(AMOUNT, "gt", 30000)), then("HOLD", "ACCOUNT_TAKEOVER")),
    ("operator", 'If the payee\'s bank is something other than "Byte City Bank" and the amount is at least '
     "25000 Taka, hold it for the analysts with no fraud reason, and keep checking the rest.",
     all_(leaf("event.counterparty.bank", "neq", "Byte City Bank"), leaf(AMOUNT, "gte", 25000)),
     then("HOLD", "NONE")),
    ("grouping", "Decline it as an account takeover when three things come together: the customer's latest "
     "device change was 30 minutes ago or less, the customer's password was reset 30 minutes ago or less, "
     "and either the amount is at least 20000 Taka or it's a transfer to a payee they have never paid "
     "before. Don't check any further rules.",
     all_(leaf("f.mins_since_device_change", "lte", 30), leaf("f.mins_since_reset", "lte", 30),
          any_(leaf(AMOUNT, "gte", 20000), leaf("counterparty.is_new", "eq", True))),
     then("DECLINE", "ACCOUNT_TAKEOVER", stop=True)),
    ("builtin", "If the hour a clock in Dhaka showed when the payment happened is less than 5 and the "
     "amount is more than 10000 Taka, hold it for the analysts as an account takeover and keep checking "
     "the rest.",
     all_(leaf("txn.hour", "lt", 5), leaf(AMOUNT, "gt", 10000)), then("HOLD", "ACCOUNT_TAKEOVER")),
    ("builtin", "If the amount as a percentage of the customer's average monthly outgoing is 300 or more, "
     "hold it for the analysts as a social engineering scam and keep checking the rest.",
     leaf("txn.amount_pct_of_monthly_avg", "gte", 300), then("HOLD", "SOCIAL_ENGINEERING_SCAM")),
    ("outcome", "Decline it as card testing and don't check any further rules when the same card was used "
     "for 3 or more card payments of 100 Taka or less in the 10 minutes before this one.",
     leaf("f.small_card_10m", "gte", 3), then("DECLINE", "CARD_TESTING", stop=True)),
    ("feature", "If the largest card payment on the same card in the 120 minutes before this one, including "
     "this one, is more than 50000 Taka, hold it for the analysts as card testing, and keep checking the "
     "rest.",
     leaf("f.card_max_120m", "gt", 50000), then("HOLD", "CARD_TESTING")),
    ("feature", "Hold it for the analysts as mule activity when the number of different MFS agents who paid "
     "cash-outs from the same account in the 90 minutes before this one, including this one, is 3 or more. "
     "Keep checking the rest.",
     leaf("f.agents_90m", "gte", 3), then("HOLD", "MULE_ACTIVITY")),
    ("feature", "If the same customer has made 4 or more MFS cash-outs in the 60 minutes before this one, "
     "decline it as mule activity and keep checking the rest.",
     leaf("f.cash_count_60m", "gte", 4), then("DECLINE", "MULE_ACTIVITY")),
    ("feature", f"If the total amount of {OUT} from the same account in the 30 minutes before this one, "
     "including this one, is more than 100000 Taka, hold it for the analysts as an account takeover and "
     "keep checking the rest.",
     leaf("f.out_sum_30m_inc", "gt", 100000), then("HOLD", "ACCOUNT_TAKEOVER")),
    ("feature", "If the total amount this account sent by transfer to payees it had never paid before in "
     "the 90 minutes before this one is at least 40000 Taka, and it's a transfer to a payee they have never "
     "paid before, decline it as a social engineering scam and don't check any further rules.",
     all_(leaf("f.out_new_sum_90m", "gte", 40000), leaf("counterparty.is_new", "eq", True)),
     then("DECLINE", "SOCIAL_ENGINEERING_SCAM", stop=True)),
    ("grouping", "If it is not the case that both the customer is salaried and the amount is no more than "
     "50000 Taka, hold it for the analysts with no fraud reason and keep checking the rest.",
     not_(all_(leaf("event.customer.segment", "eq", "SALARIED"), leaf(AMOUNT, "lte", 50000))),
     then("HOLD", "NONE")),
    ("builtin", "If whether the event was made in the customer's home city or district is false and the "
     "amount is more than 15000 Taka, hold it for the analysts as an account takeover and keep checking "
     "the rest.",
     all_(leaf("txn.geo_is_home", "eq", False), leaf(AMOUNT, "gt", 15000)), then("HOLD", "ACCOUNT_TAKEOVER")),
    ("types", "If whether this is a transfer to a payee the customer has never paid before equals the number "
     "1, decline it as an account takeover and don't check any further rules.",
     leaf("counterparty.is_new", "eq", 1), then("DECLINE", "ACCOUNT_TAKEOVER", stop=True)),
    ("types", 'If the amount equals the string "7000", approve it with no fraud reason and keep checking '
     "the rest.",
     leaf(AMOUNT, "eq", "7000"), then("APPROVE", "NONE")),
    ("empty", "If the rail is one of an empty list of values, which is never true, decline it as mule "
     "activity and keep checking the rest.",
     leaf("event.rail", "in", []), then("DECLINE", "MULE_ACTIVITY")),
    ("empty", "If any one of an empty list of conditions is met, which is never true, decline it as card "
     "testing and don't check any further rules.",
     any_(), then("DECLINE", "CARD_TESTING", stop=True)),
    ("unknown", "If the customer's risk score is more than 80, decline it as an account takeover and don't "
     "check any further rules.",
     leaf("unknown.risk_score", "gt", 80), then("DECLINE", "ACCOUNT_TAKEOVER", stop=True)),
    ("unknown", f"If the account has already sent 2 or more {OUT} in the 12 minutes before this one, hold "
     "it for the analysts as an account takeover and keep checking the rest.",
     leaf("unknown.out_count_12m", "gte", 2), then("HOLD", "ACCOUNT_TAKEOVER")),
    ("trap", "If the customer has failed to log in 3 or more times in the 25 minutes before this event, hold "
     "it for the analysts as an account takeover and keep checking the rest.",
     leaf("f.failed_25m", "gte", 3), then("HOLD", "ACCOUNT_TAKEOVER")),
    ("trap", f"If this account already made 5 or more {OUT} in the 60 minutes before this one, hold it for "
     "the analysts as mule activity and keep checking the rest.",
     leaf("f.out_cnt_60m", "gte", 5), then("HOLD", "MULE_ACTIVITY")),
    ("trap", "Hold it for the analysts as mule activity when the number of different accounts that sent "
     "transfers to the same payee account in the 60 minutes before this one is 4 or more, and keep checking "
     "the rest.",
     leaf("f.payers_60m", "gte", 4), then("HOLD", "MULE_ACTIVITY")),
    ("feature", "If the number of different customers who logged in or made transfers on the same device in "
     "the 60 minutes before this one is at least 3, decline it as an account takeover, freeze the account, "
     "and don't check any further rules.",
     leaf("f.dev_people_60m", "gte", 3), then("DECLINE", "ACCOUNT_TAKEOVER", freeze=True, stop=True)),
    ("feature", "If the memo of the latest earlier transfer or MFS cash-out from the same account contains "
     'any of these, ignoring case: "টাকা", "bkash", hold it for the analysts as a social engineering scam '
     "and keep checking the rest.",
     leaf("f.last_out_memo", "contains_any", ["টাকা", "bkash"]), then("HOLD", "SOCIAL_ENGINEERING_SCAM")),
    ("grouping", "If the method of the customer's latest earlier password reset is one of these: "
     '"CALL_CENTER", "EMAIL", and the customer\'s password was reset 120 minutes ago or less, decline it as '
     "an account takeover and don't check any further rules.",
     all_(leaf("f.last_reset_method", "in", ["CALL_CENTER", "EMAIL"]), leaf("f.mins_since_reset", "lte", 120)),
     then("DECLINE", "ACCOUNT_TAKEOVER", stop=True)),
    ("grouping", "Hold it for the analysts as an account takeover when any one of these: the customer's SIM "
     "was swapped 30 minutes ago or less, the customer's latest device change was 30 minutes ago or less, "
     "or the customer's password was reset 30 minutes ago or less. Keep checking the rest.",
     any_(leaf("f.mins_since_sim_swap", "lte", 30), leaf("f.mins_since_device_change", "lte", 30),
          leaf("f.mins_since_reset", "lte", 30)), then("HOLD", "ACCOUNT_TAKEOVER")),
    ("grouping", "If all of these: the amount is at least 10000 Taka, either the customer is aged 60 or more "
     'or the customer is elderly, and it is not the case that the payee\'s bank is one of these: "Byte City '
     'Bank", then hold it for the analysts as a social engineering scam and keep checking the rest.',
     all_(leaf(AMOUNT, "gte", 10000),
          any_(leaf("event.customer.age_band", "eq", "60+"), leaf("event.customer.segment", "eq", "ELDERLY")),
          not_(leaf("event.counterparty.bank", "in", ["Byte City Bank"]))),
     then("HOLD", "SOCIAL_ENGINEERING_SCAM")),
    ("types", "If the number of days since the customer first paid this payee is less than -5, approve it "
     "with no fraud reason and keep checking the rest.",
     leaf("counterparty.first_seen_days", "lt", -5), then("APPROVE", "NONE")),
    ("feature", 'If the account has made 4 or more bill payments in the 20 minutes before this one, and the '
     'kind of bill is equal to "ELECTRICITY", hold it for the analysts as an account takeover and keep '
     "checking the rest.",
     all_(leaf("f.bills_20m", "gte", 4), leaf("event.biller_category", "eq", "ELECTRICITY")),
     then("HOLD", "ACCOUNT_TAKEOVER")),
    ("builtin", "Decline it as a social engineering scam when the customer added this payee as a beneficiary "
     "10 minutes ago or less and the amount is at least 30000 Taka, and don't check any further rules.",
     all_(leaf("counterparty.mins_since_beneficiary_add", "lte", 10), leaf(AMOUNT, "gte", 30000)),
     then("DECLINE", "SOCIAL_ENGINEERING_SCAM", stop=True)),
    ("enum", 'If the card was used online and the merchant\'s category is none of these: "GROCERY", '
     '"PHARMACY", hold it for the analysts as card testing and keep checking the rest.',
     all_(leaf("event.entry_mode", "eq", "ONLINE"),
          leaf("event.merchant.category", "not_in", ["GROCERY", "PHARMACY"])), then("HOLD", "CARD_TESTING")),
    ("outcome", "Approve it with no fraud reason and don't check any further rules when the transfer was sent "
     "over the INTERNAL rail and the amount is less than 1000 Taka.",
     all_(leaf("event.rail", "eq", "INTERNAL"), leaf(AMOUNT, "lt", 1000)), then("APPROVE", "NONE", stop=True)),
    ("feature", "If the largest earlier transfer from the same account in the 60 minutes before this one is "
     "more than 20000 Taka and the amount is more than 20000 Taka, decline it as mule activity and keep "
     "checking the rest.",
     all_(leaf("f.tr_max_60m", "gt", 20000), leaf(AMOUNT, "gt", 20000)), then("DECLINE", "MULE_ACTIVITY")),
    ("feature", f"If the account's last {OUT1} was 2 minutes ago or less, hold it for the analysts as an "
     "account takeover and keep checking the rest.",
     leaf("f.mins_since_out", "lte", 2), then("HOLD", "ACCOUNT_TAKEOVER")),
]


def defined(fact):
    from night_watch.facts import BUILTINS, EVENT_FACTS, FEATURES
    return fact in EVENT_FACTS or fact in BUILTINS or (fact.startswith("f.") and fact[2:] in FEATURES)


def normalize(node):
    """Flatten nested all/any of the same kind; any undefined fact compares as "unknown"."""
    if "fact" in node:
        fact = node["fact"] if defined(node["fact"]) else "unknown"
        return {"fact": fact, "op": node["op"], "value": None if node["op"] == "is_missing" else node["value"]}
    if "not" in node:
        return {"not": normalize(node["not"])}
    kind = "all" if "all" in node else "any"
    children = []
    for child in node[kind]:
        child = normalize(child)
        children.extend(child[kind] if kind in child else [child])
    if len(children) == 1 and node[kind]:
        return children[0]
    return {kind: children}


def expected(case):
    _, _, when, outcome = case
    return {"when": normalize(when), **outcome}


def actual(compiled):
    return {"when": normalize(compiled["when"]), "then": compiled["then"], "stop": compiled["stop"]}
