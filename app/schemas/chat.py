"""Pydantic v2 request/response schemas."""

from __future__ import annotations

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, Field


class RepositoryCreate(BaseModel):
    name: str
    source_type: str = Field(pattern="^(github|zip|local)$")
    source_url: str | None = None
    local_path: str | None = None


class RepositoryOut(BaseModel):
    id: UUID
    name: str
    source_type: str
    status: str
    file_count: int
    chunk_count: int
    created_at: datetime

    model_config = {"from_attributes": True}


class ChatRequest(BaseModel):
    repository_id: UUID
    question: str
    top_k: int = 8
    stream: bool = False


class Citation(BaseModel):
    file_path: str
    symbol_name: str | None
    start_line: int
    end_line: int
    similarity_score: float
    confidence_score: float


class ChatResponse(BaseModel):
    answer: str
    citations: list[Citation]


class SearchRequest(BaseModel):
    repository_id: UUID
    query: str
    top_k: int = 10
    language: str | None = None


class SearchResult(BaseModel):
    chunk_id: str
    content: str
    file_path: str
    symbol_name: str | None
    start_line: int
    end_line: int
    language: str
    similarity_score: float
    confidence_score: float
