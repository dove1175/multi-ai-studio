"""One POST SSE execution; no polling, reconnect, extra AI calls or credential logs."""
import asyncio
from collections import deque
import inspect
import json
from queue import Empty, Queue
from threading import Event, Lock, Thread
from uuid import UUID

from fastapi import Request
from fastapi.responses import StreamingResponse

from multi_ai_studio.domain.exceptions import ConversationConflictError


class MeetingGate:
    """Single-process room exclusion plus bounded request-ID replay rejection."""
    def __init__(self):
        self._lock = Lock()
        self._active = set()
        self._seen = set()
        self._recent = deque()

    def begin(self, room, request_id=None):
        key = (room, str(request_id)) if request_id else None
        with self._lock:
            if room in self._active or key is not None and key in self._seen:
                raise ConversationConflictError("Meeting already accepted; inspect history.")
            self._active.add(room)
            if key:
                self._seen.add(key)
                self._recent.append(key)
                if len(self._recent) > 1024:
                    self._seen.discard(self._recent.popleft())

    def finish(self, room):
        with self._lock:
            self._active.discard(room)


async def public_failure(request, error):
    # Reuse the exact registered JSON error policy, never exception repr/str.
    for kind in type(error).__mro__:
        handler = request.app.exception_handlers.get(kind)
        if handler:
            response = handler(request, error)
            if inspect.isawaitable(response):
                response = await response
            return {"status": response.status_code, **json.loads(response.body)}
    return {"status": 500, "error": {"code": "internal_error", "message": "서버 요청 처리에 실패했습니다."}}


def stream_execution(request: Request, room: str, request_id: UUID, service, agents, prompt, gate, serialize, *, run_options=None):
    events = Queue(maxsize=64)  # At most 10*3+2 metadata events and one terminal event.
    stopped = Event()

    def emit(event):
        if not stopped.is_set():
            events.put_nowait(event)

    def observe(event):
        emit(("progress", {"type": event.phase, "office_id": event.agent_id,
                           "limit_exceeded": event.limit_exceeded}))

    def execute():
        try:
            emit(("progress", {"type": "meeting_started", "execution_order": [a.agent_id for a in agents]}))
            result = service.run_turn(room, prompt, agents, on_event=observe, cancelled=lambda:stopped.is_set() or (hasattr(gate,"lost") and gate.lost.is_set()), **(run_options or {}))
            emit(("result", serialize(result).model_dump(mode="json")))
        except Exception as error:
            # The async consumer translates using existing safe API handlers.
            emit(("failure", error))
        finally:
            gate.finish(room)

    Thread(target=execute, name="court-meeting", daemon=True).start()

    async def consume():
        sequence = 0
        try:
            while True:
                try:
                    kind, data = await asyncio.to_thread(events.get, True, 10)
                except Empty:
                    yield ": keepalive\n\n"
                    continue
                sequence += 1
                if kind == "failure":
                    data = await public_failure(request, data)
                    kind = "meeting_failed"
                elif kind == "result":
                    kind = "meeting_completed"
                else:
                    kind = data["type"]
                message = {"type": kind, "request_id": str(request_id), "sequence": sequence, **data}
                yield "event: " + kind + "\ndata: " + json.dumps(message, ensure_ascii=False) + "\n\n"
                if kind in ("meeting_completed", "meeting_failed"):
                    break
        finally:
            # A current synchronous vendor call cannot be undone. Stop before
            # subsequent agents or append; a commit racing disconnect may finish.
            stopped.set()

    return StreamingResponse(consume(), media_type="text/event-stream", headers={
        "Cache-Control": "no-store", "X-Accel-Buffering": "no",
    })
