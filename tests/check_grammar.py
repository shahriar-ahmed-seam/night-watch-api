"""Check a local rule translator against hand-authored outcomes and fact witnesses."""

import argparse
import importlib
import json
from pathlib import Path

from night_watch.compiler import compile_ruleset, compile_text
from night_watch.evaluator import dependencies, matches
from night_watch.rule_contract import CompilationError, validate_rule


DEFAULT_FIXTURE = Path(__file__).with_name("fixtures") / "grammar_handoff.json"


def verify_witnesses(tree, witnesses):
    for index, witness in enumerate(witnesses, 1):
        result = matches(tree["when"], witness["facts"])
        if result is not witness["matches"]:
            raise AssertionError(f"witness {index}: expected {witness['matches']}, got {result}")


def check_case(case, translate):
    expected = validate_rule(case["expected"])
    verify_witnesses(expected, case["witnesses"])
    if translate is None:
        return
    config = {"rules": [
        {"id": case["name"], "priority": 1, "enabled": True, "text": case["text"]},
    ]}
    program = compile_ruleset(config, translate=translate)
    actual = program["rules"][0]
    if actual["then"] != expected["then"] or actual["stop"] != expected["stop"]:
        raise AssertionError(f"wrong outcome or stop flag: {actual['then']} stop={actual['stop']}")
    expected_keys = sorted(set(dependencies(expected["when"])))
    if program["keys"] != expected_keys:
        raise AssertionError(f"expected fact dependencies {expected_keys}, got {program['keys']}")
    verify_witnesses(actual, case["witnesses"])


def load_translator(spec):
    if spec is None:
        return compile_text
    module, separator, function = spec.partition(":")
    if not separator or not module or not function:
        raise ValueError("Use module:function for the translator")
    fn = getattr(importlib.import_module(module), function)
    if not callable(fn):
        raise ValueError("The translator must be callable")
    return fn


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fixture", type=Path, default=DEFAULT_FIXTURE)
    parser.add_argument("--translator", help="Local Python callable in module:function format")
    parser.add_argument("--case", action="append", help="Limit the check to a case name. Repeat as needed.")
    parser.add_argument("--fixtures-only", action="store_true", help="Check the hand-authored expectations")
    args = parser.parse_args()
    cases = json.loads(args.fixture.read_text(encoding="utf-8"))["cases"]
    if args.case:
        missing = set(args.case) - {case["name"] for case in cases}
        if missing:
            parser.error(f"unknown cases: {', '.join(sorted(missing))}")
        cases = [case for case in cases if case["name"] in args.case]
    if not cases:
        parser.error("the fixture must contain at least one case")
    translator = None if args.fixtures_only else load_translator(args.translator)
    failed = 0
    for case in cases:
        try:
            check_case(case, translator)
        except (AssertionError, CompilationError) as exc:
            failed += 1
            print(f"FAIL {case['name']}: {exc}")
        else:
            print(f"PASS {case['name']}")
    print(f"{len(cases) - failed}/{len(cases)} cases passed")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
