import unittest

from night_watch.compiler import compile_text
from night_watch.facts import BUILTINS, EVENT_FACTS, FEATURES
from night_watch.vocabulary import SIGNATURES, bind, bind_enum

OUT = "outgoing payments (four outgoing types)"

# Subject phrases as the compiler hands them over: lower case, comparison removed.
FEATURE_PHRASES = {
    "f.agents_90m": "the number of different agents who paid mfs cash-outs from the same account "
                    "in the 90 minutes before this one, including this one",
    "f.bills_20m": "the number of bill payments from the same account in the 20 minutes before this one",
    "f.card_30m": "the number of card payments on the same card in the 30 minutes before this one",
    "f.card_cnt_5m": "the card has been used times in the 5 minutes before this one",
    "f.card_count_10m": "the number of earlier card payments with this card in the 10 minutes before this one",
    "f.card_max_120m": "the largest card payment on the same card in the 120 minutes before this one, "
                       "including this one",
    "f.card_max_30m": "the largest earlier card payment on this card in the 30 minutes before this one",
    "f.card_txn_15m": "the number of card payments made with the same card in the 15 minutes before this one",
    "f.cash_count_60m": "the number of mfs cash-outs by the same customer in the 60 minutes before this one",
    "f.cash_max_45m": "the largest mfs cash-out from the same account in the 45 minutes before this one",
    "f.cashouts_10m": "the number of mfs cash-outs from the same account in the 10 minutes before this one",
    "f.cp_senders_30m": "the payee account has received transfers from different accounts in the 30 minutes "
                        "before this one, including this one",
    "f.cust_amt_60m": "the total amount of the customer's transfers and logins in the 60 minutes before this one",
    "f.dev_big_60m": "the number of transfers or mfs cash-outs of at_least 10000 taka from the same device "
                     "in the 60 minutes before this one",
    "f.dev_fail_30m": "the number of failed logins on the same device in the 30 minutes before this one",
    "f.dev_people_60m": "the number of different customers who logged in or made transfers on the same device "
                        "in the 60 minutes before this one",
    "f.devices_60m": "the number of different devices the customer logged in from in the 60 minutes before "
                     "this one",
    "f.failed_25m": "the customer has failed to log in times in the 25 minutes before this event",
    "f.failed_logins_20m": "the number of failed logins by the customer in the 20 minutes before this one",
    "f.failed_logins_30m": "the customer has failed to log in times in the 30 minutes before this event",
    "f.failed_logins_45m": "the customer has failed to log in times in the 45 minutes before this event",
    "f.failed_logins_60m": "the number of unsuccessful logins by the same customer in the 60 minutes before this one",
    "f.last_memo": "the memo of the latest earlier transfer from the same account",
    "f.last_out_memo": "the memo of the latest earlier transfer or mfs cash-out from the same account",
    "f.last_reset_method": "the method of the customer's latest earlier password reset",
    "f.mins_since_device_change": "the customer's latest device change was minutes ago",
    "f.mins_since_fail": "the customer's latest failed login was minutes ago",
    "f.mins_since_login": "the customer last logged in successfully minutes ago",
    "f.mins_since_out": f"the account's latest {OUT} was minutes ago",
    "f.mins_since_reset": "the customer's password was reset minutes ago",
    "f.mins_since_sim_swap": "the customer's sim was swapped minutes ago",
    "f.new_device": "the new device of the customer's latest device change",
    "f.out_cnt_60m": f"the number of {OUT} from the same account in the 60 minutes before this one",
    "f.out_count_10m": f"this account already made {OUT} in the 10 minutes before this one",
    "f.out_count_15m": f"the number of {OUT} from the same account in the 15 minutes before this one",
    "f.out_count_20m": f"the number of {OUT} from the same account in the 20 minutes before this one",
    "f.out_count_25m": f"the number of {OUT} from the same account in the 25 minutes before this one",
    "f.out_count_30m": f"the number of {OUT} from the same account in the 30 minutes before this one",
    "f.out_new_sum_90m": "the total amount of transfers from the same account to payees they have never "
                         "paid before in the 90 minutes before this one",
    "f.out_sum_30m_inc": f"the total amount of {OUT} from the same account in the 30 minutes before this one, "
                         "including this one",
    "f.out_sum_15m": f"the total amount of {OUT} from the same account in the 15 minutes before this one",
    "f.out_sum_30m": f"the total amount of {OUT} from the same account in the 30 minutes before this one",
    "f.out_sum_60m": f"the total amount of {OUT} from the same account in the 60 minutes before this one",
    "f.out_sum_90m": f"the total amount of {OUT} from the same account in the 90 minutes before this one",
    "f.payers_60m": "the number of different accounts that sent transfers to the same payee account in the "
                    "60 minutes before this one",
    "f.senders_15m": "the number of different accounts that sent transfers to the same payee account in the "
                     "15 minutes before this one, including this one",
    "f.senders_to_cp_60m": "the number of different accounts that sent transfers to the same payee account in "
                           "the 60 minutes before this one, including this one",
    "f.small_card_10m": "the number of card payments of no_more_than 100 taka on the same card in the "
                        "10 minutes before this one",
    "f.tr_max_60m": "the largest earlier transfer from the same account in the 60 minutes before this one",
}

DIRECT_PHRASES = {
    "event.amount": ["the amount", "the payment amount"],
    "account.balance": ["the available balance", "what the customer could still spend from the account "
                        "just before this one"],
    "txn.hour": ["the hour a clock in dhaka showed", "the hour in dhaka"],
    "txn.geo_is_home": ["whether the payment was made in the customer's home city"],
    "txn.amount_pct_of_monthly_avg": ["the amount as a percentage of the customer's average monthly outgoing"],
    "counterparty.is_new": ["it's a transfer to a payee they have never paid before"],
    "counterparty.first_seen_days": ["the number of days since the customer first paid this payee"],
    "counterparty.confirmed_fraud": ["the payee has been confirmed as a fraudster by the analysts"],
    "counterparty.mins_since_beneficiary_add": ["the minutes since the customer last added this payee as a "
                                                "beneficiary"],
    "event.customer.last_active_days": ["the number of days since the customer was last active before tonight"],
    "event.customer.account_age_days": ["the number of days since the account was opened"],
    "event.merchant.country": ["the merchant's country"],
    "event.merchant.category": ["what the merchant sells"],
    "event.biller_category": ["the kind of bill"],
    "event.memo": ["the memo"],
    "event.counterparty.name": ["the payee's name"],
    "event.rail": ["the rail"],
}

UNKNOWN_PHRASES = [
    "the risk score",
    f"the number of {OUT} from the same account in the 12 minutes before this one",
    "the customer has failed to log in times in the 17 minutes before this event",
    f"the number of {OUT} from the same account in the 10 minutes before this one, including this one",
]


class VocabularyTests(unittest.TestCase):
    def test_every_feature_has_a_unique_signature(self):
        self.assertEqual(len(SIGNATURES), len(FEATURES))

    def test_every_feature_phrase_binds(self):
        self.assertEqual(set(FEATURE_PHRASES), {f"f.{name}" for name in FEATURES})
        for keyword, phrase in FEATURE_PHRASES.items():
            with self.subTest(keyword=keyword):
                self.assertEqual(bind(phrase), keyword)

    def test_direct_phrases_bind(self):
        for keyword, phrases in DIRECT_PHRASES.items():
            self.assertIn(keyword, EVENT_FACTS | BUILTINS)
            for phrase in phrases:
                with self.subTest(phrase=phrase):
                    self.assertEqual(bind(phrase), keyword)

    def test_undefined_concepts_stay_undefined(self):
        defined = EVENT_FACTS | BUILTINS | {f"f.{name}" for name in FEATURES}
        for phrase in UNKNOWN_PHRASES:
            with self.subTest(phrase=phrase):
                self.assertNotIn(bind(phrase), defined)

    def test_undefined_window_keeps_family_name(self):
        self.assertEqual(bind(UNKNOWN_PHRASES[1]), "f.out_count_12m")
        self.assertEqual(bind(UNKNOWN_PHRASES[2]), "f.failed_logins_17m")

    def test_enum_words(self):
        self.assertEqual(bind_enum("aged 60 or_more"), ("event.customer.age_band", "60+"))
        self.assertEqual(bind_enum("the customer is elderly"), ("event.customer.segment", "ELDERLY"))
        self.assertEqual(bind_enum("sent by rtgs"), ("event.rail", "RTGS"))
        self.assertEqual(bind_enum("it was made online"), ("event.entry_mode", "ONLINE"))
        self.assertEqual(bind_enum("aged 26-35"), ("event.customer.age_band", "26-35"))

    def test_audit_fixes_for_fields_filters_quotes_and_lists(self):
        added_fields = {
            "event.account_id": "the customer's own account id",
            "event.counterparty.first_seen": "the date this customer first paid this payee",
            "event.old_device_id": "the device before the change",
            "event.new_device_id": "the device after the change",
            "event.success": "whether the login succeeded",
        }
        for keyword, phrase in added_fields.items():
            with self.subTest(keyword=keyword):
                self.assertEqual(bind(phrase), keyword)

        self.assertEqual(
            bind("the number of transfers or mfs cash-outs on the same device whose amount is at_least 10000 in the 60 minutes before this event"),
            "f.dev_big_60m",
        )
        self.assertEqual(
            bind("the number of card payments of the same card whose amount is no_more_than 100 in the 10 minutes before this event"),
            "f.small_card_10m",
        )

        curly_rule = compile_text(
            'If the memo is equal to "“hello”", approve it with no fraud reason, and keep checking the rest.'
        )
        self.assertEqual(curly_rule["when"], {"fact": "event.memo", "op": "eq", "value": "“hello”"})

        enum_list_rule = compile_text(
            "If the rail is one of NPSB, RTGS, hold it for the analysts as mule activity, and keep checking the rest."
        )
        self.assertEqual(enum_list_rule["when"], {"fact": "event.rail", "op": "in", "value": ["NPSB", "RTGS"]})

        int_list_rule = compile_text(
            "If the amount is none of 100, 200, decline it as card testing, and don't check any further rules."
        )
        self.assertEqual(int_list_rule["when"], {"fact": "event.amount", "op": "not_in", "value": [100, 200]})

    def test_keyword_table_and_list_operator_regressions(self):
        cases = [
            (
                "If the customer's segment is one of these: elderly, business, hold it as social engineering scam, and keep checking the rest.",
                {"fact": "event.customer.segment", "op": "in", "value": ["ELDERLY", "BUSINESS"]},
                "HOLD",
            ),
            (
                "If the entry mode is none of these: ONLINE, POS, hold it as card testing, and keep checking the rest.",
                {"fact": "event.entry_mode", "op": "not_in", "value": ["ONLINE", "POS"]},
                "HOLD",
            ),
            (
                'If the city or district where this event was made is not equal to "Dhaka", hold it as account takeover, and keep checking the rest.',
                {"fact": "event.geo", "op": "neq", "value": "Dhaka"},
                "HOLD",
            ),
            (
                "If the customer's average monthly outgoing amount in Taka is 0, hold it as dormant reactivation, and keep checking the rest.",
                {"fact": "event.customer.avg_monthly_out", "op": "eq", "value": 0},
                "HOLD",
            ),
            (
                'If what kind of bill is equal to "ELECTRICITY", approve with no fraud reason, and keep checking the rest.',
                {"fact": "event.biller_category", "op": "eq", "value": "ELECTRICITY"},
                "APPROVE",
            ),
            (
                "If it is an elderly customer, decline as social engineering scam, and don't check any further rules.",
                {"fact": "event.customer.segment", "op": "eq", "value": "ELDERLY"},
                "DECLINE",
            ),
            (
                "If the customer is in the expat family segment, hold it as social engineering scam, and keep checking the rest.",
                {"fact": "event.customer.segment", "op": "eq", "value": "EXPAT_FAMILY"},
                "HOLD",
            ),
            (
                "If how many days ago, counted on a calendar in Dhaka, the customer first paid this payee is 7 or less, hold it as social engineering scam, and keep checking the rest.",
                {"fact": "counterparty.first_seen_days", "op": "lte", "value": 7},
                "HOLD",
            ),
            (
                "If the full minutes that had passed, when this event happened, since this customer last added this payee as a beneficiary is 30 or less, hold it as account takeover, and keep checking the rest.",
                {"fact": "counterparty.mins_since_beneficiary_add", "op": "lte", "value": 30},
                "HOLD",
            ),
            (
                "If whether geo is exactly customer home geo is false, hold it as account takeover, and keep checking the rest.",
                {"fact": "txn.geo_is_home", "op": "eq", "value": False},
                "HOLD",
            ),
            (
                'If what kind of bill is exactly "ELECTRICITY", approve it with no fraud reason, and keep checking the rest.',
                {"fact": "event.biller_category", "op": "eq", "value": "ELECTRICITY"},
                "APPROVE",
            ),
            (
                "If the amount is not exactly 777 Taka, decline it as card testing, and keep checking the rest.",
                {"fact": "event.amount", "op": "neq", "value": 777},
                "DECLINE",
            ),
        ]
        for text, expected_when, expected_decision in cases:
            with self.subTest(text=text):
                compiled = compile_text(text)
                self.assertEqual(compiled["when"], expected_when)
                self.assertEqual(compiled["then"]["decision"], expected_decision)


if __name__ == "__main__":
    unittest.main()
