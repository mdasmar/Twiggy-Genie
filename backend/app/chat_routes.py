"""Authenticated JSON and SSE views of the same agent turn."""

import asyncio
import json
from contextlib import aclosing, suppress

from fastapi import APIRouter, Depends, Response
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ConfigDict, Field

from app.agent import run_turn
from app.auth import ChatIdentity, verified_chat_identity
from app.chat_trace import TurnTrace


router = APIRouter(prefix="/api/chat", tags=["Genie"])


class ChatRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    message: str = Field(min_length=1, max_length=2000)
    conversation_id: str = Field(default="default", min_length=1, max_length=128)


class ChatResponse(BaseModel):
    message: str
    events: list[dict]
    metrics: dict


async def events(data: ChatRequest, token: str, profile=None):
    queue = asyncio.Queue()

    def emit(event, payload):
        queue.put_nowait({"event": event, "data": payload})

    trace = TurnTrace(emit)

    async def produce():
        try:
            answer = await run_turn(data.message, token, conversation_id=data.conversation_id,
                                    trace=trace, profile=profile)
            # Only the verified final answer is safe to expose as text.
            for offset in range(0, len(answer), 64):
                emit("text_delta", {"text": answer[offset:offset + 64]})
        except Exception:
            trace.error("internal_error")
            emit("text_delta", {"text": "Please check your cart or order before retrying."})
        finally:
            emit("done", {"metrics": trace.metrics()})

    yield {"event": "message_start", "data": {}}
    task = asyncio.create_task(produce())
    try:
        while True:
            item = await queue.get()
            yield item
            if item["event"] == "done":
                break
    finally:
        task.cancel()
        with suppress(asyncio.CancelledError):
            await task


@router.post("", response_model=ChatResponse)
async def chat(data: ChatRequest, response: Response, identity: ChatIdentity = Depends(verified_chat_identity)):
    response.headers["Cache-Control"] = "no-store"
    text, activity = [], []
    async for item in events(data, identity.token, identity.preferences):
        if item["event"] == "text_delta":
            text.append(item["data"]["text"])
        elif item["event"] == "done":
            metrics = item["data"]["metrics"]
        elif item["event"] != "message_start":
            activity.append(item)
    return ChatResponse(message="".join(text), events=activity, metrics=metrics)


@router.post("/stream", response_class=StreamingResponse)
async def stream(data: ChatRequest, identity: ChatIdentity = Depends(verified_chat_identity)):
    async def encode():
        async with aclosing(events(data, identity.token, identity.preferences)) as source:
            async for item in source:
                payload = json.dumps(item["data"], ensure_ascii=False, allow_nan=False)
                yield f"event: {item['event']}\ndata: {payload}\n\n"

    return StreamingResponse(encode(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"})
