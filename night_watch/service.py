import asyncio
import json
import logging
import time
from dataclasses import dataclass

from .events import MONEY_IN, MONEY_OUT, encode
from .facts import History
from .ledger import Ledger, Reply, error, internal_recipient, transition

log = logging.getLogger(__name__)


@dataclass
class Pending:
    event: dict
    payload: str
    arrival: float
    reply: asyncio.Future[Reply]
    admission: asyncio.Future | None = None


def payload_identity(event):
    return encode({key: value for key, value in event.items() if key != "received_at"})


def replay(saved, identity):
    if saved is None:
        return error("STALE_SEQ", 409)
    previous, reply = saved
    return reply if payload_identity(json.loads(previous)) == identity else error("PAYLOAD_MISMATCH", 409)


class Session:
    def __init__(
        self, session_id, journal, on_end, next_seq=1, ledger: Ledger | None = None, events=(), ended=False
    ):
        self.id = session_id
        self.journal = journal
        self.on_end = on_end
        self.next_seq = next_seq
        self.ledger = ledger
        self.history = History(events)
        self.pending: dict[int, Pending] = {}
        self.changed = asyncio.Event()
        self.worker: asyncio.Task | None = None
        self.failed = False
        self.ended = ended

    def recover_pending(self, payload, arrival):
        event = json.loads(payload)
        future = asyncio.get_running_loop().create_future()
        self.pending[event["seq"]] = Pending(event, payload, arrival, future)

    def start_worker(self):
        if self.pending and (self.worker is None or self.worker.done()):
            self.worker = asyncio.create_task(self.drain())

    def gap_deadline(self, seq):
        arrivals = [item.arrival for number, item in self.pending.items() if number > seq]
        if not arrivals or self.ledger is None:
            return None
        return min(arrivals) + self.ledger.gap_ms / 1000

    async def submit(self, event, arrival):
        if self.failed:
            return error("INTERNAL_ERROR", 500)
        seq = event["seq"]
        if event["type"] in MONEY_IN | MONEY_OUT:
            accounts = self.ledger.balances if self.ledger is not None else {}
            recipient = internal_recipient(event)
            if event["account_id"] not in accounts or (recipient is not None and recipient not in accounts):
                return error("UNKNOWN_ACCOUNT")
        payload = encode(event)
        identity = payload_identity(event)
        if seq < self.next_seq:
            saved = await self.journal.run(self.journal.lookup, self.id, seq)
            return replay(saved, identity)
        if seq in self.pending:
            pending = self.pending[seq]
            if payload_identity(pending.event) != identity:
                return error("PAYLOAD_MISMATCH", 409)
        else:
            if self.ended:
                return error("INVALID_FIELD")
            deadline = self.gap_deadline(seq)
            if deadline is not None and arrival >= deadline:
                return error("STALE_SEQ", 409)
            loop = asyncio.get_running_loop()
            utc = time.time() + (arrival - time.monotonic())
            admission = self.journal.schedule(self.journal.admit, self.id, seq, payload, arrival, utc)
            pending = Pending(event, payload, arrival, loop.create_future(), admission)
            self.pending[seq] = pending
            self.changed.set()
            self.start_worker()
        return await asyncio.shield(pending.reply)

    async def drain(self):
        try:
            while self.pending:
                if self.ended:
                    remaining = list(self.pending.values())
                    self.pending.clear()
                    await asyncio.gather(
                        *(item.admission for item in remaining if item.admission is not None),
                        return_exceptions=True,
                    )
                    await self.journal.run(self.journal.drop_pending, self.id)
                    for item in remaining:
                        if not item.reply.done():
                            item.reply.set_result(error("INVALID_FIELD"))
                    break
                seq = min(self.pending)
                if seq > self.next_seq:
                    deadline = self.gap_deadline(self.next_seq)
                    assert deadline is not None
                    delay = deadline - time.monotonic()
                    if delay > 0:
                        self.changed.clear()
                        try:
                            await asyncio.wait_for(self.changed.wait(), delay)
                        except TimeoutError:
                            pass
                        continue

                pending = self.pending[seq]
                if pending.admission is not None:
                    await pending.admission
                referenced = None
                if pending.event["type"] == "ANALYST_VERDICT":
                    known = await self.journal.run(
                        self.journal.lookup, self.id, pending.event["ref_seq"]
                    )
                    if known is not None:
                        referenced = json.loads(known[0])
                ledger, reply = transition(self.ledger, pending.event, self.history, referenced)
                ended = self.ended or pending.event["type"] == "SESSION_END"
                await self.journal.run(
                    self.journal.commit, self.id, seq, pending.payload, ledger, reply, ended
                )
                self.ledger = ledger
                self.ended = ended
                self.history.append(pending.event)
                self.next_seq = seq + 1
                del self.pending[seq]
                pending.reply.set_result(reply)
            if self.ended:
                self.on_end(self.id)
        except Exception:
            log.exception("Session journal or transition failed")
            self.failed = True
            for pending in self.pending.values():
                pending.reply.set_result(error("INTERNAL_ERROR", 500))
            await asyncio.gather(
                *(item.admission for item in self.pending.values() if item.admission is not None),
                return_exceptions=True,
            )


class NightWatch:
    def __init__(self, journal, recovered):
        self.journal = journal
        sessions, pending = recovered
        self.sessions = {
            session_id: Session(session_id, journal, self.discard, next_seq, ledger, events, ended)
            for session_id, next_seq, ledger, events, ended in sessions
        }
        for session_id, payload, arrival in pending:
            session = self.sessions.get(session_id)
            if session is None:
                session = Session(session_id, journal, self.discard)
                self.sessions[session_id] = session
            session.recover_pending(payload, arrival)
        for session in self.sessions.values():
            session.start_worker()

    def discard(self, session_id):
        del self.sessions[session_id]

    async def submit(self, event, arrival):
        session_id = event["session_id"]
        session = self.sessions.get(session_id)
        if session is None:
            archived = await self.journal.run(
                self.journal.lookup_ended, session_id, event["seq"],
                event.get("account_id"), internal_recipient(event),
            )
            # Another request can register this session while the lookup is queued.
            session = self.sessions.get(session_id)
            if session is None:
                if archived is not None:
                    next_seq, accounts_valid, saved = archived
                    if not accounts_valid:
                        return error("UNKNOWN_ACCOUNT")
                    if event["seq"] >= next_seq:
                        return error("INVALID_FIELD")
                    return replay(saved, payload_identity(event))
                if event["type"] != "SESSION_START":
                    return error("UNKNOWN_SESSION")
                session = Session(session_id, self.journal, self.discard)
                self.sessions[session_id] = session
        if session.ledger is None and event["seq"] != 1:
            return error("UNKNOWN_SESSION")
        return await session.submit(event, arrival)

    async def finish(self):
        workers = [session.worker for session in self.sessions.values() if session.worker]
        await asyncio.gather(*workers)
