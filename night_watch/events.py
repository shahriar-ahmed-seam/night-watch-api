import json
import re
from datetime import date, datetime


class InvalidEvent(ValueError):
    pass


SURROGATE = re.compile("[\ud800-\udfff]")


def timestamp(value):
    if type(value) is not str or not re.fullmatch(
        r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}\+06:00", value
    ):
        raise InvalidEvent("INVALID_FIELD")
    try:
        return datetime.fromisoformat(value)
    except ValueError as exc:
        raise InvalidEvent("INVALID_FIELD") from exc


def local_date(value):
    if type(value) is not str or not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value):
        raise InvalidEvent("INVALID_FIELD")
    try:
        return date.fromisoformat(value)
    except ValueError as exc:
        raise InvalidEvent("INVALID_FIELD") from exc


def positive(value):
    return type(value) is int and value > 0


def nonnegative(value):
    return type(value) is int and value >= 0


def project(value, schema):
    if type(value) is not dict:
        raise InvalidEvent("INVALID_FIELD")
    result = {}
    for key, rule in schema.items():
        optional = key == "memo"
        nullable = optional or key == "first_seen"
        if key not in value:
            if optional:
                continue
            raise InvalidEvent("MISSING_FIELD")
        item = value[key]
        if item is None and not nullable:
            raise InvalidEvent("MISSING_FIELD")
        result[key] = item if item is None else checked(item, rule)
    return result


def checked(value, rule):
    if isinstance(rule, dict):
        return project(value, rule)
    if isinstance(rule, list):
        if type(value) is not list:
            raise InvalidEvent("INVALID_FIELD")
        return [checked(item, rule[0]) for item in value]
    if isinstance(rule, tuple):
        valid = type(value) is str and value in rule
    elif rule is str:
        valid = type(value) is str and SURROGATE.search(value) is None
    elif rule in (int, bool, dict):
        valid = type(value) is rule
    else:
        valid = bool(rule(value))
    if not valid:
        raise InvalidEvent("INVALID_FIELD")
    return value


CUSTOMER = {
    "id": str,
    "segment": ("STUDENT", "SALARIED", "BUSINESS", "ELDERLY", "EXPAT_FAMILY", "GENERAL"),
    "age_band": ("18-25", "26-35", "36-45", "46-59", "60+"),
    "account_age_days": nonnegative,
    "last_active_days": nonnegative,
    "avg_monthly_out": nonnegative,
    "home_geo": str,
}
PAYEE = {"account_id": str, "bank": str, "name": str}
MONEY = {"customer": CUSTOMER, "account_id": str, "amount": positive}
MONEY_IN = {"SALARY_CREDIT", "REMITTANCE_IN"}
MONEY_OUT = {"TRANSFER", "MFS_CASHOUT", "CARD_TXN", "BILL_PAY"}
CONFIG = {
    "night_start": timestamp,
    "night_end": timestamp,
    "hold_capacity_per_hour": nonnegative,
    "gap_timeout_ms": positive,
    "accounts": [{"account_id": str, "customer_id": str, "balance": int}],
    "rules": dict,
}
EVENTS = {
    "SESSION_START": {"config": CONFIG},
    "SESSION_END": {},
    "RULES_UPDATE": {"rules": dict},
    "ANALYST_VERDICT": {"ref_seq": positive, "verdict": ("FRAUD", "LEGIT")},
    "LOGIN": {"customer": CUSTOMER, "device_id": str, "geo": str, "success": bool},
    "DEVICE_CHANGE": {"customer": CUSTOMER, "old_device_id": str, "new_device_id": str},
    "SIM_SWAP": {"customer": CUSTOMER},
    "PASSWORD_RESET": {"customer": CUSTOMER, "device_id": str, "method": str},
    "BENEFICIARY_ADD": {"customer": CUSTOMER, "beneficiary": PAYEE},
    "TRANSFER": {
        **MONEY,
        "rail": ("NPSB", "BEFTN", "RTGS", "INTERNAL"),
        "device_id": str,
        "geo": str,
        "counterparty": {**PAYEE, "first_seen": local_date},
        "memo": str,
    },
    "MFS_CASHOUT": {**MONEY, "agent_id": str, "geo": str, "memo": str},
    "CARD_TXN": {
        **MONEY,
        "card_id": str,
        "merchant": {"id": str, "category": str, "country": str},
        "entry_mode": ("ONLINE", "POS"),
    },
    "BILL_PAY": {**MONEY, "biller_category": str},
    "SALARY_CREDIT": {**MONEY, "source": str},
    "REMITTANCE_IN": {**MONEY, "source_country": str},
}
ENVELOPE = {
    "session_id": str, "seq": positive, "type": str, "ts": timestamp, "received_at": timestamp,
}


def reject_constant(value):
    raise ValueError(value)


def validate(raw):
    try:
        value = json.loads(raw, parse_constant=reject_constant)
    except (ValueError, RecursionError) as exc:
        raise InvalidEvent("MALFORMED_JSON") from exc
    if type(value) is not dict:
        raise InvalidEvent("MALFORMED_JSON")
    envelope = project(value, ENVELOPE)
    kind = envelope["type"]
    if kind not in EVENTS:
        raise InvalidEvent("UNKNOWN_TYPE")
    if envelope["received_at"] < envelope["ts"] or (kind == "SESSION_START" and envelope["seq"] != 1):
        raise InvalidEvent("INVALID_FIELD")
    fields = project(value, EVENTS[kind])
    if kind == "SESSION_START" and fields["config"]["night_end"] < fields["config"]["night_start"]:
        raise InvalidEvent("INVALID_FIELD")
    return {**envelope, **fields}


def encode(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=True, separators=(",", ":"))
