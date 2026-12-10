"""Blind compiler score. Report-only unless NIGHT_WATCH_BLIND_REQUIRED=1.

    python -m unittest tests.test_blind -v
"""

import os
import unittest
from collections import Counter

from night_watch.compiler import CompilationError, compile_text
from tests import blind_rules, blind_rules_2, blind_rules_3
from tests.blind_rules import actual, expected

CASES = blind_rules.CASES + blind_rules_2.CASES + blind_rules_3.CASES


def score():
    passed, totals, failures = Counter(), Counter(), []
    for case in CASES:
        family, text = case[0], case[1]
        totals[family] += 1
        try:
            got = actual(compile_text(text))
        except CompilationError as exc:
            failures.append((family, "422", str(exc), text))
            continue
        if got == expected(case):
            passed[family] += 1
        else:
            failures.append((family, "wrong", got, text))
    return passed, totals, failures


class BlindCompilerScore(unittest.TestCase):
    def test_blind_set(self):
        passed, totals, failures = score()
        lines = [f"blind compiler score: {sum(passed.values())}/{sum(totals.values())}"]
        lines += [f"  {family:9} {passed[family]}/{totals[family]}" for family in sorted(totals)]
        lines += [f"  FAIL [{family}] {kind}: {detail} :: {text[:80]}"
                  for family, kind, detail, text in failures]
        print("\n" + "\n".join(lines))
        if os.environ.get("NIGHT_WATCH_BLIND_REQUIRED") == "1":
            self.assertFalse(failures)


if __name__ == "__main__":
    unittest.main()
