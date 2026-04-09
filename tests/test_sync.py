from cliq_terminal.models import Conversation, Message, ReactionSummary
from cliq_terminal.store.db import Database
from cliq_terminal.sync.engine import SyncEngine, diff_reactions
from cliq_terminal.api.client import ZohoCliqPartialChannelsError


def test_diff_reactions_detects_increment() -> None:
    before = [ReactionSummary(emoji=":thumbsup:", count=1)]
    after = [ReactionSummary(emoji=":thumbsup:", count=2)]
    assert diff_reactions(before, after) == ":thumbsup: +1"


def test_diff_reactions_detects_multiple_changes() -> None:
    before = [ReactionSummary(emoji=":thumbsup:", count=1), ReactionSummary(emoji=":eyes:", count=1)]
    after = [ReactionSummary(emoji=":thumbsup:", count=3)]
    assert diff_reactions(before, after) == ":eyes: -1, :thumbsup: +2"


class _PartialFailureClient:
    def list_chats(self) -> list[Conversation]:
        return [
            Conversation(
                conversation_id="chat:1",
                source_id="1",
                kind="dm",
                title="Alex",
                chat_id="1",
            )
        ]

    def list_channels(self, oldest_non_channel_at: str | None = None) -> list[Conversation]:
        raise RuntimeError("channel fetch failed")

    def get_messages(self, chat_id: str, limit: int = 50) -> list[Message]:
        return []


def test_sync_once_keeps_chats_when_channels_fail() -> None:
    db = Database(":memory:")
    try:
        result = SyncEngine(db, _PartialFailureClient()).sync_once()
        assert [conversation.conversation_id for conversation in result.conversations] == ["chat:1"]
        assert result.errors == ["channel fetch failed"]
    finally:
        db.close()


class _PerConversationFailureClient:
    def list_chats(self) -> list[Conversation]:
        return [
            Conversation(
                conversation_id="chat:1",
                source_id="1",
                kind="dm",
                title="Alex",
                chat_id="1",
            )
        ]

    def list_channels(self, oldest_non_channel_at: str | None = None) -> list[Conversation]:
        return [
            Conversation(
                conversation_id="channel:9",
                source_id="9",
                kind="channel",
                title="Engineering",
                chat_id="chat-9",
                channel_unique_name="engineering",
            )
        ]

    def get_messages(self, chat_id: str, limit: int = 50) -> list[Message]:
        if chat_id == "1":
            raise RuntimeError("message fetch failed")
        return []


def test_sync_once_keeps_channels_visible_when_one_conversation_message_fetch_fails() -> None:
    db = Database(":memory:")
    try:
        result = SyncEngine(db, _PerConversationFailureClient()).sync_once()
        ids = [conversation.conversation_id for conversation in result.conversations]
        assert "chat:1" in ids
        assert "channel:9" in ids
        assert result.errors == ["message fetch failed"]
    finally:
        db.close()


class _UnreadTrackingClient:
    def __init__(self) -> None:
        self.calls = 0

    def list_chats(self) -> list[Conversation]:
        return [
            Conversation(
                conversation_id="chat:1",
                source_id="1",
                kind="dm",
                title="Alex",
                chat_id="1",
            )
        ]

    def list_channels(self, oldest_non_channel_at: str | None = None) -> list[Conversation]:
        return []

    def get_messages(self, chat_id: str, limit: int = 50) -> list[Message]:
        self.calls += 1
        if self.calls == 1:
            return [
                Message(
                    message_id="m1",
                    conversation_id="chat:1",
                    sender_id="u1",
                    sender_name="Alex",
                    sent_at="2026-01-01T00:00:00Z",
                    text="First",
                )
            ]
        return [
            Message(
                message_id="m1",
                conversation_id="chat:1",
                sender_id="u1",
                sender_name="Alex",
                sent_at="2026-01-01T00:00:00Z",
                text="First",
            ),
            Message(
                message_id="m2",
                conversation_id="chat:1",
                sender_id="u1",
                sender_name="Alex",
                sent_at="2026-01-01T00:01:00Z",
                text="Second",
            ),
        ]


def test_sync_once_tracks_unread_for_new_inbound_messages_after_initial_sync() -> None:
    db = Database(":memory:")
    try:
        client = _UnreadTrackingClient()
        engine = SyncEngine(db, client)

        first = engine.sync_once()
        assert first.events == []
        assert db.get_conversation("chat:1").unread_count == 0

        second = engine.sync_once()
        assert len(second.events) == 1
        assert second.events[0].event_type == "message"
        assert db.get_conversation("chat:1").unread_count == 1
    finally:
        db.close()


class _ChannelThrottleClient:
    def __init__(self) -> None:
        self.channel_calls = 0
        self.oldest_non_channel_at: str | None = None

    def list_chats(self) -> list[Conversation]:
        return [
            Conversation(
                conversation_id="chat:1",
                source_id="1",
                kind="dm",
                title="Alex",
                chat_id="1",
            )
        ]

    def list_channels(self, oldest_non_channel_at: str | None = None) -> list[Conversation]:
        self.channel_calls += 1
        self.oldest_non_channel_at = oldest_non_channel_at
        raise RuntimeError(
            'Cliq API error 429 for GET /channels: {"code":"request_limit_exceeded","message":"You have exceeded the URL throttle limits."}'
        )

    def get_messages(self, chat_id: str, limit: int = 50) -> list[Message]:
        return []


def test_sync_once_keeps_cached_channels_visible_when_channels_endpoint_is_throttled() -> None:
    db = Database(":memory:")
    try:
        db.upsert_conversation(
            Conversation(
                conversation_id="channel:9",
                source_id="9",
                kind="channel",
                title="Engineering",
                chat_id="chat-9",
                channel_unique_name="engineering",
            )
        )
        client = _ChannelThrottleClient()
        result = SyncEngine(db, client).sync_once()

        ids = [conversation.conversation_id for conversation in result.conversations]
        assert "chat:1" in ids
        assert "channel:9" in ids
        assert client.oldest_non_channel_at is None
        assert any("retry in" in error for error in result.errors)
        assert db.get_sync_value("channels_backoff_until") != ""
    finally:
        db.close()


def test_sync_once_skips_channels_endpoint_while_channel_backoff_is_active() -> None:
    db = Database(":memory:")
    try:
        db.set_sync_value("channels_backoff_until", "2099-01-01T00:00:00+00:00")
        db.upsert_conversation(
            Conversation(
                conversation_id="channel:9",
                source_id="9",
                kind="channel",
                title="Engineering",
                chat_id="chat-9",
                channel_unique_name="engineering",
            )
        )
        client = _ChannelThrottleClient()
        result = SyncEngine(db, client).sync_once()

        assert client.channel_calls == 0
        assert "channel:9" in [conversation.conversation_id for conversation in result.conversations]
        assert any("backoff active" in error for error in result.errors)
    finally:
        db.close()


class _ChannelPaginationWindowClient:
    def __init__(self) -> None:
        self.oldest_non_channel_at: str | None = None

    def list_chats(self) -> list[Conversation]:
        return [
            Conversation(
                conversation_id="chat:1",
                source_id="1",
                kind="dm",
                title="Alex",
                chat_id="1",
                last_message_at="2026-01-01T00:00:00+00:00",
            )
        ]

    def list_channels(self, oldest_non_channel_at: str | None = None) -> list[Conversation]:
        self.oldest_non_channel_at = oldest_non_channel_at
        return [
            Conversation(
                conversation_id="channel:9",
                source_id="9",
                kind="channel",
                title="Engineering",
                chat_id="chat-9",
                channel_unique_name="engineering",
                last_message_at="2026-02-01T00:00:00+00:00",
            )
        ]

    def get_messages(self, chat_id: str, limit: int = 50) -> list[Message]:
        return []


def test_sync_once_uses_oldest_dm_or_group_timestamp_to_bound_channel_pagination() -> None:
    db = Database(":memory:")
    try:
        client = _ChannelPaginationWindowClient()

        result = SyncEngine(db, client).sync_once()

        assert client.oldest_non_channel_at == "2026-01-01T00:00:00+00:00"
        ids = [conversation.conversation_id for conversation in result.conversations]
        assert ids == ["channel:9", "chat:1"]
    finally:
        db.close()


class _PartialChannelsThrottleClient:
    def list_chats(self) -> list[Conversation]:
        return [
            Conversation(
                conversation_id="chat:1",
                source_id="1",
                kind="dm",
                title="Alex",
                chat_id="1",
                last_message_at="2026-01-01T00:00:00+00:00",
            )
        ]

    def list_channels(self, oldest_non_channel_at: str | None = None) -> list[Conversation]:
        raise ZohoCliqPartialChannelsError(
            'Cliq API error 429 for GET /channels: {"code":"request_limit_exceeded","message":"You have exceeded the URL throttle limits."}',
            channels=[
                Conversation(
                    conversation_id="channel:9",
                    source_id="9",
                    kind="channel",
                    title="Engineering",
                    chat_id="chat-9",
                    channel_unique_name="engineering",
                    last_message_at="2026-02-01T00:00:00+00:00",
                )
            ],
        )

    def get_messages(self, chat_id: str, limit: int = 50) -> list[Message]:
        return []


def test_sync_once_keeps_partial_channels_visible_when_later_channel_page_is_throttled() -> None:
    db = Database(":memory:")
    try:
        result = SyncEngine(db, _PartialChannelsThrottleClient()).sync_once()

        ids = [conversation.conversation_id for conversation in result.conversations]
        assert ids == ["channel:9", "chat:1"]
        assert any("kept 1 channels" in error for error in result.errors)
        assert db.get_sync_value("channels_backoff_until") != ""
    finally:
        db.close()


class _MutedConversationClient:
    def __init__(self) -> None:
        self.calls: list[str] = []

    def list_chats(self) -> list[Conversation]:
        return [
            Conversation(
                conversation_id="chat:1",
                source_id="1",
                kind="dm",
                title="Alex",
                chat_id="1",
            )
        ]

    def list_channels(self, oldest_non_channel_at: str | None = None) -> list[Conversation]:
        return [
            Conversation(
                conversation_id="channel:9",
                source_id="9",
                kind="channel",
                title="Engineering",
                chat_id="chat-9",
                channel_unique_name="engineering",
                raw_json='{"muted_interval":"292278994-08-16T23:12:55-08:00"}',
            )
        ]

    def get_messages(self, chat_id: str, limit: int = 50) -> list[Message]:
        self.calls.append(chat_id)
        return []


def test_sync_once_skips_message_fetch_for_currently_muted_conversations() -> None:
    db = Database(":memory:")
    try:
        client = _MutedConversationClient()
        result = SyncEngine(db, client).sync_once()

        assert client.calls == ["1"]
        assert {conversation.conversation_id for conversation in result.conversations} == {"channel:9", "chat:1"}
    finally:
        db.close()


def test_sync_once_fetches_messages_when_muted_interval_is_inactive() -> None:
    db = Database(":memory:")
    try:
        client = _MutedConversationClient()

        def unmuted_channels(oldest_non_channel_at: str | None = None) -> list[Conversation]:
            return [
                Conversation(
                    conversation_id="channel:9",
                    source_id="9",
                    kind="channel",
                    title="Engineering",
                    chat_id="chat-9",
                    channel_unique_name="engineering",
                    raw_json='{"muted_interval":"2022-12-01T16:52:46-08:00"}',
                )
            ]

        client.list_channels = unmuted_channels
        SyncEngine(db, client).sync_once()

        assert client.calls == ["1", "chat-9"]
    finally:
        db.close()


def test_sync_once_skips_message_fetch_for_locally_muted_chat() -> None:
    db = Database(":memory:")
    try:
        client = _MutedConversationClient()
        db.set_local_conversation_muted("chat:1", True)

        def unmuted_channels(oldest_non_channel_at: str | None = None) -> list[Conversation]:
            return [
                Conversation(
                    conversation_id="channel:9",
                    source_id="9",
                    kind="channel",
                    title="Engineering",
                    chat_id="chat-9",
                    channel_unique_name="engineering",
                    raw_json='{"muted_interval":"2022-12-01T16:52:46-08:00"}',
                )
            ]

        client.list_channels = unmuted_channels

        result = SyncEngine(db, client).sync_once()

        assert client.calls == ["chat-9"]
        assert {conversation.conversation_id for conversation in result.conversations} == {"channel:9", "chat:1"}
    finally:
        db.close()
