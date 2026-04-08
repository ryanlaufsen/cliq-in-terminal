from cliq_terminal.models import Conversation, Message, ReactionSummary, SyncEvent
from cliq_terminal.store.db import Database


def test_message_upsert_is_idempotent() -> None:
    db = Database(":memory:")
    try:
        db.upsert_conversation(
            Conversation(
                conversation_id="chat:1",
                source_id="1",
                kind="dm",
                title="Alex",
                chat_id="1",
                raw_json="{}",
            )
        )
        msg = Message(
            message_id="m1",
            conversation_id="chat:1",
            sender_id="u1",
            sender_name="Alex",
            sent_at="2026-01-01T00:00:00Z",
            text="hello",
            reactions=[ReactionSummary(emoji=":thumbsup:", count=1)],
        )
        assert db.upsert_message(msg) is True
        assert db.upsert_message(msg) is False
        stored = db.list_messages("chat:1")
        assert len(stored) == 1
        assert stored[0].reactions[0].emoji == ":thumbsup:"
    finally:
        db.close()


def test_notification_dedupe() -> None:
    db = Database(":memory:")
    try:
        event = SyncEvent(event_type="message", conversation_id="chat:1", message_id="m1", summary="Alex: hello")
        assert db.has_seen_notification(db.notification_key(event)) is False
        db.record_notification(event)
        assert db.has_seen_notification(db.notification_key(event)) is True
    finally:
        db.close()


def test_conversation_upsert_updates_kind_and_chat_id() -> None:
    db = Database(":memory:")
    try:
        db.upsert_conversation(
            Conversation(
                conversation_id="chat:1",
                source_id="1",
                kind="group",
                title="Alex",
                chat_id="old-chat",
                raw_json="{}",
            )
        )
        db.upsert_conversation(
            Conversation(
                conversation_id="chat:1",
                source_id="1",
                kind="dm",
                title="Alex",
                chat_id="new-chat",
                raw_json="{}",
            )
        )
        stored = db.get_conversation("chat:1")
        assert stored is not None
        assert stored.kind == "dm"
        assert stored.chat_id == "new-chat"
    finally:
        db.close()
