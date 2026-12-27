"""Pydantic DTOs for the API layer."""
from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, Field, field_validator

from app.config import get_settings


# ---------- Documents ----------
class DocumentOut(BaseModel):
    id: str
    filename: str
    content_type: str
    category: str
    size_bytes: int
    page_count: int
    chunk_count: int
    status: str
    error: str | None = None
    lang: str | None = None
    pair_key: str | None = None
    created_at: datetime

    class Config:
        from_attributes = True


# ---------- Sources / citations ----------
class Source(BaseModel):
    document_id: str
    filename: str
    page: int | None = None
    snippet: str
    score: float | None = None
    chunk_index: int | None = None


# ---------- Vector search ----------
class SearchResponse(BaseModel):
    query: str
    took_ms: int
    embedding_model: str
    results: list[Source] = Field(default_factory=list)


# ---------- Chat ----------
class ChatRequest(BaseModel):
    # Лимит берётся из настроек (CHAT_MESSAGE_MAX_CHARS), а не дублируется
    # числом: схема и config не расходятся.
    message: str = Field(min_length=1, max_length=get_settings().chat_message_max_chars)
    conversation_id: str | None = None
    model: str = "mock"
    category: str | None = Field(default=None, max_length=128)             # filter retrieval by category
    document_ids: list[str] | None = Field(default=None, max_length=50)     # or restrict to specific docs
    # Верхняя граница дополнительно clamp'ится серверным chat_top_k_max в роуте.
    top_k: int | None = Field(default=None, ge=1)
    lang: str = "ru"                             # UI language: "ru" | "en"
    mode: str = "rag"                            # "rag" | "agent"

    @field_validator("message", mode="before")
    @classmethod
    def _strip_message(cls, value: object) -> object:
        # Лимит длины считается по тексту без краевых пробелов; текст из одних
        # пробелов после strip не проходит min_length (422).
        return value.strip() if isinstance(value, str) else value


# ---------- Conversations ----------
class AgentStepOut(BaseModel):
    index: int
    type: str = "tool"
    name: str
    args: dict = Field(default_factory=dict)
    ok: bool = True
    detail: str = ""


class MessageOut(BaseModel):
    id: str
    role: str
    content: str
    sources: list[Source] | None = None
    agent_steps: list[AgentStepOut] | None = None
    feedback: str | None = None
    created_at: datetime

    class Config:
        from_attributes = True


class ConversationOut(BaseModel):
    id: str
    title: str
    model: str | None = None
    created_at: datetime
    updated_at: datetime

    class Config:
        from_attributes = True


class ConversationDetail(ConversationOut):
    messages: list[MessageOut] = Field(default_factory=list)


# ---------- Models ----------
class ModelInfo(BaseModel):
    id: str            # e.g. "openai:gpt-4o-mini"
    provider: str      # openai | anthropic | ollama | mock
    label: str
    available: bool    # key present / reachable
    description: str = ""
