from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import json

from cliq_terminal.api.client import ZohoCliqClient, ZohoCliqPartialChannelsError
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
        self.channel_failure_count = 0

    def sync_once(self) -> SyncResult:
        events: list[SyncEvent] = []
        errors: list[str] = []
        conversations: list[Conversation] = []
        local_muted_ids = self.db.get_local_muted_conversation_ids()
        cached_channels = self._cached_channel_conversations()
        had_previous_sync = bool(self.db.get_sync_value("last_sync_at"))
        chats: list[Conversation] = []
        try:
            chats = self.client.list_chats()
            conversations.extend(chats)
        except Exception as exc:  # noqa: BLE001 - keep UI resilient
            self.failure_count += 1
            errors.append(str(exc))
        if self._channel_backoff_active():
            conversations.extend(cached_channels)
            errors.append(
                f"Channel refresh backoff active; using cached channels and retry in {self._channel_backoff_remaining_seconds()}s"
            )
        else:
            try:
                conversations.extend(self.client.list_channels(self._oldest_last_message_at(chats)))
                self.channel_failure_count = 0
                self.db.set_sync_value("channels_backoff_until", "")
            except ZohoCliqPartialChannelsError as exc:
                conversations.extend(exc.channels)
                self.failure_count += 1
                if self._is_channel_throttle_error(exc):
                    self.channel_failure_count += 1
                    backoff_seconds = self._channel_backoff_seconds()
                    backoff_until = datetime.now(timezone.utc) + timedelta(seconds=backoff_seconds)
                    self.db.set_sync_value("channels_backoff_until", backoff_until.isoformat())
                    errors.append(
                        f"Channels API throttled after partial load; kept {len(exc.channels)} channels and retry in {backoff_seconds}s"
                    )
                else:
                    errors.append(f"Channels API partially loaded; kept {len(exc.channels)} channels: {exc}")
            except Exception as exc:  # noqa: BLE001 - keep UI resilient
                self.failure_count += 1
                if self._is_channel_throttle_error(exc):
                    self.channel_failure_count += 1
                    backoff_seconds = self._channel_backoff_seconds()
                    backoff_until = datetime.now(timezone.utc) + timedelta(seconds=backoff_seconds)
                    self.db.set_sync_value("channels_backoff_until", backoff_until.isoformat())
                    conversations.extend(cached_channels)
                    errors.append(
                        f"Channels API throttled; using cached channels and retry in {backoff_seconds}s"
                    )
                else:
                    errors.append(str(exc))
        conversation_errors = False
        for conversation in conversations:
            try:
                self.db.upsert_conversation(conversation)
                if conversation_is_muted(conversation, local_muted_ids):
                    continue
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

    def _cached_channel_conversations(self) -> list[Conversation]:
        return [conversation for conversation in self.db.list_conversations() if conversation.kind == "channel"]

    @staticmethod
    def _oldest_last_message_at(conversations: list[Conversation]) -> str | None:
        timestamps = [conversation.last_message_at for conversation in conversations if conversation.last_message_at]
        if not timestamps:
            return None
        return min(timestamps)

    def _channel_backoff_active(self) -> bool:
        value = self.db.get_sync_value("channels_backoff_until")
        if not value:
            return False
        try:
            return datetime.fromisoformat(value) > datetime.now(timezone.utc)
        except ValueError:
            return False

    def _channel_backoff_remaining_seconds(self) -> int:
        value = self.db.get_sync_value("channels_backoff_until")
        if not value:
            return 0
        try:
            remaining = datetime.fromisoformat(value) - datetime.now(timezone.utc)
        except ValueError:
            return 0
        return max(int(remaining.total_seconds()), 0)

    def _channel_backoff_seconds(self) -> int:
        if self.channel_failure_count <= 1:
            return 120
        return min(120 * (2 ** (self.channel_failure_count - 1)), 900)

    @staticmethod
    def _is_channel_throttle_error(exc: Exception) -> bool:
        text = str(exc)
        return "GET /channels" in text and "request_limit_exceeded" in text


def conversation_is_muted(conversation: Conversation, local_muted_ids: set[str] | None = None) -> bool:
    if local_muted_ids and conversation.conversation_id in local_muted_ids:
        return True
    try:
        payload = json.loads(conversation.raw_json or "{}")
    except json.JSONDecodeError:
        return False
    if payload.get("is_muted") is True:
        return True
    muted_interval = payload.get("muted_interval")
    if muted_interval in (None, "", -1, "-1"):
        return False
    if isinstance(muted_interval, bool):
        return muted_interval
    if isinstance(muted_interval, (int, float)):
        return muted_interval > 0
    if isinstance(muted_interval, str):
        normalized = muted_interval.strip()
        if not normalized or normalized == "-1":
            return False
        if normalized.endswith("Z"):
            normalized = normalized[:-1] + "+00:00"
        try:
            return datetime.fromisoformat(normalized) > datetime.now(timezone.utc)
        except ValueError:
            year_text = normalized.split("-", 1)[0]
            if year_text.isdigit():
                return int(year_text) > datetime.now(timezone.utc).year
            return False
    return False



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
