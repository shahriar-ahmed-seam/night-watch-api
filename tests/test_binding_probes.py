"""Inclusion wording, negated inclusion and keyword-table phrasing for every feature family."""

import unittest

from night_watch.vocabulary import bind

OUT = "outgoing payments (four outgoing types)"
probes = {
    # inclusion wording variants
    f"the total amount of {OUT} from the same account in the 30 minutes before this one, this one included": "f.out_sum_30m_inc",
    f"the total amount of {OUT} from the same account in the 30 minutes before this one, counting this one too": "f.out_sum_30m_inc",
    f"the total amount of {OUT} from the same account in the 30 minutes before this one, this one as well": "f.out_sum_30m_inc",
    f"the total amount of {OUT} from the same account in the 30 minutes before this one, including the current one": "f.out_sum_30m_inc",
    f"the total amount of {OUT} from the same account in the 30 minutes before this one, not counting this one": "f.out_sum_30m",
    f"the total amount of {OUT} from the same account in the 30 minutes before this one, not including this one": "f.out_sum_30m",
    f"the total amount of {OUT} from the same account in the 30 minutes before this one, excluding this one": "f.out_sum_30m",
    "the number of different accounts that sent transfers to the same payee account in the 60 minutes before this one, this one included": "f.senders_to_cp_60m",
    "the number of different accounts that sent transfers to the same payee account in the 60 minutes before this one, not counting this one": "f.payers_60m",
    # keyword-table style wording
    "the number of different values of the agent among the earlier mfs cash-outs of the same account whose time is in the 90 minutes before this event, the current event also counting": "f.agents_90m",
    "the number of earlier bill payments of the same account whose time is in the 20 minutes before this event": "f.bills_20m",
    "the number of earlier card payments of the same card whose time is in the 30 minutes before this event": "f.card_30m",
    "the largest amount among the earlier card payments of the same card whose time is in the 120 minutes before this event, the current event also counting": "f.card_max_120m",
    "the number of earlier mfs cash-outs of the same customer whose time is in the 60 minutes before this event": "f.cash_count_60m",
    "the sum of the amount over the earlier transfers or logins of the same customer whose time is in the 60 minutes before this event": "f.cust_amt_60m",
    "the number of earlier transfers or mfs cash-outs of the same device whose amount is at_least 10000 whose time is in the 60 minutes before this event": "f.dev_big_60m",
    "the number of earlier logins of the same device that failed whose time is in the 30 minutes before this event": "f.dev_fail_30m",
    "the number of different customers among the earlier logins or transfers of the same device whose time is in the 60 minutes before this event": "f.dev_people_60m",
    "the number of different devices among the earlier logins of the same customer whose time is in the 60 minutes before this event": "f.devices_60m",
    "the number of earlier failed logins of the same customer whose time is in the 25 minutes before this event": "f.failed_25m",
    "the memo of the latest earlier transfer of the same account": "f.last_memo",
    "the reset method of the latest earlier password reset of the same customer": "f.last_reset_method",
    "the whole minutes from the latest earlier device change of the same customer to this event": "f.mins_since_device_change",
    "the whole minutes from the latest earlier failed login of the same customer to this event": "f.mins_since_fail",
    "the whole minutes from the latest earlier successful login of the same customer to this event": "f.mins_since_login",
    f"the whole minutes from the latest earlier {OUT} of the same account to this event": "f.mins_since_out",
    "the whole minutes from the latest earlier sim swap of the same customer to this event": "f.mins_since_sim_swap",
    "the new device of the latest earlier device change of the same customer": "f.new_device",
    f"the number of earlier {OUT} of the same account whose time is in the 60 minutes before this event": "f.out_cnt_60m",
    "the sum of the amount over the earlier transfers of the same account to payees never paid before whose time is in the 90 minutes before this event": "f.out_new_sum_90m",
    "the number of different sending accounts among the earlier transfers to the same payee account whose time is in the 15 minutes before this event, the current event also counting": "f.senders_15m",
    "the number of earlier card payments of the same card whose amount is no_more_than 100 whose time is in the 10 minutes before this event": "f.small_card_10m",
    "the largest amount among the earlier transfers of the same account whose time is in the 60 minutes before this event": "f.tr_max_60m",
    "the number of earlier mfs cash-outs of the same account whose time is in the 10 minutes before this event": "f.cashouts_10m",
    "the largest amount among the earlier mfs cash-outs of the same account whose time is in the 45 minutes before this event": "f.cash_max_45m",
}


class BindingProbes(unittest.TestCase):
    def test_probes(self):
        for phrase, want in probes.items():
            with self.subTest(phrase=phrase):
                self.assertEqual(bind(phrase), want)


if __name__ == "__main__":
    unittest.main()
