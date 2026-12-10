"""Bangla and Banglish handling: quoted literals stay exact, contains_any is NFC + lower-case.

The rule texts are English (Rule Language §1.7); Bangla appears in quoted open-text
values and in customers' memos. Nothing here adds fraud words of our own.
"""

import unicodedata
import unittest

from night_watch.compiler import compile_text
from night_watch.evaluator import compare, matches

BIKASH = "বিকাশ"
TAKA = "টাকা"


class BanglaLiterals(unittest.TestCase):
    def test_quoted_bangla_is_kept_byte_exact(self):
        rule = compile_text(f'If the memo is equal to "  {BIKASH} AND Cash, or {TAKA}  ", approve it with no '
                            "fraud reason, and keep checking the rest.")
        self.assertEqual(rule["when"], {"fact": "event.memo", "op": "eq", "value": f"  {BIKASH} AND Cash, or {TAKA}  "})

    def test_contains_any_with_bangla_and_banglish(self):
        rule = compile_text(f'If the memo contains any of these, ignoring case: "{BIKASH}", "Lottery", "jitsen", '
                            "hold it for the analysts as a social engineering scam and keep checking the rest.")
        self.assertEqual(rule["when"]["value"], [BIKASH, "Lottery", "jitsen"])
        for memo, hit in [
            (f"amar {BIKASH} number", True),
            ("LOTTERY JITSEN bhai", True),
            ("rent for december", False),
            (unicodedata.normalize("NFD", f"{BIKASH} e pathao"), True),  # decomposed vowel signs
        ]:
            with self.subTest(memo=memo):
                self.assertIs(matches(rule["when"], {"event.memo": memo}), hit)

    def test_eq_is_exact_without_normalisation(self):
        nfd = unicodedata.normalize("NFD", "ো")  # Bangla vowel sign O decomposes
        self.assertNotEqual(nfd, "ো")
        self.assertFalse(compare(nfd, "eq", "ো"))
        self.assertTrue(compare(nfd, "contains_any", ["ো"]))

    def test_bangla_digits_and_units_outside_quotes(self):
        rule = compile_text("If the amount is ৫০০০০ টাকা or more, decline it as an account takeover and don't "
                            "check any further rules.")
        self.assertEqual(rule["when"], {"fact": "event.amount", "op": "gte", "value": 50000})

    def test_bangla_inside_quotes_is_not_translated(self):
        rule = compile_text('If the memo is equal to "৫০০ টাকা", approve it with no fraud reason and keep '
                            "checking the rest.")
        self.assertEqual(rule["when"]["value"], "৫০০ টাকা")


if __name__ == "__main__":
    unittest.main()
