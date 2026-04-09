from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone

from cliq_terminal.api.client import ZohoCliqClient
from cliq_terminal.models import Conversation, ReactionSummary, SyncEvent
from cliq_terminal.store.db import Database


@dataclass(slots=True)
class SyncResult:
    events: list[SyncEvent]
    conversations: list[Conversation]
    errors: list[str]
    failure_count: int = 0
    backoff_seconds: int = 0


class SyncEngine:
    def __init__(self, db: Database, client: ZohoCliqClient) -> None:
        self.db = db
        self.client = client
        self.failure_count = 0

    def sync_once(self) -> SyncResult:
        events: list[SyncEvent] = []
        errors: list[str] = []
        conversations: list[Conversation] = []
        had_previous_sync = bool(self.db.get_sync_value("last_sync_at"))
        try:
            conversations.extend(self.client.list_chats())
        except Exception as exc:  # noqa: BLE001 - keep UI resilient
            self.failure_count += 1
            errors.append(str(exc))
        try:
            conversations.extend(self.client.list_channels())
        except Exception as exc:  # noqa: BLE001 - keep UI resilient
            self.failure_count += 1
            errors.append(str(exc))
        conversation_errors = False
        for conversation in conversations:
            try:
                self.db.upsert_conversation(conversation)
                events.extend(self._sync_conversation(conversation, emit_notifications=had_previous_sync))
            except Exception as exc:  # noqa: BLE001 - keep UI resilient
                conversation_errors = True
                self.failure_count += 1
                errors.append(str(exc))
        if conversations and not conversation_errors:
            self.failure_count = 0
            self.db.set_sync_value("last_sync_at", datetime.now(timezone.utc).isoformat())
        return SyncResult(
            events=events,
            conversations=self.db.list_conversations(),
            errors=errors,
            failure_count=self.failure_count,
            backoff_seconds=self.backoff_seconds(30),
        )

    def _sync_conversation(self, conversation: Conversation, *, emit_notifications: bool) -> list[SyncEvent]:
        prior_messages = {
            message.message_id: message
            for message in self.db.list_messages(conversation.conversation_id, limit=100)
        }
        remote_messages = self.client.get_messages(conversation.chat_id, limit=50)
        events: list[SyncEvent] = []
        for message in remote_messages:
            message.conversation_id = conversation.conversation_id
            if conversation.channel_unique_name:
                message.raw_payload.setdefault("channel_unique_name", conversation.channel_unique_name)
            previous = prior_messages.get(message.message_id)
            inserted = self.db.upsert_message(message)
            if inserted and emit_notifications and not message.is_outbound:
                self.db.increment_unread_count(conversation.conversation_id)
                events.append(
                    SyncEvent(
                        event_type="message",
                        conversation_id=conversation.conversation_id,
                        message_id=message.message_id,
                        summary=f"{message.sender_name}: {message.text[:80]}",
                        actor=message.sender_name,
                    )
                )
            elif previous:
                changes = diff_reactions(previous.reactions, message.reactions)
                if changes:
                    events.append(
                        SyncEvent(
                            event_type="reaction",
                            conversation_id=conversation.conversation_id,
                            message_id=message.message_id,
                            summary=changes,
                            actor=message.sender_name,
                        )
                    )
        return events

    def backoff_seconds(self, base_interval: int) -> int:
        if self.failure_count <= 1:
            return base_interval
        return min(base_interval * (2 ** (self.failure_count - 1)), 300)



def diff_reactions(previous: list[ReactionSummary], current: list[ReactionSummary]) -> str:
    before = {item.emoji: item.count for item in previous}
    after = {item.emoji: item.count for item in current}
    if before == after:
        return ""
    parts: list[str] = []
    for emoji in sorted(set(before) | set(after)):
        old = before.get(emoji, 0)
        new = after.get(emoji, 0)
        if old != new:
            sign = "+" if new > old else "-"
            parts.append(f"{emoji} {sign}{abs(new - old)}")
    return ", ".join(parts)
