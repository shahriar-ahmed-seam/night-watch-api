"""Second blind set, written after the parser rewrite without reading its patterns.

Same format as ``blind_rules``. Wording deliberately differs from the first set.
"""

from tests.blind_rules import all_, any_, leaf, not_, then

OUT = "outgoing payments (transfers, MFS cash-outs, card payments or bill payments)"
AMOUNT = "event.amount"

CASES = [
    ("outcome", "When the amount is 100000 Taka or more, then decline it as an account takeover and don't "
     "check any further rules.",
     leaf(AMOUNT, "gte", 100000), then("DECLINE", "ACCOUNT_TAKEOVER", stop=True)),
    ("outcome", "Approve it with no fraud reason when the customer is a student and the amount is less than "
     "500 Taka, and keep checking the rest.",
     all_(leaf("event.customer.segment", "eq", "STUDENT"), leaf(AMOUNT, "lt", 500)), then("APPROVE", "NONE")),
    ("outcome", "Hold it for the analysts as a dormant reactivation and keep checking the rest if the number "
     "of days since the customer was last active before tonight is at least 180.",
     leaf("event.customer.last_active_days", "gte", 180), then("HOLD", "DORMANT_REACTIVATION")),
    ("feature", "If the customer has failed to log in 1 or more times in the 20 minutes before this event, "
     "hold it for the analysts as an account takeover, and keep checking the rest.",
     leaf("f.failed_logins_20m", "gte", 1), then("HOLD", "ACCOUNT_TAKEOVER")),
    ("feature", "If the number of failed logins on the same device in the 30 minutes before this one is 5 or "
     "more, decline it as an account takeover and keep checking the rest.",
     leaf("f.dev_fail_30m", "gte", 5), then("DECLINE", "ACCOUNT_TAKEOVER")),
    ("feature", "If the number of different devices the customer logged in from in the 60 minutes before "
     "this one is more than 2, hold it for the analysts as an account takeover and keep checking the rest.",
     leaf("f.devices_60m", "gt", 2), then("HOLD", "ACCOUNT_TAKEOVER")),
    ("feature", f"If the total amount of {OUT} from the same account in the 60 minutes before this one is more "
     "than 200000 Taka, decline it as mule activity, freeze the account, and don't check any further rules.",
     leaf("f.out_sum_60m", "gt", 200000), then("DECLINE", "MULE_ACTIVITY", freeze=True, stop=True)),
    ("feature", f"If the total amount of {OUT} from the same account in the 15 minutes before this one is at "
     "least 50000 Taka, hold it for the analysts as an account takeover and keep checking the rest.",
     leaf("f.out_sum_15m", "gte", 50000), then("HOLD", "ACCOUNT_TAKEOVER")),
    ("feature", "If the number of MFS cash-outs from the same account in the 10 minutes before this one is 2 "
     "or more, hold it for the analysts as mule activity and keep checking the rest.",
     leaf("f.cashouts_10m", "gte", 2), then("HOLD", "MULE_ACTIVITY")),
    ("feature", "If the largest MFS cash-out from the same account in the 45 minutes before this one is more "
     "than 25000 Taka, hold it for the analysts as mule activity and keep checking the rest.",
     leaf("f.cash_max_45m", "gt", 25000), then("HOLD", "MULE_ACTIVITY")),
    ("feature", "If the number of different accounts that sent transfers to the same payee account in the 15 "
     "minutes before this one, including this one, is 5 or more, decline it as mule activity and keep "
     "checking the rest.",
     leaf("f.senders_15m", "gte", 5), then("DECLINE", "MULE_ACTIVITY")),
    ("feature", "If the number of card payments made with the same card in the 15 minutes before this one is "
     "at least 6, decline it as card testing and keep checking the rest.",
     leaf("f.card_txn_15m", "gte", 6), then("DECLINE", "CARD_TESTING")),
    ("feature", "If the largest earlier card payment on this card in the 30 minutes before this one is no "
     "more than 200 Taka and the amount is more than 20000 Taka, decline it as card testing and don't check "
     "any further rules.",
     all_(leaf("f.card_max_30m", "lte", 200), leaf(AMOUNT, "gt", 20000)),
     then("DECLINE", "CARD_TESTING", stop=True)),
    ("feature", 'If the new device of the customer\'s latest device change is equal to "D-777", hold it for '
     "the analysts as an account takeover and keep checking the rest.",
     leaf("f.new_device", "eq", "D-777"), then("HOLD", "ACCOUNT_TAKEOVER")),
    ("feature", "If the customer's latest failed login was 10 minutes ago or less, hold it for the analysts "
     "as an account takeover and keep checking the rest.",
     leaf("f.mins_since_fail", "lte", 10), then("HOLD", "ACCOUNT_TAKEOVER")),
    ("feature", 'If the memo of the latest earlier transfer from the same account contains any of these, '
     'ignoring case: "loan", "prize", hold it for the analysts as a social engineering scam and keep checking '
     "the rest.",
     leaf("f.last_memo", "contains_any", ["loan", "prize"]), then("HOLD", "SOCIAL_ENGINEERING_SCAM")),
    ("builtin", "If the available balance is less than 1000 Taka, hold it for the analysts with no fraud "
     "reason and keep checking the rest.",
     leaf("account.balance", "lt", 1000), then("HOLD", "NONE")),
    ("builtin", "If the number of days since the customer first paid this payee is 0 or less and the amount "
     "is at least 50000 Taka, hold it for the analysts as a social engineering scam and keep checking the "
     "rest.",
     all_(leaf("counterparty.first_seen_days", "lte", 0), leaf(AMOUNT, "gte", 50000)),
     then("HOLD", "SOCIAL_ENGINEERING_SCAM")),
    ("enum", "If the customer is aged 18-25 and the transfer was sent by NPSB, hold it for the analysts as "
     "mule activity and keep checking the rest.",
     all_(leaf("event.customer.age_band", "eq", "18-25"), leaf("event.rail", "eq", "NPSB")),
     then("HOLD", "MULE_ACTIVITY")),
    ("enum", "If the card was used at a point of sale and the merchant's country is something other than "
     '"BD", decline it as card testing and keep checking the rest.',
     all_(leaf("event.entry_mode", "eq", "POS"), leaf("event.merchant.country", "neq", "BD")),
     then("DECLINE", "CARD_TESTING")),
    ("operator", 'If the MFS agent who paid the cash out is one of these: "AG-1", "AG-2", "AG-3", decline it '
     "as mule activity and keep checking the rest.",
     leaf("event.agent_id", "in", ["AG-1", "AG-2", "AG-3"]), then("DECLINE", "MULE_ACTIVITY")),
    ("operator", "If the payee's name is missing or null, hold it for the analysts with no fraud reason and "
     "keep checking the rest.",
     leaf("event.counterparty.name", "is_missing"), then("HOLD", "NONE")),
    ("operator", 'If the memo is not equal to "rent", approve it with no fraud reason and keep checking the '
     "rest.",
     leaf("event.memo", "neq", "rent"), then("APPROVE", "NONE")),
    ("grouping", "If either both the customer is elderly and the amount is at least 20000 Taka or the "
     "customer's SIM was swapped 15 minutes ago or less, hold it for the analysts as a social engineering "
     "scam and keep checking the rest.",
     any_(all_(leaf("event.customer.segment", "eq", "ELDERLY"), leaf(AMOUNT, "gte", 20000)),
          leaf("f.mins_since_sim_swap", "lte", 15)), then("HOLD", "SOCIAL_ENGINEERING_SCAM")),
    ("grouping", "If it is not the case that either the customer is salaried or the customer is a business "
     "customer, and the amount is more than 80000 Taka, hold it for the analysts as a social engineering scam "
     "and keep checking the rest.",
     all_(not_(any_(leaf("event.customer.segment", "eq", "SALARIED"),
                    leaf("event.customer.segment", "eq", "BUSINESS"))), leaf(AMOUNT, "gt", 80000)),
     then("HOLD", "SOCIAL_ENGINEERING_SCAM")),
    ("grouping", "Decline it as an account takeover when four things come together: the customer's SIM was "
     "swapped 60 minutes ago or less, the customer's password was reset 60 minutes ago or less, it's a "
     "transfer to a payee they have never paid before, and the amount is at least 10000 Taka. Don't check "
     "any further rules.",
     all_(leaf("f.mins_since_sim_swap", "lte", 60), leaf("f.mins_since_reset", "lte", 60),
          leaf("counterparty.is_new", "eq", True), leaf(AMOUNT, "gte", 10000)),
     then("DECLINE", "ACCOUNT_TAKEOVER", stop=True)),
    ("grouping", "If all of these: the amount is more than 5000 Taka, any one of these: the merchant's "
     'category is one of these: "GAMING", "CRYPTO", or the card was used online, then hold it for the '
     "analysts as card testing and keep checking the rest.",
     all_(leaf(AMOUNT, "gt", 5000),
          any_(leaf("event.merchant.category", "in", ["GAMING", "CRYPTO"]), leaf("event.entry_mode", "eq", "ONLINE"))),
     then("HOLD", "CARD_TESTING")),
    ("types", "If whether the payment was made in the customer's home city is true, approve it with no fraud "
     "reason and keep checking the rest.",
     leaf("txn.geo_is_home", "eq", True), then("APPROVE", "NONE")),
    ("types", "If the hour a clock in Dhaka showed when the event happened is the string \"2\", decline it "
     "as an account takeover and keep checking the rest.",
     leaf("txn.hour", "eq", "2"), then("DECLINE", "ACCOUNT_TAKEOVER")),
    ("unknown", "If the device trust score is less than 10, decline it as an account takeover and keep "
     "checking the rest.",
     leaf("unknown.device_trust_score", "lt", 10), then("DECLINE", "ACCOUNT_TAKEOVER")),
    ("unknown", "If the customer has failed to log in 2 or more times in the 15 minutes before this event, "
     "hold it for the analysts as an account takeover and keep checking the rest.",
     leaf("unknown.failed_logins_15m", "gte", 2), then("HOLD", "ACCOUNT_TAKEOVER")),
    ("trap", f"If the number of {OUT} from the same account in the 25 minutes before this one is 3 or more, "
     "hold it for the analysts as an account takeover and keep checking the rest.",
     leaf("f.out_count_25m", "gte", 3), then("HOLD", "ACCOUNT_TAKEOVER")),
    ("trap", "If the number of card payments on the same card in the 10 minutes before this one is 4 or "
     "more, decline it as card testing and keep checking the rest.",
     leaf("f.card_count_10m", "gte", 4), then("DECLINE", "CARD_TESTING")),
    ("trap", "If the total amount of the customer's transfers and logins in the 60 minutes before this one "
     "is more than 70000 Taka, hold it for the analysts as an account takeover and keep checking the rest.",
     leaf("f.cust_amt_60m", "gt", 70000), then("HOLD", "ACCOUNT_TAKEOVER")),
]
