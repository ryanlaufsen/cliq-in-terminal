from cliq_terminal.models import ReactionSummary
from pathlib import Path

from cliq_terminal.models import Conversation, ReactionSummary
from cliq_terminal.store.db import Database
from cliq_terminal.sync.engine import SyncEngine, diff_reactions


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

    def list_channels(self) -> list[Conversation]:
        raise RuntimeError("channel fetch failed")

    def get_messages(self, chat_id: str, limit: int = 50) -> list:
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

    def list_channels(self) -> list[Conversation]:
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

    def get_messages(self, chat_id: str, limit: int = 50) -> list:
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
