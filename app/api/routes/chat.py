"""POST /chat -- ask questions about an indexed repository."""

from __future__ import annotations

import json

from fastapi import APIRouter
from fastapi.responses import StreamingResponse

from app.schemas.chat import ChatRequest
from app.services.chat_service import ChatService

router = APIRouter(tags=["chat"])


def _get_service() -> ChatService:
    # Constructed per-call rather than at module import time: building it
    # eagerly would require GEMINI_API_KEY (or whichever provider is
    # configured) to be set just to start the API process, even for
    # routes that don't need it yet.
    return ChatService()


@router.post("/chat")
async def chat(payload: ChatRequest):
    service = _get_service()
    if payload.stream:
        return await _stream_chat(payload, service)
    return await service.answer(str(payload.repository_id), payload.question, payload.top_k)


async def _stream_chat(payload: ChatRequest, service: ChatService) -> StreamingResponse:
    async def event_generator():
        async for event in service.answer_stream(
            str(payload.repository_id), payload.question, payload.top_k
        ):
            yield f"event: {event['event']}\ndata: {json.dumps(event['data'])}\n\n"

    return StreamingResponse(event_generator(), media_type="text/event-stream")
