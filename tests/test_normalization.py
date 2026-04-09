from cliq_terminal.api.client import normalize_channel, normalize_chat, normalize_message


def test_normalize_chat_dm() -> None:
    chat = normalize_chat(
        {
            "chat_id": "123",
            "name": "Alex",
            "chat_type": "dm",
            "participant_count": 2,
            "recipients_summary": [{"name": "Alex"}],
            "last_message_info": {"time": "2026-01-01T00:00:00Z"},
        }
    )
    assert chat.conversation_id == "chat:123"
    assert chat.kind == "dm"
    assert chat.title == "Alex"


def test_normalize_channel_uses_chat_id() -> None:
    channel = normalize_channel(
        {
            "channel_id": "chan-9",
            "chat_id": "chat-99",
            "name": "Engineering",
            "unique_name": "engineering",
            "description": "Main room",
        }
    )
    assert channel.conversation_id == "channel:chan-9"
    assert channel.chat_id == "chat-99"
    assert channel.channel_unique_name == "engineering"


def test_normalize_channel_accepts_legacy_id_field() -> None:
    channel = normalize_channel(
        {
            "id": "chan-legacy",
            "chat_id": "chat-legacy",
            "name": "Legacy",
            "unique_name": "legacy-room",
        }
    )
    assert channel.conversation_id == "channel:chan-legacy"
    assert channel.source_id == "chan-legacy"


def test_normalize_message_reads_text_and_reactions() -> None:
    message = normalize_message(
        "chat-1",
        {
            "id": "msg-1",
            "time": "2026-01-01T00:00:00Z",
            "sender": {"id": "u1", "name": "Alex"},
            "content": {"text": "Hello"},
            "reactions": [{"reaction": ":thumbsup:", "count": 2, "users": [{"name": "Alex"}]}],
        },
    )
    assert message.text == "Hello"
    assert message.reactions[0].emoji == ":thumbsup:"
    assert message.reactions[0].count == 2


def test_normalize_message_replaces_mention_placeholders_with_names() -> None:
    message = normalize_message(
        "chat-1",
        {
            "id": "msg-1",
            "time": "2026-01-01T00:00:00Z",
            "sender": {"id": "u1", "name": "Alex"},
            "content": {"text": "Hello {@user-alpha} and {@user-beta}"},
            "mentions": [
                {"user_id": "user-alpha", "name": "User Alpha"},
                {"user_id": "user-beta", "name": "User Beta"},
            ],
        },
    )
    assert message.text == "Hello @User Alpha and @User Beta"


def test_normalize_message_leaves_unknown_mention_placeholders_unchanged() -> None:
    message = normalize_message(
        "chat-1",
        {
            "id": "msg-1",
            "time": "2026-01-01T00:00:00Z",
            "sender": {"id": "u1", "name": "Alex"},
            "content": {"text": "Hello {@user-alpha} and {@user-missing}"},
            "mentions": [{"user_id": "user-alpha", "name": "User Alpha"}],
        },
    )
    assert message.text == "Hello @User Alpha and {@user-missing}"


def test_normalize_message_replaces_mentions_from_mapping_payloads() -> None:
    message = normalize_message(
        "chat-1",
        {
            "id": "msg-1",
            "time": "2026-01-01T00:00:00Z",
            "sender": {"id": "u1", "name": "Alex"},
            "content": {"text": "Hello {@user-alpha}"},
            "mentions": {
                "user-alpha": {"id": "user-alpha", "name": "User Alpha", "dname": "@User Alpha"},
            },
        },
    )
    assert message.text == "Hello @User Alpha"


def test_normalize_file_message_uses_attachment_name_and_comment() -> None:
    message = normalize_message(
        "chat-1",
        {
            "id": "msg-file",
            "time": 1735689600000,
            "type": "file",
            "sender": {"id": "u1", "name": "Alex"},
            "mentions": {
                "user-alpha": {"id": "user-alpha", "name": "User Alpha", "dname": "@User Alpha"},
            },
            "content": {
                "file": {"name": "March 26_ 2026 - Invoice.pdf", "id": "file-1", "type": "application/pdf"},
                "comment": "Hello {@user-alpha}",
            },
        },
    )
    assert message.text == "[March 26_ 2026 - Invoice.pdf]\nHello @User Alpha"


def test_normalize_file_message_with_explicit_text_keeps_attachment_name() -> None:
    message = normalize_message(
        "chat-1",
        {
            "id": "msg-file",
            "time": 1735689600000,
            "type": "file",
            "sender": {"id": "u1", "name": "Alex"},
            "content": {
                "file": {"name": "diagram.png", "id": "file-1", "type": "image/png"},
                "text": "Please review the annotated image",
            },
        },
    )
    assert message.text == "[diagram.png]\nPlease review the annotated image"
