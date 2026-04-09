from __future__ import annotations

import json
import sqlite3
import threading
from pathlib import Path

from cliq_terminal.api.client import message_text_from_payload
from cliq_terminal.models import Conversation, Message, ReactionSummary, SyncEvent

LOCAL_MUTED_CONVERSATIONS_KEY = "local_muted_conversations"


SCHEMA = """
CREATE TABLE IF NOT EXISTS conversations (
  conversation_id TEXT PRIMARY KEY,
  source_id TEXT NOT NULL,
  kind TEXT NOT NULL,
  title TEXT NOT NULL,
  chat_id TEXT NOT NULL,
  channel_unique_name TEXT,
  recipient_summary TEXT NOT NULL,
  last_message_at TEXT,
  unread_count INTEGER NOT NULL DEFAULT 0,
  raw_json TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS messages (
  message_id TEXT PRIMARY KEY,
  conversation_id TEXT NOT NULL,
  sender_id TEXT NOT NULL,
  sender_name TEXT NOT NULL,
  sent_at TEXT NOT NULL,
  text TEXT NOT NULL,
  reply_to TEXT,
  is_outbound INTEGER NOT NULL DEFAULT 0,
  raw_payload TEXT NOT NULL,
  FOREIGN KEY (conversation_id) REFERENCES conversations(conversation_id)
);
CREATE TABLE IF NOT EXISTS message_reactions (
  message_id TEXT NOT NULL,
  emoji TEXT NOT NULL,
  count INTEGER NOT NULL,
  reactors_json TEXT NOT NULL,
  reacted_by_me INTEGER NOT NULL DEFAULT 0,
  PRIMARY KEY (message_id, emoji)
);
CREATE TABLE IF NOT EXISTS sync_state (
  key TEXT PRIMARY KEY,
  value TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS notification_dedupe (
  dedupe_key TEXT PRIMARY KEY,
  created_at TEXT NOT NULL
);
"""


class Database:
    def __init__(self, path: Path | str) -> None:
        self.path = path
        if isinstance(path, Path):
            path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self.conn = sqlite3.connect(path, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        with self._lock:
            try:
                self.conn.execute("PRAGMA journal_mode=WAL;")
            except sqlite3.OperationalError:
                # Some restricted or unusual filesystems reject WAL mode.
                pass
            self.conn.executescript(SCHEMA)
            self.conn.commit()

    def close(self) -> None:
        with self._lock:
            self.conn.close()

    def __del__(self) -> None:
        try:
            self.close()
        except Exception:
            pass

    def upsert_conversation(self, conversation: Conversation) -> None:
        with self._lock:
            self.conn.execute(
                """
                INSERT INTO conversations (conversation_id, source_id, kind, title, chat_id, channel_unique_name, recipient_summary, last_message_at, unread_count, raw_json)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(conversation_id) DO UPDATE SET
                  source_id=excluded.source_id,
                  kind=excluded.kind,
                  title=excluded.title,
                  chat_id=excluded.chat_id,
                  recipient_summary=excluded.recipient_summary,
                  last_message_at=excluded.last_message_at,
                  channel_unique_name=excluded.channel_unique_name,
                  unread_count=excluded.unread_count,
                  raw_json=excluded.raw_json
                """,
                (
                    conversation.conversation_id,
                    conversation.source_id,
                    conversation.kind,
                    conversation.title,
                    conversation.chat_id,
                    conversation.channel_unique_name,
                    conversation.recipient_summary,
                    conversation.last_message_at,
                    conversation.unread_count,
                    conversation.raw_json,
                ),
            )
            self.conn.commit()

    def list_conversations(self) -> list[Conversation]:
        with self._lock:
            rows = self.conn.execute(
                "SELECT * FROM conversations ORDER BY COALESCE(last_message_at, '') DESC, title ASC"
            ).fetchall()
        return [Conversation(**dict(row)) for row in rows]

    def get_conversation(self, conversation_id: str) -> Conversation | None:
        with self._lock:
            row = self.conn.execute(
                "SELECT * FROM conversations WHERE conversation_id = ?", (conversation_id,)
            ).fetchone()
        return Conversation(**dict(row)) if row else None

    def increment_unread_count(self, conversation_id: str, amount: int = 1) -> None:
        with self._lock:
            self.conn.execute(
                """
                UPDATE conversations
                SET unread_count = unread_count + ?
                WHERE conversation_id = ?
                """,
                (amount, conversation_id),
            )
            self.conn.commit()

    def clear_unread_count(self, conversation_id: str) -> None:
        with self._lock:
            self.conn.execute(
                """
                UPDATE conversations
                SET unread_count = 0
                WHERE conversation_id = ?
                """,
                (conversation_id,),
            )
            self.conn.commit()

    def upsert_message(self, message: Message) -> bool:
        with self._lock:
            existing = self.conn.execute(
                "SELECT 1 FROM messages WHERE message_id = ?", (message.message_id,)
            ).fetchone()
            self.conn.execute(
                """
                INSERT INTO messages (message_id, conversation_id, sender_id, sender_name, sent_at, text, reply_to, is_outbound, raw_payload)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(message_id) DO UPDATE SET
                  text=excluded.text,
                  reply_to=excluded.reply_to,
                  raw_payload=excluded.raw_payload
                """,
                (
                    message.message_id,
                    message.conversation_id,
                    message.sender_id,
                    message.sender_name,
                    message.sent_at,
                    message.text,
                    message.reply_to,
                    int(message.is_outbound),
                    json.dumps(message.raw_payload),
                ),
            )
            self.replace_reactions(message.message_id, message.reactions)
            self.conn.commit()
        return existing is None

    def replace_reactions(self, message_id: str, reactions: list[ReactionSummary]) -> None:
        with self._lock:
            self.conn.execute("DELETE FROM message_reactions WHERE message_id = ?", (message_id,))
            for reaction in reactions:
                self.conn.execute(
                    "INSERT INTO message_reactions (message_id, emoji, count, reactors_json, reacted_by_me) VALUES (?, ?, ?, ?, ?)",
                    (
                        message_id,
                        reaction.emoji,
                        reaction.count,
                        json.dumps(list(reaction.reactors)),
                        int(reaction.reacted_by_me),
                    ),
                )

    def list_messages(self, conversation_id: str, limit: int = 100) -> list[Message]:
        with self._lock:
            rows = self.conn.execute(
                "SELECT * FROM messages WHERE conversation_id = ? ORDER BY sent_at DESC LIMIT ?",
                (conversation_id, limit),
            ).fetchall()
            reaction_rows_by_message = {
                row["message_id"]: self.conn.execute(
                    "SELECT * FROM message_reactions WHERE message_id = ? ORDER BY emoji ASC",
                    (row["message_id"],),
                ).fetchall()
                for row in rows
            }
        messages: list[Message] = []
        for row in reversed(rows):
            record = dict(row)
            reactions = reaction_rows_by_message[record["message_id"]]
            raw_payload = json.loads(record["raw_payload"])
            display_text = _message_display_text(record["text"], raw_payload)
            messages.append(
                Message(
                    message_id=record["message_id"],
                    conversation_id=record["conversation_id"],
                    sender_id=record["sender_id"],
                    sender_name=record["sender_name"],
                    sent_at=record["sent_at"],
                    text=display_text,
                    reply_to=record["reply_to"],
                    is_outbound=bool(record["is_outbound"]),
                    reactions=[
                        ReactionSummary(
                            emoji=entry["emoji"],
                            count=entry["count"],
                            reactors=tuple(json.loads(entry["reactors_json"])),
                            reacted_by_me=bool(entry["reacted_by_me"]),
                        )
                        for entry in reactions
                    ],
                    raw_payload=raw_payload,
                )
            )
        return messages

    def set_sync_value(self, key: str, value: str) -> None:
        with self._lock:
            self.conn.execute(
                "INSERT INTO sync_state (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (key, value),
            )
            self.conn.commit()

    def get_sync_value(self, key: str, default: str = "") -> str:
        with self._lock:
            row = self.conn.execute("SELECT value FROM sync_state WHERE key = ?", (key,)).fetchone()
        return row[0] if row else default

    def get_local_muted_conversation_ids(self) -> set[str]:
        raw_value = self.get_sync_value(LOCAL_MUTED_CONVERSATIONS_KEY, "[]")
        try:
            values = json.loads(raw_value)
        except json.JSONDecodeError:
            return set()
        if not isinstance(values, list):
            return set()
        return {str(value) for value in values if str(value).strip()}

    def set_local_conversation_muted(self, conversation_id: str, muted: bool) -> None:
        ids = self.get_local_muted_conversation_ids()
        if muted:
            ids.add(conversation_id)
        else:
            ids.discard(conversation_id)
        self.set_sync_value(LOCAL_MUTED_CONVERSATIONS_KEY, json.dumps(sorted(ids)))

    def has_seen_notification(self, dedupe_key: str) -> bool:
        with self._lock:
            row = self.conn.execute(
                "SELECT 1 FROM notification_dedupe WHERE dedupe_key = ?", (dedupe_key,)
            ).fetchone()
        return row is not None

    def record_notification(self, event: SyncEvent) -> None:
        with self._lock:
            self.conn.execute(
                "INSERT OR IGNORE INTO notification_dedupe (dedupe_key, created_at) VALUES (?, ?)",
                (self.notification_key(event), event.created_at),
            )
            self.conn.commit()

    @staticmethod
    def notification_key(event: SyncEvent) -> str:
        return f"{event.event_type}:{event.conversation_id}:{event.message_id}:{event.summary}"


def _message_display_text(stored_text: str, raw_payload: dict[str, object]) -> str:
    payload_text = message_text_from_payload(raw_payload)
    content = raw_payload.get("content")
    if isinstance(content, dict) and isinstance(content.get("file"), dict):
        return payload_text or stored_text
    return stored_text or payload_text
