from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any


@dataclass(slots=True)
class Conversation:
    conversation_id: str
    source_id: str
    kind: str
    title: str
    chat_id: str
    channel_unique_name: str | None = None
    recipient_summary: str = ""
    last_message_at: str | None = None
    unread_count: int = 0
    raw_json: str = "{}"


@dataclass(slots=True)
class ReactionSummary:
    emoji: str
    count: int
    reactors: tuple[str, ...] = ()
    reacted_by_me: bool = False


@dataclass(slots=True)
class Message:
    message_id: str
    conversation_id: str
    sender_id: str
    sender_name: str
    sent_at: str
    text: str
    reply_to: str | None = None
    is_outbound: bool = False
    reactions: list[ReactionSummary] = field(default_factory=list)
    raw_payload: dict[str, Any] = field(default_factory=dict)


@dataclass(slots=True)
class SyncEvent:
    event_type: str
    conversation_id: str
    message_id: str
    summary: str
    actor: str = ""
    created_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
