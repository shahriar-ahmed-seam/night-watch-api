import json
import unittest
from copy import deepcopy
from unittest.mock import patch

from night_watch.compiler import compile_ruleset
from night_watch.facts import History
from night_watch.ledger import transition
from night_watch.rule_contract import CompilationError, validate_rule

from check_grammar import DEFAULT_FIXTURE, check_case
from test_http import bill, event, start


VALID = {
    "when": {"all": [
        {"fact": "counterparty.is_new", "op": "eq", "value": 1},
        {"fact": "f.out_count_17m", "op": "is_missing"},
        {"fact": "event.memo", "op": "in", "value": ["নগদ", "Cash"]},
    ]},
    "then": {"decision": "HOLD", "reason": "MULE_ACTIVITY"},
    "stop": False,
}


class ContractTests(unittest.TestCase):
    def test_validate_preserves_types_and_copies_translator_data(self):
        raw = deepcopy(VALID)
        candidate = {
            "rules": [{"id": "R-1", "priority": 10, "enabled": True, "text": "test phrase"}],
        }
        result = compile_ruleset(candidate, translate=lambda _: raw)
        self.assertEqual(result["keys"], ["counterparty.is_new", "event.memo", "f.out_count_17m"])
        self.assertEqual(result["rules"][0]["id"], "R-1")
        self.assertFalse(result["rules"][0]["then"]["freeze"])
        self.assertIs(type(result["rules"][0]["when"]["all"][0]["value"]), int)
        raw["when"]["all"][2]["value"].clear()
        self.assertEqual(result["rules"][0]["when"]["all"][2]["value"], ["নগদ", "Cash"])

    def test_invalid_trees_are_rejected_before_evaluation(self):
        cyclic = {}
        cyclic["not"] = cyclic
        cases = [
            {"stop": 1},
            {"when": {"all": [], "any": []}},
            {"when": {"all": {}}},
            {"when": cyclic},
            {"when": {"fact": "event.amount", "op": "gte", "value": True}},
            {"when": {"fact": "event.memo", "op": "contains_any", "value": [1]}},
            {"when": {"fact": "event.amount", "op": "bogus", "value": 1}},
            {"when": {"fact": "event.amount", "op": "eq"}},
            {"when": {"fact": "", "op": "is_missing"}},
            {"then": {"decision": "HOLD", "reason": "INSUFFICIENT_FUNDS"}},
            {"then": {"decision": "HOLD", "reason": "NONE", "freeze": True}},
            {"id": "TranslatorCannotAssignIDs"},
        ]
        for override in cases:
            with self.subTest(keys=tuple(override)):
                with self.assertRaises(CompilationError):
                    validate_rule({**VALID, **override})

    def test_failed_translator_update_preserves_live_program(self):
        session = "adapter"
        history = History()
        opening = start(session, decision="HOLD")
        ledger, initial = transition(None, opening, history)
        self.assertEqual(initial.status, 200)
        incoming = event(session, 2, "RULES_UPDATE", rules={
            "version": "replacement", "default": {"decision": "DECLINE", "reason": "NONE"},
            "rules": [{"id": "bad", "priority": 1, "enabled": True, "text": "synthetic"}],
        })
        with patch("night_watch.compiler.compile_text", return_value={**VALID, "stop": "false"}):
            after, reply = transition(ledger, incoming, history)
        self.assertEqual((reply.status, reply.body), (422, {"error": "COMPILATION_FAILED"}))
        self.assertEqual(after.program, ledger.program)
        self.assertEqual(after.default, ledger.default)
        _, debit = transition(after, bill(session, 3), history)
        self.assertEqual((debit.body["decision"], debit.body["balance_after"]), ("HOLD", 30))

    def test_all_hand_authored_witnesses_agree_with_their_expected_trees(self):
        fixture = json.loads(DEFAULT_FIXTURE.read_text(encoding="utf-8"))
        for case in fixture["cases"]:
            with self.subTest(case=case["name"]):
                check_case(case, translate=None)
