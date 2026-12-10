import os
import time
from contextlib import asynccontextmanager
from pathlib import Path

from starlette.applications import Starlette
from starlette.responses import JSONResponse, Response
from starlette.routing import Route

from .events import InvalidEvent, encode, validate
from .service import NightWatch
from .store import Journal


@asynccontextmanager
async def lifespan(app):
    journal = Journal(Path(os.environ.get("NIGHT_WATCH_DB", "data/night-watch.sqlite3")))
    try:
        recovered = await journal.run(journal.open)
        app.state.service = NightWatch(journal, recovered)
        try:
            yield
        finally:
            await app.state.service.finish()
    finally:
        await journal.run(journal.close)
        journal.executor.shutdown()


async def health(request):
    return JSONResponse({"status": "ok"})


async def decide(request):
    raw = await request.body()
    arrival = time.monotonic()
    try:
        event = validate(raw)
    except InvalidEvent as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)
    reply = await request.app.state.service.submit(event, arrival)
    return Response(
        encode(reply.body), status_code=reply.status, media_type="application/json"
    )


app = Starlette(
    lifespan=lifespan,
    routes=[Route("/health", health), Route("/decide", decide, methods=["POST"])],
)
