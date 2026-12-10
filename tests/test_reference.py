import os
import unittest

from night_watch.facts import History
from night_watch.ledger import transition

from reference_nights import ReferenceLedger, check_response, generated_night


class SerialReferenceTests(unittest.TestCase):
    def test_generated_nights(self):
        start = int(os.environ.get("NIGHT_WATCH_FIRST_SEED", "0"))
        count = int(os.environ.get("NIGHT_WATCH_SERIAL_NIGHTS", "128"))
        for seed in range(start, start + count):
            night = generated_night(seed, allow_gap=(seed % 4 == 0))
            oracle = ReferenceLedger(night)
            history = History()
            ledger = None
            for event in night.events:
                if event["seq"] in night.omitted:
                    continue
                reference = oracle.records.get(event.get("ref_seq"))
                ledger, reply = transition(ledger, event, history, reference[0] if reference else None)
                expected = oracle.apply(event)
                check_response(seed, event, reply.status, reply.body, expected)
                history.append(event)
            for account, balance in ledger.balances.items():
                self.assertEqual(balance, oracle.available(account), (seed, account))
