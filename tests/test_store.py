from cliq_terminal.models import Conversation, Message, ReactionSummary, SyncEvent
from cliq_terminal.notify.manager import FocusDetector, NotificationManager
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


def test_attachment_rows_prefer_payload_display_text_on_read() -> None:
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
        db.conn.execute(
            """
            INSERT INTO messages (message_id, conversation_id, sender_id, sender_name, sent_at, text, reply_to, is_outbound, raw_payload)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                "m-file",
                "chat:1",
                "u1",
                "Alex",
                "1735689600000",
                "Please review the annotated image",
                None,
                0,
                '{"id":"m-file","time":1735689600000,"type":"file","content":{"file":{"name":"diagram.png","id":"file-1","type":"image/png"},"text":"Please review the annotated image"}}',
            ),
        )
        db.conn.commit()

        stored = db.list_messages("chat:1")
        assert stored[0].text == "[diagram.png]\nPlease review the annotated image"
    finally:
        db.close()


def test_local_muted_conversation_ids_round_trip() -> None:
    db = Database(":memory:")
    try:
        assert db.get_local_muted_conversation_ids() == set()
        db.set_local_conversation_muted("chat:1", True)
        db.set_local_conversation_muted("channel:9", True)
        assert db.get_local_muted_conversation_ids() == {"chat:1", "channel:9"}
        db.set_local_conversation_muted("chat:1", False)
        assert db.get_local_muted_conversation_ids() == {"channel:9"}
    finally:
        db.close()


def test_notification_manager_dedupes_repeated_events(monkeypatch) -> None:
    db = Database(":memory:")
    sent: list[tuple[str, str]] = []
    try:
        manager = NotificationManager(db)
        monkeypatch.setattr(manager, "_dispatch", lambda title, body: sent.append((title, body)))
        monkeypatch.setattr(manager.focus_detector, "current_state", lambda: "unfocused")
        event = SyncEvent(event_type="message", conversation_id="chat:1", message_id="m1", summary="Alex: hello")
        assert manager.publish("Alex", "hello", event) is True
        assert manager.publish("Alex", "hello", event) is False
        assert sent == [("Alex", "hello")]
    finally:
        db.close()


def test_notification_manager_respects_suppress_on_unknown_focus_policy(monkeypatch) -> None:
    db = Database(":memory:")
    sent: list[tuple[str, str]] = []
    try:
        manager = NotificationManager(db, focus_policy="suppress_on_unknown")
        monkeypatch.setattr(manager, "_dispatch", lambda title, body: sent.append((title, body)))
        monkeypatch.setattr(manager.focus_detector, "current_state", lambda: "unknown")
        event = SyncEvent(event_type="message", conversation_id="chat:1", message_id="m1", summary="Alex: hello")
        assert manager.publish("Alex", "hello", event) is False
        assert sent == []
    finally:
        db.close()


def test_focus_detector_treats_textual_blur_flag_as_unfocused(monkeypatch) -> None:
    monkeypatch.setenv("TEXTUAL_APP_FOCUS", "0")
    monkeypatch.delenv("ZOHO_CLIQ_FORCE_FOCUS_STATE", raising=False)
    assert FocusDetector().current_state() == "unfocused"


def test_focus_detector_allows_explicit_override(monkeypatch) -> None:
    monkeypatch.setenv("TEXTUAL_APP_FOCUS", "1")
    monkeypatch.setenv("ZOHO_CLIQ_FORCE_FOCUS_STATE", "unfocused")
    assert FocusDetector().current_state() == "unfocused"
