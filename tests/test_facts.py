import unittest
from datetime import datetime, timedelta
from types import SimpleNamespace

from night_watch.facts import BUILTINS, FEATURES, History, resolve


NOW = datetime.fromisoformat("2026-12-11T00:02:03+06:00")
PROFILE = {"id": "C-1", "home_geo": "Dhaka", "avg_monthly_out": 3}
PAYEE = {"account_id": "X-1", "first_seen": None}


def event(kind, seconds_ago=0, **overrides):
    fields = {
        "TRANSFER": {
            "account_id": "A-1", "amount": 100, "device_id": "D-1",
            "counterparty": PAYEE, "geo": "Dhaka",
        },
        "BILL_PAY": {"account_id": "A-1", "amount": 100},
        "CARD_TXN": {"account_id": "A-1", "amount": 100, "card_id": "card-1"},
        "MFS_CASHOUT": {"account_id": "A-1", "amount": 100, "agent_id": "agent-1"},
        "LOGIN": {"device_id": "D-1", "success": False},
        "PASSWORD_RESET": {"method": "SMS"},
        "DEVICE_CHANGE": {"new_device_id": "D-new"},
        "BENEFICIARY_ADD": {"beneficiary": {"account_id": "X-1"}},
    }
    return {
        "type": kind,
        "ts": (NOW - timedelta(seconds=seconds_ago)).isoformat(),
        "received_at": NOW.isoformat(),
        "customer": PROFILE,
        **fields.get(kind, {}),
        **overrides,
    }


# Expected values at the cutoff and with empty history. Inputs are defined
# independently of the runtime's feature registrations.
WINDOWS = {
    "agents_90m": (90, "MFS_CASHOUT", 2, 1),
    "bills_20m": (20, "BILL_PAY", 1, 0),
    "card_cnt_5m": (5, "CARD_TXN", 1, 0),
    "card_count_10m": (10, "CARD_TXN", 1, 0),
    "card_txn_15m": (15, "CARD_TXN", 1, 0),
    "card_30m": (30, "CARD_TXN", 1, 0),
    "card_max_120m": (120, "CARD_TXN", 200, 100),
    "card_max_30m": (30, "CARD_TXN", 200, None),
    "cash_count_60m": (60, "MFS_CASHOUT", 1, 0),
    "cash_max_45m": (45, "MFS_CASHOUT", 200, None),
    "cashouts_10m": (10, "MFS_CASHOUT", 1, 0),
    "cp_senders_30m": (30, "TRANSFER", 2, 1),
    "cust_amt_60m": (60, "TRANSFER", 200, 0),
    "dev_big_60m": (60, "TRANSFER", 1, 0),
    "dev_fail_30m": (30, "LOGIN", 1, 0),
    "dev_people_60m": (60, "LOGIN", 1, 0),
    "devices_60m": (60, "LOGIN", 1, 0),
    "failed_25m": (25, "LOGIN", 1, 0),
    "out_cnt_60m": (60, "TRANSFER", 1, 0),
    "out_new_sum_90m": (90, "TRANSFER", 200, 0),
    "out_sum_30m_inc": (30, "TRANSFER", 300, 100),
    "payers_60m": (60, "TRANSFER", 1, 0),
    "senders_15m": (15, "TRANSFER", 2, 1),
    "senders_to_cp_60m": (60, "TRANSFER", 2, 1),
    "small_card_10m": (10, "CARD_TXN", 1, 0),
    "tr_max_60m": (60, "TRANSFER", 200, None),
    **{f"failed_logins_{n}m": (n, "LOGIN", 1, 0) for n in (20, 30, 45, 60)},
    **{f"out_count_{n}m": (n, "TRANSFER", 1, 0) for n in (10, 15, 20, 25, 30)},
    **{f"out_sum_{n}m": (n, "TRANSFER", 200, 0) for n in (15, 30, 60, 90)},
}

LATEST = {
    "last_memo": ("TRANSFER", {"memo": "latest"}, "latest"),
    "last_out_memo": ("MFS_CASHOUT", {"memo": "latest"}, "latest"),
    "last_reset_method": ("PASSWORD_RESET", {"method": "Other"}, "Other"),
    "mins_since_device_change": ("DEVICE_CHANGE", {}, 2),
    "mins_since_fail": ("LOGIN", {"success": False}, 2),
    "mins_since_login": ("LOGIN", {"success": True}, 2),
    "mins_since_out": ("BILL_PAY", {}, 2),
    "mins_since_reset": ("PASSWORD_RESET", {}, 2),
    "mins_since_sim_swap": ("SIM_SWAP", {}, 2),
    "new_device": ("DEVICE_CHANGE", {"new_device_id": "D-2"}, "D-2"),
}


def window_history_event(name, kind, seconds_ago):
    overrides = {}
    if kind != "LOGIN":
        overrides["amount"] = 200
    if name == "dev_big_60m":
        overrides["amount"] = 10000
    if name == "small_card_10m":
        overrides["amount"] = 100
    if name == "agents_90m":
        overrides["agent_id"] = "agent-2"
    if name in {"cp_senders_30m", "senders_15m", "senders_to_cp_60m", "payers_60m"}:
        overrides["account_id"] = "A-2"
        overrides["customer"] = {**PROFILE, "id": "C-2"}
    return event(kind, seconds_ago, **overrides)


class FactTests(unittest.TestCase):
    def get(self, name, current, history=()):
        key = f"f.{name}"
        return resolve([key], current, None, History(history))[key]

    def test_every_window_at_boundary_and_empty(self):
        self.assertEqual(set(FEATURES), set(WINDOWS) | set(LATEST))
        for name, (minutes, past_kind, included, empty) in WINDOWS.items():
            current = event(past_kind if past_kind in {"CARD_TXN", "MFS_CASHOUT"} else "TRANSFER")
            cutoff = minutes * 60
            with self.subTest(feature=name):
                self.assertEqual(self.get(name, current), empty)
                for age, expected in ((cutoff - 1, included), (cutoff, included), (cutoff + 1, empty)):
                    self.assertEqual(
                        self.get(name, current, [window_history_event(name, past_kind, age)]),
                        expected, age,
                    )

    def test_latest_and_elapsed_round_down(self):
        current = event("TRANSFER")
        for name, (kind, fields, expected) in LATEST.items():
            with self.subTest(feature=name):
                self.assertIsNone(self.get(name, current))
                prior = [event(kind, 300, **fields), event(kind, 179, **fields)]
                self.assertEqual(self.get(name, current, prior), expected)
        self.assertIsNone(self.get("last_memo", current, [
            event("TRANSFER", 120, memo="old"), event("TRANSFER", 60),
        ]))
        self.assertEqual(self.get("last_out_memo", current, [
            event("TRANSFER", 120, memo="old"), event("MFS_CASHOUT", 60, memo=""),
        ]), "")

    def test_keys_filters_and_distinct_values(self):
        transfer = event("TRANSFER")
        cashout = event("MFS_CASHOUT")
        card = event("CARD_TXN")
        other_customer = {**PROFILE, "id": "C-2"}
        cases = [
            ("cash_count_60m", transfer, [event("MFS_CASHOUT", 10, account_id="A-2")], 1),
            ("cashouts_10m", transfer, [event("MFS_CASHOUT", 10, account_id="A-2")], 0),
            ("card_count_10m", transfer, [event("CARD_TXN", 10)], None),
            ("card_count_10m", card, [event("CARD_TXN", 10, card_id="other")], 0),
            ("dev_big_60m", transfer, [event("TRANSFER", 11, amount=9999),
                                       event("TRANSFER", 10, amount=10000, device_id="D-2")], 0),
            ("failed_logins_45m", transfer, [event("LOGIN", 11, customer=other_customer),
                                            event("LOGIN", 10, success=True)], 0),
            ("cust_amt_60m", transfer, [event("LOGIN", 10)], 0),
            ("out_new_sum_90m", transfer, [event("TRANSFER", 10, counterparty={
                **PAYEE, "first_seen": "2026-12-10",
            })], 0),
            ("agents_90m", cashout, [event("MFS_CASHOUT", 11), event("MFS_CASHOUT", 10)], 1),
            ("agents_90m", cashout, [event("MFS_CASHOUT", 11, agent_id="AGENT-1")], 2),
            ("agents_90m", transfer, [event("MFS_CASHOUT", 11)], 1),
            ("payers_60m", transfer, [event("TRANSFER", 10, counterparty={
                **PAYEE, "account_id": "X-2",
            })], 0),
            ("small_card_10m", card, [event("CARD_TXN", 10, amount=101)], 0),
            ("out_count_10m", transfer, [
                event(kind, seconds_ago)
                for seconds_ago, kind in enumerate(
                    ("SALARY_CREDIT", "BILL_PAY", "CARD_TXN", "TRANSFER", "MFS_CASHOUT"), 1
                )
            ][::-1], 4),
        ]
        for key, current, past, expected in cases:
            with self.subTest(key=key, past=past):
                self.assertEqual(self.get(key, current, past), expected)

    def test_builtins_and_missing_event_fields(self):
        ledger = SimpleNamespace(balances={"A-1": 190}, fraud_payees={"X-1": True})
        known = {**PAYEE, "first_seen": "2026-12-10"}
        history = History([
            event("BENEFICIARY_ADD", 179),
            event("BENEFICIARY_ADD", 119, beneficiary={"account_id": "X-2"}),
            event("BENEFICIARY_ADD", 59, customer={**PROFILE, "id": "C-2"}),
        ])
        transfer = event("TRANSFER", amount=1, counterparty=known, memo="")
        self.assertEqual(resolve(BUILTINS, transfer, ledger, history), {
            "account.balance": 190,
            "txn.hour": 0,
            "txn.geo_is_home": True,
            "txn.amount_pct_of_monthly_avg": 33,
            "counterparty.is_new": False,
            "counterparty.first_seen_days": 1,
            "counterparty.confirmed_fraud": True,
            "counterparty.mins_since_beneficiary_add": 2,
        })
        unknown = ["event.memo", "event.card_id", "event.received_at", "f.out_count_12m"]
        self.assertEqual(resolve(unknown, transfer, ledger, history), dict.fromkeys(unknown) | {"event.memo": ""})
        self.assertEqual(resolve(BUILTINS, event("LOGIN"), ledger, history), dict.fromkeys(BUILTINS))
        keys = {"txn.geo_is_home", "counterparty.is_new", "txn.amount_pct_of_monthly_avg"}
        bill = event("BILL_PAY", amount=2**69, customer={**PROFILE, "avg_monthly_out": 0})
        self.assertEqual(resolve(keys, bill, ledger, history), {
            "txn.geo_is_home": None, "counterparty.is_new": None,
            "txn.amount_pct_of_monthly_avg": 2**69 * 100,
        })
