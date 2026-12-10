"""Third blind set, written on 10 December against the deployed parser without reading its patterns.

Same format as ``blind_rules``. Each case changes one detail of a familiar rule: the comparison
word, the outcome position, a quoted literal, the window length or the grouping.
"""

from tests.blind_rules import all_, any_, leaf, not_, then

AMOUNT = "event.amount"
OUT1 = "outgoing payment (a transfer, MFS cash-out, card payment or bill payment)"

CASES = [
    ("operator", "If the amount is more than 5000 Taka, hold it for the analysts as an account takeover and "
     "keep checking the rest.",
     leaf(AMOUNT, "gt", 5000), then("HOLD", "ACCOUNT_TAKEOVER")),
    ("operator", "If the amount is at least 5000 Taka, hold it for the analysts as an account takeover and "
     "keep checking the rest.",
     leaf(AMOUNT, "gte", 5000), then("HOLD", "ACCOUNT_TAKEOVER")),
    ("operator", "If the amount is less than 5000 Taka, approve it with no fraud reason and keep checking "
     "the rest.",
     leaf(AMOUNT, "lt", 5000), then("APPROVE", "NONE")),
    ("operator", "If the amount is no more than 5000 Taka, approve it with no fraud reason and keep checking "
     "the rest.",
     leaf(AMOUNT, "lte", 5000), then("APPROVE", "NONE")),
    ("operator", "If the amount is exactly 777 Taka, decline it as card testing and keep checking the rest.",
     leaf(AMOUNT, "eq", 777), then("DECLINE", "CARD_TESTING")),
    ("outcome", "Hold it for the analysts as mule activity and keep checking the rest when the amount is "
     "more than 45000 Taka.",
     leaf(AMOUNT, "gt", 45000), then("HOLD", "MULE_ACTIVITY")),
    ("outcome", "If the amount is more than 45000 Taka, decline it as mule activity, freeze the account, and "
     "don't check any further rules.",
     leaf(AMOUNT, "gt", 45000), then("DECLINE", "MULE_ACTIVITY", freeze=True, stop=True)),
    ("literal", 'If the memo contains any of these, ignoring case: "টাকা ফেরত", "refund now", then hold it as '
     "a social engineering scam, and keep checking the rest.",
     leaf("event.memo", "contains_any", ["টাকা ফেরত", "refund now"]), then("HOLD", "SOCIAL_ENGINEERING_SCAM")),
    ("literal", 'If the payee\'s name is "Rahim  Traders" and the amount is at least 1000 Taka, hold it for '
     "the analysts as mule activity and keep checking the rest.",
     all_(leaf("event.counterparty.name", "eq", "Rahim  Traders"), leaf(AMOUNT, "gte", 1000)),
     then("HOLD", "MULE_ACTIVITY")),
    ("literal", 'If the payee\'s bank is one of these: "Dutch-Bangla, Ltd.", "City Bank", decline it as mule '
     "activity and keep checking the rest.",
     leaf("event.counterparty.bank", "in", ["Dutch-Bangla, Ltd.", "City Bank"]), then("DECLINE", "MULE_ACTIVITY")),
    ("literal", 'If the merchant\'s category is one of these: "GAMBLING", decline it as card testing and keep '
     "checking the rest.",
     leaf("event.merchant.category", "in", ["GAMBLING"]), then("DECLINE", "CARD_TESTING")),
    ("feature", "If the customer has failed to log in 3 or more times in the 30 minutes before this event, "
     "hold it for the analysts as an account takeover, and keep checking the rest.",
     leaf("f.failed_logins_30m", "gte", 3), then("HOLD", "ACCOUNT_TAKEOVER")),
    ("feature", "If the customer has failed to log in 2 or more times in the 60 minutes before this event, "
     "hold it for the analysts as an account takeover, and keep checking the rest.",
     leaf("f.failed_logins_60m", "gte", 2), then("HOLD", "ACCOUNT_TAKEOVER")),
    ("feature", "Decline it as card testing when the card has been used 5 or more times in the 5 minutes "
     "before this one, and keep checking the rest.",
     leaf("f.card_cnt_5m", "gte", 5), then("DECLINE", "CARD_TESTING")),
    ("feature", "If the customer's SIM was swapped 60 minutes ago or less, hold it for the analysts as an "
     "account takeover and keep checking the rest.",
     leaf("f.mins_since_sim_swap", "lte", 60), then("HOLD", "ACCOUNT_TAKEOVER")),
    ("feature", "If the largest earlier transfer from the same account in the 60 minutes before this one is "
     "at least 10000 Taka, hold it for the analysts as mule activity and keep checking the rest.",
     leaf("f.tr_max_60m", "gte", 10000), then("HOLD", "MULE_ACTIVITY")),
    ("unknown", "If the customer has failed to log in 2 or more times in the 17 minutes before this event, "
     "hold it for the analysts as an account takeover, and keep checking the rest.",
     leaf("unknown.window", "gte", 2), then("HOLD", "ACCOUNT_TAKEOVER")),
    ("unknown", "Decline it as card testing when the card has been used 3 or more times in the 7 minutes "
     "before this one, and keep checking the rest.",
     leaf("unknown.window", "gte", 3), then("DECLINE", "CARD_TESTING")),
    ("builtin", "If the account balance before this payment is less than 500 Taka, hold it for the analysts "
     "with no fraud reason and keep checking the rest.",
     leaf("account.balance", "lt", 500), then("HOLD", "NONE")),
    ("builtin", "If it's a transfer to a payee they have never paid before and the amount is more than 15000 "
     "Taka, hold it for the analysts as a social engineering scam and keep checking the rest.",
     all_(leaf("counterparty.is_new", "eq", True), leaf(AMOUNT, "gt", 15000)),
     then("HOLD", "SOCIAL_ENGINEERING_SCAM")),
    ("builtin", "If the hour a clock in Dhaka showed when the payment happened is at least 1 and the hour is "
     "less than 4, decline it as an account takeover and keep checking the rest.",
     all_(leaf("txn.hour", "gte", 1), leaf("txn.hour", "lt", 4)), then("DECLINE", "ACCOUNT_TAKEOVER")),
    ("grouping", "If either the amount is more than 90000 Taka or the customer is elderly, hold it for the "
     "analysts as a social engineering scam and keep checking the rest.",
     any_(leaf(AMOUNT, "gt", 90000), leaf("event.customer.segment", "eq", "ELDERLY")),
     then("HOLD", "SOCIAL_ENGINEERING_SCAM")),
    ("grouping", "If the amount is at least 20000 Taka and either it was sent by RTGS or it was sent by BEFTN, "
     "hold it for the analysts as mule activity and keep checking the rest.",
     all_(leaf(AMOUNT, "gte", 20000), any_(leaf("event.rail", "eq", "RTGS"), leaf("event.rail", "eq", "BEFTN"))),
     then("HOLD", "MULE_ACTIVITY")),
    ("grouping", "If it is not the case that the memo is missing or null, and the amount is more than 8000 "
     "Taka, hold it for the analysts as a social engineering scam and keep checking the rest.",
     all_(not_(leaf("event.memo", "is_missing")), leaf(AMOUNT, "gt", 8000)), then("HOLD", "SOCIAL_ENGINEERING_SCAM")),
    ("grouping", "Decline it as an account takeover when all of these are true: the customer's SIM was "
     "swapped 30 minutes ago or less, it's a transfer to a payee they have never paid before, and either "
     f"the amount is at least 10000 Taka or the account's last {OUT1} was 5 minutes ago or less. Don't "
     "check any further rules.",
     all_(leaf("f.mins_since_sim_swap", "lte", 30), leaf("counterparty.is_new", "eq", True),
          any_(leaf(AMOUNT, "gte", 10000), leaf("f.mins_since_out", "lte", 5))),
     then("DECLINE", "ACCOUNT_TAKEOVER", stop=True)),
    ("trap", "If the customer's SIM was swapped 30 minutes ago or less and it's a transfer to a payee they "
     "have never paid before and either the amount is at least 10000 Taka or the account's last "
     f"{OUT1} was 10 minutes ago or less, hold it for the analysts as an account takeover and keep "
     "checking the rest.",
     all_(leaf("f.mins_since_sim_swap", "lte", 30), leaf("counterparty.is_new", "eq", True),
          any_(leaf(AMOUNT, "gte", 10000), leaf("f.mins_since_out", "lte", 10))),
     then("HOLD", "ACCOUNT_TAKEOVER")),
]
