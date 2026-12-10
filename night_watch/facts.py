from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta

from .events import EVENTS, MONEY_OUT


def path_value(record, path):
    for part in path.split("."):
        if not isinstance(record, dict):
            return None
        record = record.get(part)
    return record


def schema_paths(schema, prefix=""):
    for key, value in schema.items():
        path = f"{prefix}{key}"
        if isinstance(value, dict):
            yield from schema_paths(value, f"{path}.")
        else:
            yield f"event.{path}"


EVENT_FACTS = frozenset(
    path for kind, schema in EVENTS.items() if kind not in {"SESSION_START", "RULES_UPDATE"}
    for path in schema_paths(schema)
) | {"event.type"}

BUILTINS = {
    "account.balance", "txn.hour", "txn.geo_is_home", "txn.amount_pct_of_monthly_avg",
    "counterparty.is_new", "counterparty.first_seen_days", "counterparty.confirmed_fraud",
    "counterparty.mins_since_beneficiary_add",
}

ACCOUNT = "account_id"
CUSTOMER = "customer.id"
CARD = "card_id"
DEVICE = "device_id"
PAYEE = "counterparty.account_id"
GROUPS = (ACCOUNT, CUSTOMER, CARD, DEVICE, PAYEE)
OUTGOING = frozenset(MONEY_OUT)
CARDS = {"CARD_TXN"}
CASHOUT = {"MFS_CASHOUT"}
TRANSFERS = {"TRANSFER"}
LOGINS = {"LOGIN"}


def failed(event):
    return event.get("success") is False


def succeeded(event):
    return event.get("success") is True


@dataclass(frozen=True)
class Feature:
    kind: str
    types: set[str] | frozenset[str]
    key: str
    minutes: int | None = None
    field: str = "amount"
    include_current: bool = False
    predicate: Callable[[dict], bool] | None = None


FEATURES = {
    "agents_90m": Feature("distinct", CASHOUT, ACCOUNT, 90, "agent_id", True),
    "bills_20m": Feature("count", {"BILL_PAY"}, ACCOUNT, 20),
    "card_cnt_5m": Feature("count", CARDS, CARD, 5),
    "card_count_10m": Feature("count", CARDS, CARD, 10),
    "card_txn_15m": Feature("count", CARDS, CARD, 15),
    "card_30m": Feature("count", CARDS, CARD, 30),
    "card_max_120m": Feature("max", CARDS, CARD, 120, include_current=True),
    "card_max_30m": Feature("max", CARDS, CARD, 30),
    "cash_count_60m": Feature("count", CASHOUT, CUSTOMER, 60),
    "cash_max_45m": Feature("max", CASHOUT, ACCOUNT, 45),
    "cashouts_10m": Feature("count", CASHOUT, ACCOUNT, 10),
    "cp_senders_30m": Feature("distinct", TRANSFERS, PAYEE, 30, ACCOUNT, True),
    "cust_amt_60m": Feature("sum", TRANSFERS | LOGINS, CUSTOMER, 60),
    "dev_big_60m": Feature(
        "count", TRANSFERS | CASHOUT, DEVICE, 60, predicate=lambda event: event["amount"] >= 10000
    ),
    "dev_fail_30m": Feature("count", LOGINS, DEVICE, 30, predicate=failed),
    "dev_people_60m": Feature("distinct", LOGINS | TRANSFERS, DEVICE, 60, CUSTOMER),
    "devices_60m": Feature("distinct", LOGINS, CUSTOMER, 60, DEVICE),
    "failed_25m": Feature("count", LOGINS, CUSTOMER, 25, predicate=failed),
    "last_memo": Feature("latest", TRANSFERS, ACCOUNT, field="memo"),
    "last_out_memo": Feature("latest", TRANSFERS | CASHOUT, ACCOUNT, field="memo"),
    "last_reset_method": Feature("latest", {"PASSWORD_RESET"}, CUSTOMER, field="method"),
    "mins_since_device_change": Feature("elapsed", {"DEVICE_CHANGE"}, CUSTOMER),
    "mins_since_fail": Feature("elapsed", LOGINS, CUSTOMER, predicate=failed),
    "mins_since_login": Feature("elapsed", LOGINS, CUSTOMER, predicate=succeeded),
    "mins_since_out": Feature("elapsed", OUTGOING, ACCOUNT),
    "mins_since_reset": Feature("elapsed", {"PASSWORD_RESET"}, CUSTOMER),
    "mins_since_sim_swap": Feature("elapsed", {"SIM_SWAP"}, CUSTOMER),
    "new_device": Feature("latest", {"DEVICE_CHANGE"}, CUSTOMER, field="new_device_id"),
    "out_cnt_60m": Feature("count", OUTGOING, ACCOUNT, 60),
    "out_new_sum_90m": Feature(
        "sum", TRANSFERS, ACCOUNT, 90,
        predicate=lambda event: path_value(event, "counterparty.first_seen") is None,
    ),
    "out_sum_30m_inc": Feature("sum", OUTGOING, ACCOUNT, 30, include_current=True),
    "payers_60m": Feature("distinct", TRANSFERS, PAYEE, 60, ACCOUNT),
    "senders_15m": Feature("distinct", TRANSFERS, PAYEE, 15, ACCOUNT, True),
    "senders_to_cp_60m": Feature("distinct", TRANSFERS, PAYEE, 60, ACCOUNT, True),
    "small_card_10m": Feature("count", CARDS, CARD, 10, predicate=lambda event: event["amount"] <= 100),
    "tr_max_60m": Feature("max", TRANSFERS, ACCOUNT, 60),
    **{f"failed_logins_{n}m": Feature("count", LOGINS, CUSTOMER, n, predicate=failed)
       for n in (20, 30, 45, 60)},
    **{f"out_count_{n}m": Feature("count", OUTGOING, ACCOUNT, n) for n in (10, 15, 20, 25, 30)},
    **{f"out_sum_{n}m": Feature("sum", OUTGOING, ACCOUNT, n) for n in (15, 30, 60, 90)},
}
REPORTED_FACTS = BUILTINS | {f"f.{name}" for name in FEATURES}


class History:
    def __init__(self, events=()):
        self.index = {key: defaultdict(list) for key in GROUPS}
        for event in events:
            self.append(event)

    def append(self, event):
        entry = (datetime.fromisoformat(event["ts"]), event)
        for key in GROUPS:
            value = path_value(event, key)
            if value is not None:
                self.index[key][type(value), value].append(entry)

    def matching(self, feature, event, now):
        value = path_value(event, feature.key)
        earliest = None if feature.minutes is None else now - timedelta(minutes=feature.minutes)

        def qualifies(item):
            return item["type"] in feature.types and (
                feature.predicate is None or feature.predicate(item)
            )

        if feature.include_current and qualifies(event):
            yield now, event
        for time, item in reversed(self.index[feature.key].get((type(value), value), ())):
            if earliest is not None and time < earliest:
                break
            if time <= now and qualifies(item):
                yield time, item

    def feature(self, feature, event, now):
        if path_value(event, feature.key) is None:
            return None
        matches = self.matching(feature, event, now)
        if feature.kind in {"latest", "elapsed"}:
            latest = next(matches, None)
            if latest is None:
                return None
            time, item = latest
            if feature.kind == "latest":
                return path_value(item, feature.field)
            return (now - time) // timedelta(minutes=1)
        if feature.kind == "count":
            return sum(1 for _ in matches)
        values = (path_value(item, feature.field) for _, item in matches)
        present = (value for value in values if value is not None)
        if feature.kind == "distinct":
            return len({(type(value), value) for value in present})
        if feature.kind == "sum":
            return sum(present)
        return max(present, default=None)


def resolve_builtin(key, event, now, ledger, history):
    if event["type"] not in MONEY_OUT:
        return None
    if key == "account.balance":
        return ledger.balances[event["account_id"]]
    if key == "txn.hour":
        return now.hour
    if key == "txn.geo_is_home":
        return None if "geo" not in event else event["geo"] == event["customer"]["home_geo"]
    if key == "txn.amount_pct_of_monthly_avg":
        return event["amount"] * 100 // max(1, event["customer"]["avg_monthly_out"])
    if event["type"] != "TRANSFER":
        return None
    payee = event["counterparty"]
    seen = payee["first_seen"]
    if key == "counterparty.is_new":
        return seen is None
    if key == "counterparty.first_seen_days":
        return None if seen is None else (now.date() - datetime.fromisoformat(seen).date()).days
    if key == "counterparty.confirmed_fraud":
        return payee["account_id"] in ledger.fraud_payees
    feature = Feature(
        "elapsed", {"BENEFICIARY_ADD"}, CUSTOMER,
        predicate=lambda item: item["beneficiary"]["account_id"] == payee["account_id"],
    )
    return history.feature(feature, event, now)


def resolve(keys, event, ledger, history):
    now = datetime.fromisoformat(event["ts"])
    values = {}
    for key in keys:
        if key in EVENT_FACTS:
            values[key] = path_value(event, key.removeprefix("event."))
        elif key in BUILTINS:
            values[key] = resolve_builtin(key, event, now, ledger, history)
        elif key.startswith("f.") and key[2:] in FEATURES:
            values[key] = history.feature(FEATURES[key[2:]], event, now)
        else:
            values[key] = None
    return values
