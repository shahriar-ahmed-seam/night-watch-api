import unittest
from types import SimpleNamespace

from night_watch.compiler import compile_ruleset, compile_text
from night_watch.evaluator import compare, dependencies, evaluate, matches
from night_watch.facts import History

from test_facts import event


class EvaluationTests(unittest.TestCase):
    def test_outcome_first_stop_and_either_scope(self):
        first = compile_text(
            "Decline it as card testing and don't check any further rules "
            "when the amount is more than 5 Taka."
        )
        self.assertTrue(first["stop"])
        self.assertTrue(matches(first["when"], {"event.amount": 6}))
        scoped = compile_text(
            "If either the amount is more than 5 Taka or the amount is less than 2 Taka, "
            "and the available balance is more than 20 Taka, decline it as card testing, "
            "and don't check any further rules."
        )
        self.assertFalse(matches(scoped["when"], {"event.amount": 6, "account.balance": 4}))
        self.assertTrue(matches(scoped["when"], {"event.amount": 1, "account.balance": 21}))

    def test_operator_truth_table(self):
        large = 2**70
        cases = [
            (7, "eq", 7, True), ("7", "eq", 7, False), (True, "eq", 1, False),
            ("X ", "eq", "X", False), ("É", "eq", "E\u0301", False),
            ("X", "neq", "x", True), (False, "neq", 1, False), (7, "neq", 7, False),
            (large + 1, "gt", large, True), (large, "gt", large, False),
            (True, "gt", 0, False), (5, "gte", True, False), (large, "gte", large, True),
            (-11, "lt", -10, True), (8, "lt", 8, False), ("7", "lt", 8, False),
            (8, "lte", 8, True), (9, "lte", 8, False),
            (True, "in", [1, True], True), (True, "in", [1], False),
            ("", "in", [""], True), ("x", "in", [], False),
            (1, "not_in", [True], True), (1, "not_in", [True, 1], False),
            (1, "not_in", [], True), (1, "not_in", "1", False),
            ("E\u0301CLAIR", "contains_any", ["écl"], True),
            ("বড়", "contains_any", ["ড\u09bc"], True),
            ("", "contains_any", [""], True), ("present", "contains_any", [], False),
            (1, "contains_any", ["1"], False),
            (None, "is_missing", "ignored", True), ("", "is_missing", None, False),
            (False, "is_missing", None, False), (0, "is_missing", None, False),
        ]
        for actual, op, expected, result in cases:
            with self.subTest(actual=actual, operator=op, expected=expected):
                self.assertIs(compare(actual, op, expected), result)
        for op in ("eq", "neq", "gt", "gte", "lt", "lte", "in", "not_in", "contains_any"):
            with self.subTest(operator=op):
                self.assertIs(compare(None, op, None), False)

    def test_nested_conditions_keep_two_valued_logic(self):
        tree = {"all": [
            {"any": [{"fact": "event.amount", "op": "eq", "value": 4}, {"any": []}]},
            {"not": {"fact": "unknown.score", "op": "neq", "value": 8}},
            {"all": []},
        ]}
        self.assertTrue(matches(tree, {"event.amount": 4}))
        self.assertFalse(matches(tree, {"event.amount": 5}))
        self.assertFalse(matches(tree, {"event.amount": 4, "unknown.score": 9}))
        self.assertEqual(set(dependencies(tree)), {"event.amount", "unknown.score"})

    def test_order_stop_aggregation_and_fact_reporting(self):
        def rule(rule_id, decision, reason, condition, *, stop=False, freeze=False):
            return {
                "id": rule_id, "when": condition, "stop": stop,
                "then": {"decision": decision, "reason": reason, "freeze": freeze},
            }

        cap = {"fact": "account.balance", "op": "gt", "value": 99}
        amount = {"fact": "event.amount", "op": "gt", "value": 99}
        rules = [
            rule("failed-stop", "DECLINE", "CARD_TESTING", {"any": []}, stop=True, freeze=True),
            rule("first", "APPROVE", "NONE", {"all": []}),
            rule("second", "HOLD", "ACCOUNT_TAKEOVER", {"any": [cap, amount]}),
            rule("third", "DECLINE", "ACCOUNT_TAKEOVER", amount, stop=True, freeze=True),
            rule("unvisited", "DECLINE", "DORMANT_REACTIVATION",
                 {"fact": "f.last_memo", "op": "is_missing"}),
            rule("unknown", "DECLINE", "MULE_ACTIVITY",
                 {"fact": "f.out_count_12m", "op": "is_missing"}),
        ]
        keys = sorted({key for item in rules for key in dependencies(item["when"])})
        ledger = SimpleNamespace(
            balances={"A-1": 200},
            default={"decision": "DECLINE", "reason": "DORMANT_REACTIVATION"},
            program={"rules": rules, "keys": keys},
        )
        result = evaluate(ledger, event("BILL_PAY"), History())
        self.assertEqual(result.decision, "DECLINE")
        self.assertEqual(result.matched_rules, ["first", "second", "third"])
        self.assertEqual(result.reasons, ["ACCOUNT_TAKEOVER"])
        self.assertTrue(result.freeze)
        self.assertEqual(result.facts, {"account.balance": 200, "f.last_memo": None})

    def test_compile_order_and_disabled_dependencies(self):
        amount = "If the amount is more than 200 Taka, hold it as card testing, and keep checking the rest."
        balance = (
            "If the available balance is more than 300 Taka, decline it as card testing, "
            "and don't check any further rules."
        )
        program = compile_ruleset({"rules": [
            {"id": "b", "priority": 5, "enabled": True, "text": amount},
            {"id": "a", "priority": 5, "enabled": True, "text": amount},
            {"id": "after", "priority": 50, "enabled": True, "text": amount},
            {"id": "disabled", "priority": 0, "enabled": False, "text": balance},
            {"id": "first", "priority": 2, "enabled": True, "text": amount},
        ]})
        self.assertEqual([item["id"] for item in program["rules"]], ["first", "a", "b", "after"])
        self.assertEqual(program["keys"], ["event.amount"])
        ledger = SimpleNamespace(
            program=program, default={"decision": "APPROVE", "reason": "NONE"},
        )
        result = evaluate(ledger, event("BILL_PAY"), History())
        self.assertEqual((result.decision, result.reasons, result.matched_rules), ("APPROVE", ["NONE"], []))
