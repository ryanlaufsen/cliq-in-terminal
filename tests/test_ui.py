import asyncio
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

from textual.app import App, ComposeResult
from textual.events import AppFocus
from textual.widgets import Select

from cliq_terminal.config import AppConfig
from cliq_terminal.models import Conversation, Message
from cliq_terminal.store.db import Database
from cliq_terminal.sync.engine import SyncResult
import cliq_terminal.ui.retry_countdown as retry_countdown
from cliq_terminal.ui.app import CliqTerminalApp
from cliq_terminal.ui.app import ConversationSelected
from cliq_terminal.ui.app import ConversationList, MessageList
from cliq_terminal.ui.app import format_message_body_for_list
from cliq_terminal.ui.app import format_message_timestamp
from cliq_terminal.ui.app import MessageSelected
from cliq_terminal.ui.app import MutedConversationScreen
from cliq_terminal.ui.app import REACTION_SHORTCODES, ReactionPickerScreen


class _ConversationListTestApp(App[None]):
    def compose(self) -> ComposeResult:
        yield ConversationList(id="conversations")


def _make_config(tmp_path: Path, **overrides: str) -> AppConfig:
    base = {
        "client_id": "",
        "client_secret": "",
        "redirect_uri": "http://localhost:8765/callback",
        "refresh_token": "",
        "accounts_base": "https://accounts.zoho.com",
        "api_base": "https://cliq.zoho.com",
        "poll_interval_seconds": 30,
        "focus_policy": "notify_on_unknown",
        "terminal_title": "Cliq in Terminal",
        "db_path": tmp_path / "cliq.sqlite3",
        "token_path": tmp_path / "tokens.json",
    }
    base.update(overrides)
    return AppConfig(**base)


def test_conversation_list_can_refresh_items_without_duplicate_ids() -> None:
    conversations = [
        Conversation(
            conversation_id="chat:1",
            source_id="1",
            kind="dm",
            title="Alex",
            chat_id="1",
        ),
        Conversation(
            conversation_id="chat:2",
            source_id="2",
            kind="group",
            title="Engineering",
            chat_id="2",
        ),
    ]

    async def exercise() -> None:
        app = _ConversationListTestApp()
        async with app.run_test() as pilot:
            conversation_list = app.query_one("#conversations", ConversationList)
            conversation_list.set_items(conversations)
            conversation_list.set_items(conversations)
            await pilot.pause()
            await pilot.pause()

            items = list(conversation_list.query("ListItem"))
            assert len(items) == 2
            assert [item.name for item in items] == ["chat:1", "chat:2"]

    asyncio.run(exercise())


def test_app_starts_in_auth_mode_when_required_config_is_missing(tmp_path: Path) -> None:
    async def exercise() -> None:
        db = Database(":memory:")
        try:
            app = CliqTerminalApp(_make_config(tmp_path), db)
            async with app.run_test() as pilot:
                await pilot.pause()
                summary = str(app.query_one("#auth_summary").renderable)
                assert app.app_mode == "auth"
                assert "Missing required config" in summary
        finally:
            db.close()

    asyncio.run(exercise())


def test_auth_screen_can_copy_consent_url(tmp_path: Path, monkeypatch) -> None:
    copied: list[str] = []

    async def exercise() -> None:
        db = Database(":memory:")
        try:
            app = CliqTerminalApp(_make_config(tmp_path, client_id="client-id"), db)
            monkeypatch.setattr(app, "copy_to_clipboard", copied.append)
            async with app.run_test() as pilot:
                await pilot.pause()
                app.action_copy_auth_url()
                await pilot.pause()
                assert copied
                assert "oauth/v2/auth" in copied[0]
        finally:
            db.close()

    asyncio.run(exercise())


def test_auth_screen_can_save_client_credentials_without_manual_env_edits(tmp_path: Path, monkeypatch) -> None:
    async def exercise() -> None:
        db = Database(":memory:")
        env_path = tmp_path / ".env"
        env_path.write_text("ZOHO_CLIQ_REDIRECT_URI=http://localhost:8765/callback\n", encoding="utf-8")
        monkeypatch.chdir(tmp_path)
        try:
            app = CliqTerminalApp(_make_config(tmp_path), db)
            async with app.run_test() as pilot:
                await pilot.pause()

                app.query_one("#client_id_input").value = "client-id"
                app.query_one("#client_secret_input").value = "client-secret"
                app.action_save_auth_config()
                await pilot.pause()

                summary = str(app.query_one("#auth_summary").renderable)
                auth_url = str(app.query_one("#auth_url").renderable)
                env_contents = env_path.read_text(encoding="utf-8")

                assert app.config.client_id == "client-id"
                assert app.config.client_secret == "client-secret"
                assert "No refresh token found" in summary
                assert "oauth/v2/auth" in auth_url
                assert "client_id=client-id" in auth_url
                assert "ZOHO_CLIQ_CLIENT_ID=client-id" in env_contents
                assert "ZOHO_CLIQ_CLIENT_SECRET=client-secret" in env_contents
        finally:
            db.close()

    asyncio.run(exercise())


def test_logout_clears_saved_tokens_and_returns_to_auth_mode(tmp_path: Path, monkeypatch) -> None:
    async def exercise() -> None:
        db = Database(":memory:")
        env_path = tmp_path / ".env"
        env_path.write_text(
            "\n".join(
                [
                    "ZOHO_CLIQ_CLIENT_ID=client-id",
                    "ZOHO_CLIQ_CLIENT_SECRET=client-secret",
                    "ZOHO_CLIQ_REDIRECT_URI=http://localhost:8765/callback",
                    "ZOHO_CLIQ_REFRESH_TOKEN=refresh-token",
                    "",
                ]
            ),
            encoding="utf-8",
        )
        token_path = tmp_path / "tokens.json"
        token_path.write_text(
            json.dumps(
                {
                    "access_token": "access-token",
                    "refresh_token": "refresh-token",
                    "expires_at": "2099-01-01T00:00:00+00:00",
                    "scope": "scope",
                    "api_domain": "https://cliq.zoho.com",
                    "token_type": "Bearer",
                }
            ),
            encoding="utf-8",
        )
        monkeypatch.chdir(tmp_path)
        try:
            app = CliqTerminalApp(
                _make_config(
                    tmp_path,
                    client_id="client-id",
                    client_secret="client-secret",
                    refresh_token="refresh-token",
                ),
                db,
            )
            monkeypatch.setattr(app, "action_refresh", lambda: None)

            async with app.run_test() as pilot:
                await pilot.pause()
                app.action_logout()
                await pilot.pause()

                summary = str(app.query_one("#auth_summary").renderable)
                env_contents = env_path.read_text(encoding="utf-8")

                assert app.app_mode == "auth"
                assert app.config.refresh_token == ""
                assert app.client is None
                assert app.sync_engine is None
                assert "No refresh token found" in summary
                assert "ZOHO_CLIQ_REFRESH_TOKEN=" in env_contents
                assert '"refresh_token": "refresh-token"' not in token_path.read_text(encoding="utf-8")
        finally:
            db.close()

    asyncio.run(exercise())


def test_app_can_render_cached_conversation_in_main_mode(tmp_path: Path, monkeypatch) -> None:
    async def exercise() -> None:
        db = Database(":memory:")
        try:
            app = CliqTerminalApp(
                _make_config(
                    tmp_path,
                    client_id="client-id",
                    client_secret="client-secret",
                    refresh_token="refresh-token",
                ),
                db,
            )
            monkeypatch.setattr(app, "action_refresh", lambda: None)

            async with app.run_test() as pilot:
                db.upsert_conversation(
                    Conversation(
                        conversation_id="chat:1",
                        source_id="1",
                        kind="dm",
                        title="Alex",
                        chat_id="1",
                    )
                )
                db.upsert_message(
                    Message(
                        message_id="m1",
                        conversation_id="chat:1",
                        sender_id="u1",
                        sender_name="Alex",
                        sent_at="2026-01-01T00:00:00Z",
                        text="Hello from cache",
                    )
                )

                app._apply_sync_result(
                    SyncResult(
                        events=[],
                        conversations=db.list_conversations(),
                        errors=[],
                    )
                )
                await pilot.pause()
                await pilot.pause()

                messages = app.query_one("#messages", MessageList)
                status = str(app.query_one("#status").renderable)
                message_items = list(messages.query("ListItem"))
                message_label = message_items[-1].query_one("Label")
                assert app.app_mode == "main"
                assert app.selected_conversation_id == "chat:1"
                assert app.focused is messages
                assert "Hello from cache" in str(message_label.renderable)
                assert "Viewing Alex" in status
        finally:
            db.close()

    asyncio.run(exercise())


def test_file_message_renders_attachment_name_and_shows_open_button(tmp_path: Path, monkeypatch) -> None:
    async def exercise() -> None:
        db = Database(":memory:")
        try:
            app = CliqTerminalApp(
                _make_config(
                    tmp_path,
                    client_id="client-id",
                    client_secret="client-secret",
                    refresh_token="refresh-token",
                ),
                db,
            )
            monkeypatch.setattr(app, "action_refresh", lambda: None)

            async with app.run_test() as pilot:
                db.upsert_conversation(
                    Conversation(
                        conversation_id="chat:1",
                        source_id="1",
                        kind="dm",
                        title="Alex",
                        chat_id="1",
                    )
                )
                db.upsert_message(
                    Message(
                        message_id="m-file",
                        conversation_id="chat:1",
                        sender_id="u1",
                        sender_name="Alex",
                        sent_at="1735689600000",
                        text="[Invoice.pdf]\nPlease review",
                        raw_payload={
                            "id": "m-file",
                            "time": 1735689600000,
                            "type": "file",
                            "content": {
                                "file": {"name": "Invoice.pdf", "id": "file-1", "type": "application/pdf"},
                                "comment": "Please review",
                            },
                        },
                    )
                )

                app._apply_sync_result(
                    SyncResult(
                        events=[],
                        conversations=db.list_conversations(),
                        errors=[],
                    )
                )
                await pilot.pause()
                await pilot.pause()

                message_label = app.query_one("#messages", MessageList).query("Label").last()
                assert "[Invoice.pdf]" in str(message_label.renderable)
                assert not app.query_one("#attachment_actions").has_class("hidden")
        finally:
            db.close()

    asyncio.run(exercise())


def test_main_ui_hides_muted_conversations_from_visible_list(tmp_path: Path, monkeypatch) -> None:
    async def exercise() -> None:
        db = Database(":memory:")
        try:
            app = CliqTerminalApp(
                _make_config(
                    tmp_path,
                    client_id="client-id",
                    client_secret="client-secret",
                    refresh_token="refresh-token",
                ),
                db,
            )
            monkeypatch.setattr(app, "action_refresh", lambda: None)

            async with app.run_test() as pilot:
                db.upsert_conversation(
                    Conversation(
                        conversation_id="channel:muted",
                        source_id="muted",
                        kind="channel",
                        title="#Muted",
                        chat_id="chat-muted",
                        raw_json='{"muted_interval":"292278994-08-16T23:12:55-08:00"}',
                    )
                )
                db.upsert_conversation(
                    Conversation(
                        conversation_id="chat:1",
                        source_id="1",
                        kind="dm",
                        title="Alex",
                        chat_id="1",
                    )
                )

                app._apply_sync_result(
                    SyncResult(
                        events=[],
                        conversations=db.list_conversations(),
                        errors=[],
                    )
                )
                await pilot.pause()
                await pilot.pause()

                items = list(app.query_one("#conversations", ConversationList).query("ListItem"))
                assert [item.name for item in items] == ["chat:1"]
                assert app.selected_conversation_id == "chat:1"
        finally:
            db.close()

    asyncio.run(exercise())


def test_hidden_muted_selected_conversation_falls_back_to_first_visible(tmp_path: Path, monkeypatch) -> None:
    async def exercise() -> None:
        db = Database(":memory:")
        try:
            app = CliqTerminalApp(
                _make_config(
                    tmp_path,
                    client_id="client-id",
                    client_secret="client-secret",
                    refresh_token="refresh-token",
                ),
                db,
            )
            monkeypatch.setattr(app, "action_refresh", lambda: None)

            async with app.run_test() as pilot:
                db.upsert_conversation(
                    Conversation(
                        conversation_id="channel:muted",
                        source_id="muted",
                        kind="channel",
                        title="#Muted",
                        chat_id="chat-muted",
                        raw_json='{"muted_interval":"292278994-08-16T23:12:55-08:00"}',
                    )
                )
                db.upsert_message(
                    Message(
                        message_id="m-muted",
                        conversation_id="channel:muted",
                        sender_id="u1",
                        sender_name="Muted",
                        sent_at="2026-01-01T00:00:00Z",
                        text="Hidden",
                    )
                )
                db.upsert_conversation(
                    Conversation(
                        conversation_id="chat:1",
                        source_id="1",
                        kind="dm",
                        title="Alex",
                        chat_id="1",
                    )
                )
                db.upsert_message(
                    Message(
                        message_id="m1",
                        conversation_id="chat:1",
                        sender_id="u1",
                        sender_name="Alex",
                        sent_at="2026-01-01T00:00:00Z",
                        text="Visible",
                    )
                )

                app.selected_conversation_id = "channel:muted"
                app._apply_sync_result(
                    SyncResult(
                        events=[],
                        conversations=db.list_conversations(),
                        errors=[],
                    )
                )
                await pilot.pause()
                await pilot.pause()

                assert app.selected_conversation_id == "chat:1"
                labels = [str(label.renderable) for label in app.query_one("#messages", MessageList).query("Label")]
                assert any("Visible" in label for label in labels)
                assert all("Hidden" not in label for label in labels)
        finally:
            db.close()

    asyncio.run(exercise())


def test_local_mute_action_hides_selected_chat_from_visible_list(tmp_path: Path, monkeypatch) -> None:
    async def exercise() -> None:
        db = Database(":memory:")
        try:
            app = CliqTerminalApp(
                _make_config(
                    tmp_path,
                    client_id="client-id",
                    client_secret="client-secret",
                    refresh_token="refresh-token",
                ),
                db,
            )
            monkeypatch.setattr(app, "action_refresh", lambda: None)

            async with app.run_test() as pilot:
                db.upsert_conversation(
                    Conversation(
                        conversation_id="chat:1",
                        source_id="1",
                        kind="dm",
                        title="Alex",
                        chat_id="1",
                    )
                )
                db.upsert_message(
                    Message(
                        message_id="m1",
                        conversation_id="chat:1",
                        sender_id="u1",
                        sender_name="Alex",
                        sent_at="2026-01-01T00:00:00Z",
                        text="Visible",
                    )
                )
                db.upsert_conversation(
                    Conversation(
                        conversation_id="chat:2",
                        source_id="2",
                        kind="dm",
                        title="Jane",
                        chat_id="2",
                    )
                )
                db.upsert_message(
                    Message(
                        message_id="m2",
                        conversation_id="chat:2",
                        sender_id="u2",
                        sender_name="Jane",
                        sent_at="2026-01-02T00:00:00Z",
                        text="Fallback",
                    )
                )

                app.selected_conversation_id = "chat:1"
                app._apply_sync_result(
                    SyncResult(
                        events=[],
                        conversations=db.list_conversations(),
                        errors=[],
                    )
                )
                await pilot.pause()
                app.action_mute_conversation_locally()
                await pilot.pause()
                await pilot.pause()

                items = list(app.query_one("#conversations", ConversationList).query("ListItem"))
                assert [item.name for item in items] == ["chat:2"]
                assert app.selected_conversation_id == "chat:2"
                assert "chat:1" in db.get_local_muted_conversation_ids()
        finally:
            db.close()

    asyncio.run(exercise())


def test_manage_muted_conversations_can_unhide_local_muted_chat(tmp_path: Path, monkeypatch) -> None:
    async def exercise() -> None:
        db = Database(":memory:")
        try:
            app = CliqTerminalApp(
                _make_config(
                    tmp_path,
                    client_id="client-id",
                    client_secret="client-secret",
                    refresh_token="refresh-token",
                ),
                db,
            )
            monkeypatch.setattr(app, "action_refresh", lambda: None)

            async with app.run_test() as pilot:
                db.upsert_conversation(
                    Conversation(
                        conversation_id="chat:1",
                        source_id="1",
                        kind="dm",
                        title="Alex",
                        chat_id="1",
                    )
                )
                db.upsert_message(
                    Message(
                        message_id="m1",
                        conversation_id="chat:1",
                        sender_id="u1",
                        sender_name="Alex",
                        sent_at="2026-01-01T00:00:00Z",
                        text="Visible",
                    )
                )
                db.set_local_conversation_muted("chat:1", True)

                app._apply_sync_result(
                    SyncResult(
                        events=[],
                        conversations=db.list_conversations(),
                        errors=[],
                    )
                )
                await pilot.pause()
                app._unmute_local_conversation("chat:1")
                await pilot.pause()
                await pilot.pause()

                items = list(app.query_one("#conversations", ConversationList).query("ListItem"))
                assert [item.name for item in items] == ["chat:1"]
                assert app.selected_conversation_id == "chat:1"
                assert db.get_local_muted_conversation_ids() == set()
        finally:
            db.close()

    asyncio.run(exercise())


def test_main_focus_shortcuts_are_disabled_while_muted_list_modal_is_open(tmp_path: Path, monkeypatch) -> None:
    async def exercise() -> None:
        db = Database(":memory:")
        try:
            app = CliqTerminalApp(
                _make_config(
                    tmp_path,
                    client_id="client-id",
                    client_secret="client-secret",
                    refresh_token="refresh-token",
                ),
                db,
            )
            monkeypatch.setattr(app, "action_refresh", lambda: None)

            async with app.run_test() as pilot:
                db.upsert_conversation(
                    Conversation(
                        conversation_id="chat:1",
                        source_id="1",
                        kind="dm",
                        title="Alex",
                        chat_id="1",
                    )
                )
                db.set_local_conversation_muted("chat:1", True)

                app._apply_sync_result(
                    SyncResult(
                        events=[],
                        conversations=db.list_conversations(),
                        errors=[],
                    )
                )
                await pilot.pause()

                app.action_manage_muted_conversations()
                await pilot.pause()
                modal = app.screen
                assert isinstance(modal, MutedConversationScreen)

                await pilot.press("c")
                await pilot.pause()
                assert app.screen is modal

                await pilot.press("v")
                await pilot.pause()
                assert app.screen is modal

                await pilot.press("m")
                await pilot.pause()

                assert app.screen is modal
        finally:
            db.close()

    asyncio.run(exercise())


def test_message_selected_events_are_ignored_while_muted_list_modal_is_open(tmp_path: Path, monkeypatch) -> None:
    async def exercise() -> None:
        db = Database(":memory:")
        try:
            app = CliqTerminalApp(
                _make_config(
                    tmp_path,
                    client_id="client-id",
                    client_secret="client-secret",
                    refresh_token="refresh-token",
                ),
                db,
            )
            monkeypatch.setattr(app, "action_refresh", lambda: None)

            async with app.run_test() as pilot:
                db.upsert_conversation(
                    Conversation(
                        conversation_id="chat:1",
                        source_id="1",
                        kind="dm",
                        title="Alex",
                        chat_id="1",
                    )
                )
                db.upsert_message(
                    Message(
                        message_id="m1",
                        conversation_id="chat:1",
                        sender_id="u1",
                        sender_name="Alex",
                        sent_at="2026-01-01T00:00:00Z",
                        text="Visible",
                    )
                )
                db.set_local_conversation_muted("chat:1", True)

                app._apply_sync_result(
                    SyncResult(
                        events=[],
                        conversations=db.list_conversations(),
                        errors=[],
                    )
                )
                await pilot.pause()

                app.action_manage_muted_conversations()
                await pilot.pause()
                modal = app.screen
                assert isinstance(modal, MutedConversationScreen)

                app.post_message(MessageSelected("m1"))
                await pilot.pause()

                assert app.screen is modal
        finally:
            db.close()

    asyncio.run(exercise())


def test_loading_indicators_do_not_crash_while_muted_list_modal_is_open(tmp_path: Path, monkeypatch) -> None:
    async def exercise() -> None:
        db = Database(":memory:")
        try:
            app = CliqTerminalApp(
                _make_config(
                    tmp_path,
                    client_id="client-id",
                    client_secret="client-secret",
                    refresh_token="refresh-token",
                ),
                db,
            )
            monkeypatch.setattr(app, "action_refresh", lambda: None)

            async with app.run_test() as pilot:
                db.upsert_conversation(
                    Conversation(
                        conversation_id="chat:1",
                        source_id="1",
                        kind="dm",
                        title="Alex",
                        chat_id="1",
                    )
                )
                db.set_local_conversation_muted("chat:1", True)

                app._apply_sync_result(
                    SyncResult(
                        events=[],
                        conversations=db.list_conversations(),
                        errors=[],
                    )
                )
                await pilot.pause()

                app.action_manage_muted_conversations()
                await pilot.pause()
                modal = app.screen
                assert isinstance(modal, MutedConversationScreen)

                app._set_refreshing(True)
                app._set_history_loading(True)
                await pilot.pause()
                assert app.screen is modal

                app._set_refreshing(False)
                app._set_history_loading(False)
                await pilot.pause()
                assert app.screen is modal
        finally:
            db.close()

    asyncio.run(exercise())


def test_apply_sync_result_does_not_crash_with_muted_modal_open(tmp_path: Path, monkeypatch) -> None:
    async def exercise() -> None:
        db = Database(":memory:")
        try:
            app = CliqTerminalApp(
                _make_config(
                    tmp_path,
                    client_id="client-id",
                    client_secret="client-secret",
                    refresh_token="refresh-token",
                ),
                db,
            )
            monkeypatch.setattr(app, "action_refresh", lambda: None)

            async with app.run_test() as pilot:
                db.upsert_conversation(
                    Conversation(
                        conversation_id="chat:1",
                        source_id="1",
                        kind="dm",
                        title="Alex",
                        chat_id="1",
                    )
                )
                db.set_local_conversation_muted("chat:1", True)

                app._apply_sync_result(
                    SyncResult(
                        events=[],
                        conversations=db.list_conversations(),
                        errors=[],
                    )
                )
                await pilot.pause()

                app.action_manage_muted_conversations()
                await pilot.pause()
                modal = app.screen
                assert isinstance(modal, MutedConversationScreen)

                result = SyncResult(
                    events=[],
                    conversations=[
                        Conversation(
                            conversation_id="chat:2",
                            source_id="2",
                            kind="dm",
                            title="Jane",
                            chat_id="2",
                        )
                    ],
                    errors=[],
                )
                app._apply_sync_result(result)
                await pilot.pause()
                assert app.screen is modal
        finally:
            db.close()

    asyncio.run(exercise())


def test_muted_list_modal_supports_u_shortcut_to_unhide_selected_conversation(tmp_path: Path, monkeypatch) -> None:
    async def exercise() -> None:
        db = Database(":memory:")
        try:
            app = CliqTerminalApp(
                _make_config(
                    tmp_path,
                    client_id="client-id",
                    client_secret="client-secret",
                    refresh_token="refresh-token",
                ),
                db,
            )
            monkeypatch.setattr(app, "action_refresh", lambda: None)

            async with app.run_test() as pilot:
                db.upsert_conversation(
                    Conversation(
                        conversation_id="chat:1",
                        source_id="1",
                        kind="dm",
                        title="Alex",
                        chat_id="1",
                    )
                )
                db.upsert_message(
                    Message(
                        message_id="m1",
                        conversation_id="chat:1",
                        sender_id="u1",
                        sender_name="Alex",
                        sent_at="2026-01-01T00:00:00Z",
                        text="Visible",
                    )
                )
                db.set_local_conversation_muted("chat:1", True)

                app._apply_sync_result(
                    SyncResult(
                        events=[],
                        conversations=db.list_conversations(),
                        errors=[],
                    )
                )
                await pilot.pause()

                app.action_manage_muted_conversations()
                await pilot.pause()
                await pilot.press("u")
                await pilot.pause()
                await pilot.pause()

                items = list(app.query_one("#conversations", ConversationList).query("ListItem"))
                assert [item.name for item in items] == ["chat:1"]
                assert app.selected_conversation_id == "chat:1"
                assert db.get_local_muted_conversation_ids() == set()
        finally:
            db.close()

    asyncio.run(exercise())


def test_muted_list_modal_shows_unhide_shortcut_hint(tmp_path: Path, monkeypatch) -> None:
    async def exercise() -> None:
        db = Database(":memory:")
        try:
            app = CliqTerminalApp(
                _make_config(
                    tmp_path,
                    client_id="client-id",
                    client_secret="client-secret",
                    refresh_token="refresh-token",
                ),
                db,
            )
            monkeypatch.setattr(app, "action_refresh", lambda: None)

            async with app.run_test() as pilot:
                db.upsert_conversation(
                    Conversation(
                        conversation_id="chat:1",
                        source_id="1",
                        kind="dm",
                        title="Alex",
                        chat_id="1",
                    )
                )
                db.set_local_conversation_muted("chat:1", True)

                app._apply_sync_result(
                    SyncResult(
                        events=[],
                        conversations=db.list_conversations(),
                        errors=[],
                    )
                )
                await pilot.pause()

                app.action_manage_muted_conversations()
                await pilot.pause()

                hint = str(app.screen.query_one("#muted_conversation_hint").renderable)
                assert "Press u or Enter" in hint
                assert "unhide" in hint.lower()
        finally:
            db.close()

    asyncio.run(exercise())


def test_muted_list_modal_keeps_action_buttons_visible(tmp_path: Path, monkeypatch) -> None:
    async def exercise() -> None:
        db = Database(":memory:")
        try:
            app = CliqTerminalApp(
                _make_config(
                    tmp_path,
                    client_id="client-id",
                    client_secret="client-secret",
                    refresh_token="refresh-token",
                ),
                db,
            )
            monkeypatch.setattr(app, "action_refresh", lambda: None)

            async with app.run_test(size=(80, 12)) as pilot:
                db.upsert_conversation(
                    Conversation(
                        conversation_id="chat:1",
                        source_id="1",
                        kind="dm",
                        title="Alex",
                        chat_id="1",
                    )
                )
                db.set_local_conversation_muted("chat:1", True)

                app._apply_sync_result(
                    SyncResult(
                        events=[],
                        conversations=db.list_conversations(),
                        errors=[],
                    )
                )
                await pilot.pause()

                app.action_manage_muted_conversations()
                await pilot.pause()

                modal = app.screen
                assert isinstance(modal, MutedConversationScreen)
                assert modal.query_one("#muted_conversation_apply").display is not False
                assert modal.query_one("#muted_conversation_cancel").display is not False
        finally:
            db.close()

    asyncio.run(exercise())


def test_message_timestamp_formats_in_local_time() -> None:
    assert format_message_timestamp(
        "1735689600000",
        local_tz=timezone(timedelta(hours=-5)),
    ) == "2024-12-31 19:00"


def test_attachment_message_body_is_compacted_for_list_display() -> None:
    message = Message(
        message_id="m1",
        conversation_id="chat:1",
        sender_id="u1",
        sender_name="Jane",
        sent_at="1735689600000",
        text="[image.png]\nyes also to campuship",
        raw_payload={
            "time": 1735689600000,
            "type": "file",
            "content": {
                "file": {"name": "image.png", "id": "file-1", "type": "image/png"},
                "comment": "yes also to campuship",
            },
        },
    )
    assert format_message_body_for_list(message) == "[image.png] yes also to campuship"


def test_cached_attachment_message_with_text_renders_attachment_label(tmp_path: Path, monkeypatch) -> None:
    async def exercise() -> None:
        db = Database(":memory:")
        try:
            app = CliqTerminalApp(
                _make_config(
                    tmp_path,
                    client_id="client-id",
                    client_secret="client-secret",
                    refresh_token="refresh-token",
                ),
                db,
            )
            monkeypatch.setattr(app, "action_refresh", lambda: None)

            async with app.run_test() as pilot:
                db.upsert_conversation(
                    Conversation(
                        conversation_id="chat:1",
                        source_id="1",
                        kind="dm",
                        title="Alex",
                        chat_id="1",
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
                        json.dumps(
                            {
                                "id": "m-file",
                                "time": 1735689600000,
                                "type": "file",
                                "content": {
                                    "file": {"name": "diagram.png", "id": "file-1", "type": "image/png"},
                                    "text": "Please review the annotated image",
                                },
                            }
                        ),
                    ),
                )
                db.conn.commit()

                app._apply_sync_result(
                    SyncResult(
                        events=[],
                        conversations=db.list_conversations(),
                        errors=[],
                    )
                )
                await pilot.pause()
                await pilot.pause()

                message_label = app.query_one("#messages", MessageList).query("Label").last()
                assert "[diagram.png]" in str(message_label.renderable)
                assert "Please review the annotated image" in str(message_label.renderable)
        finally:
            db.close()

    asyncio.run(exercise())


def test_selected_message_status_shows_timestamp_not_message_id(tmp_path: Path, monkeypatch) -> None:
    async def exercise() -> None:
        db = Database(":memory:")
        try:
            app = CliqTerminalApp(
                _make_config(
                    tmp_path,
                    client_id="client-id",
                    client_secret="client-secret",
                    refresh_token="refresh-token",
                ),
                db,
            )
            monkeypatch.setattr(app, "action_refresh", lambda: None)

            async with app.run_test() as pilot:
                db.upsert_conversation(
                    Conversation(
                        conversation_id="chat:1",
                        source_id="1",
                        kind="dm",
                        title="Alex",
                        chat_id="1",
                    )
                )
                db.upsert_message(
                    Message(
                        message_id="m1",
                        conversation_id="chat:1",
                        sender_id="u1",
                        sender_name="Alex",
                        sent_at="1735689600000",
                        text="Hello",
                        raw_payload={"time": 1735689600000},
                    )
                )

                app._apply_sync_result(
                    SyncResult(
                        events=[],
                        conversations=db.list_conversations(),
                        errors=[],
                    )
                )
                await pilot.pause()
                app.handle_message_selected(MessageSelected("m1"))
                await pilot.pause()

                status = str(app.query_one("#status").renderable)
                assert "message m1" not in status
                assert "Viewing Alex | " in status
        finally:
            db.close()

    asyncio.run(exercise())


def test_cached_legacy_file_message_with_blank_text_renders_attachment_label(tmp_path: Path, monkeypatch) -> None:
    async def exercise() -> None:
        db = Database(":memory:")
        try:
            app = CliqTerminalApp(
                _make_config(
                    tmp_path,
                    client_id="client-id",
                    client_secret="client-secret",
                    refresh_token="refresh-token",
                ),
                db,
            )
            monkeypatch.setattr(app, "action_refresh", lambda: None)

            async with app.run_test() as pilot:
                db.upsert_conversation(
                    Conversation(
                        conversation_id="chat:1",
                        source_id="1",
                        kind="dm",
                        title="Alex",
                        chat_id="1",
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
                        "",
                        None,
                        0,
                        json.dumps(
                            {
                                "id": "m-file",
                                "time": 1735689600000,
                                "type": "file",
                                "content": {
                                    "file": {"name": "legacy-image.png", "id": "file-1", "type": "image/png"},
                                    "comment": "cached comment",
                                },
                            }
                        ),
                    ),
                )
                db.conn.commit()

                app._apply_sync_result(
                    SyncResult(
                        events=[],
                        conversations=db.list_conversations(),
                        errors=[],
                    )
                )
                await pilot.pause()
                await pilot.pause()

                message_label = app.query_one("#messages", MessageList).query("Label").last()
                assert message_label.markup is False
                assert "[legacy-image.png]" in str(message_label.renderable)
                assert "cached comment" in str(message_label.renderable)
        finally:
            db.close()

    asyncio.run(exercise())


def test_open_attachment_downloads_file_and_opens_browser(tmp_path: Path, monkeypatch) -> None:
    class _AttachmentClient:
        def __init__(self) -> None:
            self.calls: list[str] = []

        def download_file(self, file_id: str) -> tuple[bytes, str]:
            self.calls.append(file_id)
            return b"%PDF-1.7", "application/pdf"

    async def exercise() -> None:
        db = Database(":memory:")
        try:
            app = CliqTerminalApp(
                _make_config(
                    tmp_path,
                    client_id="client-id",
                    client_secret="client-secret",
                    refresh_token="refresh-token",
                ),
                db,
            )
            monkeypatch.setattr(app, "action_refresh", lambda: None)
            opened: list[str] = []
            monkeypatch.setattr("cliq_terminal.ui.app.webbrowser.open", opened.append)
            client = _AttachmentClient()

            async with app.run_test() as pilot:
                db.upsert_conversation(
                    Conversation(
                        conversation_id="chat:1",
                        source_id="1",
                        kind="dm",
                        title="Alex",
                        chat_id="1",
                    )
                )
                db.upsert_message(
                    Message(
                        message_id="m-file",
                        conversation_id="chat:1",
                        sender_id="u1",
                        sender_name="Alex",
                        sent_at="1735689600000",
                        text="[Invoice.pdf]",
                        raw_payload={
                            "id": "m-file",
                            "time": 1735689600000,
                            "type": "file",
                            "content": {
                                "file": {"name": "Invoice.pdf", "id": "file-1", "type": "application/pdf"},
                            },
                        },
                    )
                )

                app.client = client
                app.app_mode = "main"
                app.selected_conversation_id = "chat:1"
                app.selected_message_id = "m-file"
                app.render_selected_conversation()
                await pilot.pause()

                app.open_selected_attachment()
                await pilot.pause()
                await pilot.pause()

                assert client.calls == ["file-1"]
                assert len(opened) == 1
                assert opened[0].startswith("file:///")
                assert "Opened attachment in browser: Invoice.pdf" in str(app.query_one("#status").renderable)
        finally:
            db.close()

    asyncio.run(exercise())


def test_open_attachment_scope_error_prompts_reauth_message(tmp_path: Path, monkeypatch) -> None:
    class _AttachmentClient:
        def download_file(self, file_id: str) -> tuple[bytes, str]:
            raise RuntimeError(
                'Cliq API error 401 for GET /files/file-1: {"code":"oauthtoken_scope_invalid","message":"The OAuth token passed does not have the required scope."}'
            )

    async def exercise() -> None:
        db = Database(":memory:")
        try:
            app = CliqTerminalApp(
                _make_config(
                    tmp_path,
                    client_id="client-id",
                    client_secret="client-secret",
                    refresh_token="refresh-token",
                ),
                db,
            )
            monkeypatch.setattr(app, "action_refresh", lambda: None)

            async with app.run_test() as pilot:
                db.upsert_conversation(
                    Conversation(
                        conversation_id="chat:1",
                        source_id="1",
                        kind="dm",
                        title="Alex",
                        chat_id="1",
                    )
                )
                db.upsert_message(
                    Message(
                        message_id="m-file",
                        conversation_id="chat:1",
                        sender_id="u1",
                        sender_name="Alex",
                        sent_at="1735689600000",
                        text="[Invoice.pdf]",
                        raw_payload={
                            "id": "m-file",
                            "time": 1735689600000,
                            "type": "file",
                            "content": {
                                "file": {"name": "Invoice.pdf", "id": "file-1", "type": "application/pdf"},
                            },
                        },
                    )
                )

                app.client = _AttachmentClient()
                app.app_mode = "main"
                app.selected_conversation_id = "chat:1"
                app.selected_message_id = "m-file"
                app.render_selected_conversation()
                await pilot.pause()

                app.open_selected_attachment()
                await pilot.pause()
                await pilot.pause()

                status = str(app.query_one("#status").renderable)
                assert "ZohoCliq.Attachments.READ" in status
                assert "authenticate again" in status
        finally:
            db.close()

    asyncio.run(exercise())


def test_render_selected_conversation_clears_local_unread_count(tmp_path: Path, monkeypatch) -> None:
    async def exercise() -> None:
        db = Database(":memory:")
        try:
            app = CliqTerminalApp(
                _make_config(
                    tmp_path,
                    client_id="client-id",
                    client_secret="client-secret",
                    refresh_token="refresh-token",
                ),
                db,
            )
            monkeypatch.setattr(app, "action_refresh", lambda: None)

            async with app.run_test() as pilot:
                db.upsert_conversation(
                    Conversation(
                        conversation_id="chat:1",
                        source_id="1",
                        kind="dm",
                        title="Alex",
                        chat_id="1",
                        unread_count=2,
                    )
                )
                db.upsert_message(
                    Message(
                        message_id="m1",
                        conversation_id="chat:1",
                        sender_id="u1",
                        sender_name="Alex",
                        sent_at="2026-01-01T00:00:00Z",
                        text="Hello from cache",
                    )
                )

                app.selected_conversation_id = "chat:1"
                app.render_selected_conversation()
                await pilot.pause()
                await pilot.pause()

                assert db.get_conversation("chat:1").unread_count == 0
        finally:
            db.close()

    asyncio.run(exercise())


def test_reply_targets_highlighted_message_instead_of_last_rendered_message(tmp_path: Path, monkeypatch) -> None:
    async def exercise() -> None:
        db = Database(":memory:")
        try:
            app = CliqTerminalApp(
                _make_config(
                    tmp_path,
                    client_id="client-id",
                    client_secret="client-secret",
                    refresh_token="refresh-token",
                ),
                db,
            )
            monkeypatch.setattr(app, "action_refresh", lambda: None)

            async with app.run_test() as pilot:
                db.upsert_conversation(
                    Conversation(
                        conversation_id="chat:1",
                        source_id="1",
                        kind="dm",
                        title="Alex",
                        chat_id="1",
                    )
                )
                db.upsert_message(
                    Message(
                        message_id="m1",
                        conversation_id="chat:1",
                        sender_id="u1",
                        sender_name="Alex",
                        sent_at="2026-01-01T00:00:00Z",
                        text="First",
                    )
                )
                db.upsert_message(
                    Message(
                        message_id="m2",
                        conversation_id="chat:1",
                        sender_id="u1",
                        sender_name="Alex",
                        sent_at="2026-01-01T00:01:00Z",
                        text="Second",
                    )
                )

                app._apply_sync_result(
                    SyncResult(
                        events=[],
                        conversations=db.list_conversations(),
                        errors=[],
                    )
                )
                await pilot.pause()
                await pilot.pause()

                message_list = app.query_one("#messages", MessageList)
                assert app.selected_message_id == "m2"

                message_list.index = 0
                await pilot.pause()

                assert app.selected_message_id == "m1"

                app.action_reply()

                assert app.reply_target == "m1"
        finally:
            db.close()

    asyncio.run(exercise())


def test_apply_sync_result_surfaces_retry_backoff_when_errors_exist(tmp_path: Path, monkeypatch) -> None:
    class _BackoffEngine:
        def backoff_seconds(self, base_interval: int) -> int:
            assert base_interval == 30
            return 60

    current_time = [datetime(2026, 1, 1, tzinfo=timezone.utc)]
    monkeypatch.setattr(retry_countdown, "utc_now", lambda: current_time[0])

    async def exercise() -> None:
        db = Database(":memory:")
        try:
            app = CliqTerminalApp(
                _make_config(
                    tmp_path,
                    client_id="client-id",
                    client_secret="client-secret",
                    refresh_token="refresh-token",
                ),
                db,
            )
            monkeypatch.setattr(app, "action_refresh", lambda: None)

            async with app.run_test() as pilot:
                app.sync_engine = _BackoffEngine()
                app.app_mode = "main"
                app._update_layout()
                app._apply_sync_result(
                    SyncResult(
                        events=[],
                        conversations=[],
                        errors=["channel fetch failed"],
                    )
                )
                await pilot.pause()

                status = str(app.query_one("#status").renderable)
                notice = str(app.query_one("#sync_notice").renderable)
                assert "errors: 1" in status
                assert "retry in 60s" in status
                assert "Channels unavailable" in notice
                assert "channel fetch failed" in notice

                current_time[0] += timedelta(seconds=1)
                app._refresh_retry_countdowns()
                await pilot.pause()

                status = str(app.query_one("#status").renderable)
                assert "retry in 59s" in status
        finally:
            db.close()

    asyncio.run(exercise())


def test_apply_sync_result_surfaces_channel_throttle_notice(tmp_path: Path, monkeypatch) -> None:
    class _BackoffEngine:
        def backoff_seconds(self, base_interval: int) -> int:
            assert base_interval == 30
            return 120

    current_time = [datetime(2026, 1, 1, tzinfo=timezone.utc)]
    monkeypatch.setattr(retry_countdown, "utc_now", lambda: current_time[0])

    async def exercise() -> None:
        db = Database(":memory:")
        try:
            app = CliqTerminalApp(
                _make_config(
                    tmp_path,
                    client_id="client-id",
                    client_secret="client-secret",
                    refresh_token="refresh-token",
                ),
                db,
            )
            monkeypatch.setattr(app, "action_refresh", lambda: None)

            async with app.run_test() as pilot:
                app.sync_engine = _BackoffEngine()
                app.app_mode = "main"
                app._update_layout()
                app._apply_sync_result(
                    SyncResult(
                        events=[],
                        conversations=[],
                        errors=["Channels API throttled; using cached channels and retry in 120s"],
                    )
                )
                await pilot.pause()

                status = str(app.query_one("#status").renderable)
                notice = str(app.query_one("#sync_notice").renderable)
                assert "errors: 1" in status
                assert "retry in 120s" in status
                assert "Channels unavailable" in notice
                assert "throttled" in notice
                assert not app.query_one("#sync_notice").has_class("hidden")

                current_time[0] += timedelta(seconds=1)
                app._refresh_retry_countdowns()
                await pilot.pause()

                status = str(app.query_one("#status").renderable)
                notice = str(app.query_one("#sync_notice").renderable)
                assert "retry in 119s" in status
                assert "retry in 119s" in notice
        finally:
            db.close()

    asyncio.run(exercise())


def test_refresh_loading_indicator_visibility_tracks_refresh_state(tmp_path: Path, monkeypatch) -> None:
    async def exercise() -> None:
        db = Database(":memory:")
        try:
            app = CliqTerminalApp(
                _make_config(
                    tmp_path,
                    client_id="client-id",
                    client_secret="client-secret",
                    refresh_token="refresh-token",
                ),
                db,
            )
            monkeypatch.setattr(app, "action_refresh", lambda: None)

            async with app.run_test() as pilot:
                await pilot.pause()

                conversation_loading = app.query_one("#conversation_loading")
                message_loading = app.query_one("#message_loading")
                assert conversation_loading.has_class("hidden")
                assert message_loading.has_class("hidden")

                app._set_refreshing(True)
                await pilot.pause()
                assert not conversation_loading.has_class("hidden")
                assert not message_loading.has_class("hidden")

                app._set_refreshing(False)
                await pilot.pause()
                assert conversation_loading.has_class("hidden")
                assert message_loading.has_class("hidden")
        finally:
            db.close()

    asyncio.run(exercise())


def test_history_loading_indicator_overrides_message_panel_during_paging(tmp_path: Path, monkeypatch) -> None:
    async def exercise() -> None:
        db = Database(":memory:")
        try:
            app = CliqTerminalApp(
                _make_config(
                    tmp_path,
                    client_id="client-id",
                    client_secret="client-secret",
                    refresh_token="refresh-token",
                ),
                db,
            )
            monkeypatch.setattr(app, "action_refresh", lambda: None)

            async with app.run_test() as pilot:
                await pilot.pause()

                conversation_loading = app.query_one("#conversation_loading")
                message_loading = app.query_one("#message_loading")

                app._set_refreshing(True)
                app._set_history_loading(True)
                await pilot.pause()
                assert not conversation_loading.has_class("hidden")
                assert not message_loading.has_class("hidden")

                app._set_refreshing(False)
                await pilot.pause()
                assert conversation_loading.has_class("hidden")
                assert not message_loading.has_class("hidden")

                app._set_history_loading(False)
                await pilot.pause()
                assert message_loading.has_class("hidden")
        finally:
            db.close()

    asyncio.run(exercise())


def test_main_mode_footer_shows_logout_and_hides_auth_actions(tmp_path: Path, monkeypatch) -> None:
    async def exercise() -> None:
        db = Database(":memory:")
        try:
            app = CliqTerminalApp(
                _make_config(
                    tmp_path,
                    client_id="client-id",
                    client_secret="client-secret",
                    refresh_token="refresh-token",
                ),
                db,
            )
            monkeypatch.setattr(app, "action_refresh", lambda: None)

            async with app.run_test() as pilot:
                await pilot.pause()
                actions = {active.binding.action for active in app.active_bindings.values()}
                assert "logout" in actions
                assert "start_auth" not in actions
                assert "copy_auth_url" not in actions
        finally:
            db.close()

    asyncio.run(exercise())


def test_auth_mode_footer_shows_auth_actions_and_hides_logout(tmp_path: Path) -> None:
    async def exercise() -> None:
        db = Database(":memory:")
        try:
            app = CliqTerminalApp(_make_config(tmp_path, client_id="client-id"), db)
            async with app.run_test() as pilot:
                await pilot.pause()
                actions = {active.binding.action for active in app.active_bindings.values()}
                assert "start_auth" in actions
                assert "copy_auth_url" in actions
                assert "logout" not in actions
        finally:
            db.close()

    asyncio.run(exercise())


def test_footer_recomposes_after_auth_finishes_while_app_was_unfocused(tmp_path: Path) -> None:
    async def exercise() -> None:
        db = Database(":memory:")
        try:
            app = CliqTerminalApp(_make_config(tmp_path, client_id="client-id"), db)
            async with app.run_test() as pilot:
                await pilot.pause()
                footer = app.query_one("Footer")
                assert "Authenticate" in [child.description for child in footer.children]

                app.app_focus = False
                app.app_mode = "main"
                await pilot.pause()
                assert "Authenticate" in [child.description for child in footer.children]

                app.app_focus = True
                app.on_app_focus(AppFocus())
                await pilot.pause()
                descriptions = [child.description for child in footer.children]
                assert "Authenticate" not in descriptions
                assert "Log Out" in descriptions
        finally:
            db.close()

    asyncio.run(exercise())


def test_focus_messages_shortcut_moves_focus_to_message_list(tmp_path: Path, monkeypatch) -> None:
    async def exercise() -> None:
        db = Database(":memory:")
        try:
            app = CliqTerminalApp(
                _make_config(
                    tmp_path,
                    client_id="client-id",
                    client_secret="client-secret",
                    refresh_token="refresh-token",
                ),
                db,
            )
            monkeypatch.setattr(app, "action_refresh", lambda: None)

            async with app.run_test() as pilot:
                db.upsert_conversation(
                    Conversation(
                        conversation_id="chat:1",
                        source_id="1",
                        kind="dm",
                        title="Alex",
                        chat_id="1",
                    )
                )
                db.upsert_message(
                    Message(
                        message_id="m1",
                        conversation_id="chat:1",
                        sender_id="u1",
                        sender_name="Alex",
                        sent_at="2026-01-01T00:00:00Z",
                        text="First",
                    )
                )

                app._apply_sync_result(
                    SyncResult(
                        events=[],
                        conversations=db.list_conversations(),
                        errors=[],
                    )
                )
                await pilot.pause()
                await pilot.press("v")
                await pilot.pause()

                assert app.focused is app.query_one("#messages", MessageList)
        finally:
            db.close()

    asyncio.run(exercise())


def test_message_list_supports_up_down_navigation_when_focused(tmp_path: Path, monkeypatch) -> None:
    async def exercise() -> None:
        db = Database(":memory:")
        try:
            app = CliqTerminalApp(
                _make_config(
                    tmp_path,
                    client_id="client-id",
                    client_secret="client-secret",
                    refresh_token="refresh-token",
                ),
                db,
            )
            monkeypatch.setattr(app, "action_refresh", lambda: None)

            async with app.run_test() as pilot:
                db.upsert_conversation(
                    Conversation(
                        conversation_id="chat:1",
                        source_id="1",
                        kind="dm",
                        title="Alex",
                        chat_id="1",
                    )
                )
                db.upsert_message(
                    Message(
                        message_id="m1",
                        conversation_id="chat:1",
                        sender_id="u1",
                        sender_name="Alex",
                        sent_at="2026-01-01T00:00:00Z",
                        text="First",
                    )
                )
                db.upsert_message(
                    Message(
                        message_id="m2",
                        conversation_id="chat:1",
                        sender_id="u1",
                        sender_name="Alex",
                        sent_at="2026-01-01T00:01:00Z",
                        text="Second",
                    )
                )

                app._apply_sync_result(
                    SyncResult(
                        events=[],
                        conversations=db.list_conversations(),
                        errors=[],
                    )
                )
                await pilot.pause()
                await pilot.press("v")
                await pilot.pause()

                assert app.selected_message_id == "m2"

                await pilot.press("up")
                await pilot.pause()
                assert app.selected_message_id == "m1"

                await pilot.press("down")
                await pilot.pause()
                assert app.selected_message_id == "m2"
        finally:
            db.close()

    asyncio.run(exercise())


def test_attachment_actions_do_not_break_message_focus_or_navigation(tmp_path: Path, monkeypatch) -> None:
    async def exercise() -> None:
        db = Database(":memory:")
        try:
            app = CliqTerminalApp(
                _make_config(
                    tmp_path,
                    client_id="client-id",
                    client_secret="client-secret",
                    refresh_token="refresh-token",
                ),
                db,
            )
            monkeypatch.setattr(app, "action_refresh", lambda: None)

            async with app.run_test() as pilot:
                db.upsert_conversation(
                    Conversation(
                        conversation_id="chat:1",
                        source_id="1",
                        kind="dm",
                        title="Alex",
                        chat_id="1",
                    )
                )
                db.upsert_message(
                    Message(
                        message_id="m1",
                        conversation_id="chat:1",
                        sender_id="u1",
                        sender_name="Alex",
                        sent_at="2026-01-01T00:00:00Z",
                        text="[image.png]\nFirst",
                        raw_payload={
                            "id": "m1",
                            "time": 1735689600000,
                            "type": "file",
                            "content": {"file": {"name": "image.png", "id": "file-1", "type": "image/png"}},
                        },
                    )
                )
                db.upsert_message(
                    Message(
                        message_id="m2",
                        conversation_id="chat:1",
                        sender_id="u1",
                        sender_name="Alex",
                        sent_at="2026-01-01T00:01:00Z",
                        text="Second",
                    )
                )

                app._apply_sync_result(
                    SyncResult(
                        events=[],
                        conversations=db.list_conversations(),
                        errors=[],
                    )
                )
                await pilot.press("v")
                await pilot.pause()
                assert app.focused is app.query_one("#messages", MessageList)

                await pilot.press("up")
                await pilot.pause()
                assert app.selected_message_id == "m1"
                assert not app.query_one("#attachment_actions").has_class("hidden")
                assert app.focused is app.query_one("#messages", MessageList)

                await pilot.press("down")
                await pilot.pause()
                assert app.selected_message_id == "m2"
        finally:
            db.close()

    asyncio.run(exercise())


def test_focus_messages_shortcut_works_when_attachment_button_is_focused(tmp_path: Path, monkeypatch) -> None:
    async def exercise() -> None:
        db = Database(":memory:")
        try:
            app = CliqTerminalApp(
                _make_config(
                    tmp_path,
                    client_id="client-id",
                    client_secret="client-secret",
                    refresh_token="refresh-token",
                ),
                db,
            )
            monkeypatch.setattr(app, "action_refresh", lambda: None)

            async with app.run_test() as pilot:
                db.upsert_conversation(
                    Conversation(
                        conversation_id="chat:1",
                        source_id="1",
                        kind="dm",
                        title="Alex",
                        chat_id="1",
                    )
                )
                db.upsert_message(
                    Message(
                        message_id="m1",
                        conversation_id="chat:1",
                        sender_id="u1",
                        sender_name="Alex",
                        sent_at="2026-01-01T00:00:00Z",
                        text="[image.png]\nFirst",
                        raw_payload={
                            "id": "m1",
                            "time": 1735689600000,
                            "type": "file",
                            "content": {"file": {"name": "image.png", "id": "file-1", "type": "image/png"}},
                        },
                    )
                )

                app._apply_sync_result(
                    SyncResult(
                        events=[],
                        conversations=db.list_conversations(),
                        errors=[],
                    )
                )
                await pilot.pause()
                await pilot.pause()

                app.selected_message_id = "m1"
                app.render_selected_conversation()
                await pilot.pause()
                await pilot.pause()

                app.query_one("#open_attachment").focus()
                await pilot.pause()
                assert app.focused is app.query_one("#open_attachment")

                await pilot.press("v")
                await pilot.pause()

                assert app.focused is app.query_one("#messages", MessageList)
        finally:
            db.close()

    asyncio.run(exercise())


def test_selecting_conversation_returns_focus_to_message_list(tmp_path: Path, monkeypatch) -> None:
    async def exercise() -> None:
        db = Database(":memory:")
        try:
            app = CliqTerminalApp(
                _make_config(
                    tmp_path,
                    client_id="client-id",
                    client_secret="client-secret",
                    refresh_token="refresh-token",
                ),
                db,
            )
            monkeypatch.setattr(app, "action_refresh", lambda: None)

            async with app.run_test() as pilot:
                db.upsert_conversation(
                    Conversation(
                        conversation_id="chat:1",
                        source_id="1",
                        kind="dm",
                        title="Alex",
                        chat_id="1",
                    )
                )
                db.upsert_conversation(
                    Conversation(
                        conversation_id="chat:2",
                        source_id="2",
                        kind="dm",
                        title="Blair",
                        chat_id="2",
                    )
                )
                db.upsert_message(
                    Message(
                        message_id="m1",
                        conversation_id="chat:1",
                        sender_id="u1",
                        sender_name="Alex",
                        sent_at="2026-01-01T00:00:00Z",
                        text="First",
                    )
                )
                db.upsert_message(
                    Message(
                        message_id="m2",
                        conversation_id="chat:2",
                        sender_id="u2",
                        sender_name="Blair",
                        sent_at="2026-01-01T00:01:00Z",
                        text="Second",
                    )
                )

                app._apply_sync_result(
                    SyncResult(
                        events=[],
                        conversations=db.list_conversations(),
                        errors=[],
                    )
                )
                await pilot.pause()

                app.action_focus_conversations()
                await pilot.pause()
                assert app.focused is app.query_one("#conversations", ConversationList)

                app.handle_conversation_selected(ConversationSelected("chat:2"))
                await pilot.pause()

                assert app.selected_conversation_id == "chat:2"
                assert app.focused is app.query_one("#messages", MessageList)
        finally:
            db.close()

    asyncio.run(exercise())


def test_reaction_picker_uses_curated_shortcode_options() -> None:
    async def exercise() -> None:
        app = App()
        async with app.run_test() as pilot:
            screen = ReactionPickerScreen("Add reaction", selected=":thumbsup:")
            app.push_screen(screen)
            await pilot.pause()
            select = screen.query_one("#reaction_select", Select)
            assert select.value == ":thumbsup:"
            assert [value for _, value in REACTION_SHORTCODES] == [
                value for _, value in select._options
            ]

    asyncio.run(exercise())


def test_invalid_reaction_shortcode_is_rejected_before_api_call(tmp_path: Path, monkeypatch) -> None:
    class _ReactionClient:
        def __init__(self) -> None:
            self.called = False

        def add_reaction(self, chat_id: str, message_id: str, emoji: str) -> None:
            self.called = True

    async def exercise() -> None:
        db = Database(":memory:")
        try:
            app = CliqTerminalApp(
                _make_config(
                    tmp_path,
                    client_id="client-id",
                    client_secret="client-secret",
                    refresh_token="refresh-token",
                ),
                db,
            )
            monkeypatch.setattr(app, "action_refresh", lambda: None)
            fake_client = _ReactionClient()

            async with app.run_test() as pilot:
                db.upsert_conversation(
                    Conversation(
                        conversation_id="chat:1",
                        source_id="1",
                        kind="dm",
                        title="Alex",
                        chat_id="1",
                    )
                )
                app.client = fake_client
                app.app_mode = "main"
                app.selected_conversation_id = "chat:1"
                app.selected_message_id = "m1"

                app._add_reaction("not-a-shortcode")
                await pilot.pause()

                assert fake_client.called is False
                assert "valid reaction shortcode" in str(app.query_one("#status").renderable)
        finally:
            db.close()

    asyncio.run(exercise())


def test_send_message_routes_channel_conversations_through_channel_endpoint(tmp_path: Path, monkeypatch) -> None:
    class _RoutingClient:
        def __init__(self) -> None:
            self.chat_calls: list[tuple[str, str, str | None]] = []
            self.channel_calls: list[tuple[str, str, str | None]] = []

        def send_chat_message(self, chat_id: str, text: str, reply_to: str | None = None) -> str:
            self.chat_calls.append((chat_id, text, reply_to))
            return "chat-msg"

        def send_channel_message(self, channel_unique_name: str, text: str, reply_to: str | None = None) -> str:
            self.channel_calls.append((channel_unique_name, text, reply_to))
            return "channel-msg"

    async def exercise() -> None:
        db = Database(":memory:")
        try:
            app = CliqTerminalApp(
                _make_config(
                    tmp_path,
                    client_id="client-id",
                    client_secret="client-secret",
                    refresh_token="refresh-token",
                ),
                db,
            )
            monkeypatch.setattr(app, "action_refresh", lambda: None)
            client = _RoutingClient()

            async with app.run_test() as pilot:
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
                app.client = client
                app.app_mode = "main"
                app.selected_conversation_id = "channel:9"
                app.reply_target = "reply-1"
                event = SimpleNamespace(value="Ship it", input=SimpleNamespace(value="Ship it"))

                app.send_message(event)
                await pilot.pause()

                assert client.chat_calls == []
                assert client.channel_calls == [("engineering", "Ship it", "reply-1")]
                stored = db.list_messages("channel:9")
                assert stored[-1].message_id == "channel-msg"
                assert stored[-1].text == "Ship it"
                assert stored[-1].reply_to == "reply-1"
        finally:
            db.close()

    asyncio.run(exercise())


def test_outbound_message_reconciliation_updates_existing_optimistic_row(tmp_path: Path, monkeypatch) -> None:
    async def exercise() -> None:
        db = Database(":memory:")
        try:
            app = CliqTerminalApp(
                _make_config(
                    tmp_path,
                    client_id="client-id",
                    client_secret="client-secret",
                    refresh_token="refresh-token",
                ),
                db,
            )
            monkeypatch.setattr(app, "action_refresh", lambda: None)

            async with app.run_test() as pilot:
                db.upsert_conversation(
                    Conversation(
                        conversation_id="chat:1",
                        source_id="1",
                        kind="dm",
                        title="Alex",
                        chat_id="1",
                    )
                )
                db.upsert_message(
                    Message(
                        message_id="m-out",
                        conversation_id="chat:1",
                        sender_id="me",
                        sender_name="Me",
                        sent_at="2026-01-01T00:00:00Z",
                        text="Draft",
                        is_outbound=True,
                        raw_payload={"id": "m-out", "content": {"text": "Draft"}},
                    )
                )

                app._apply_sync_result(
                    SyncResult(
                        events=[],
                        conversations=db.list_conversations(),
                        errors=[],
                    )
                )
                await pilot.pause()

                db.upsert_message(
                    Message(
                        message_id="m-out",
                        conversation_id="chat:1",
                        sender_id="user-self",
                        sender_name="Current User",
                        sent_at="2026-01-01T00:00:01Z",
                        text="Sent",
                        is_outbound=True,
                        raw_payload={"id": "m-out", "content": {"text": "Sent"}},
                    )
                )
                app.render_selected_conversation()
                await pilot.pause()

                stored = db.list_messages("chat:1")
                assert len(stored) == 1
                assert stored[0].message_id == "m-out"
                assert stored[0].text == "Sent"
                assert stored[0].sender_name == "Me"
        finally:
            db.close()

    asyncio.run(exercise())


def test_loading_older_history_prepends_messages_and_keeps_current_top_selected(tmp_path: Path, monkeypatch) -> None:
    class _HistoryPagingClient:
        def __init__(self) -> None:
            self.calls: list[tuple[str, int, str | None]] = []

        def get_messages(self, chat_id: str, limit: int = 50, before: str | None = None) -> list[Message]:
            self.calls.append((chat_id, limit, before))
            if before == "1735689570000":
                return [
                    Message(
                        message_id="m0",
                        conversation_id="chat:1",
                        sender_id="u1",
                        sender_name="Alex",
                        sent_at="1735689540000",
                        text="Older",
                        raw_payload={"time": 1735689540000},
                    )
                ]
            return []

    async def exercise() -> None:
        db = Database(":memory:")
        try:
            app = CliqTerminalApp(
                _make_config(
                    tmp_path,
                    client_id="client-id",
                    client_secret="client-secret",
                    refresh_token="refresh-token",
                ),
                db,
            )
            monkeypatch.setattr(app, "action_refresh", lambda: None)
            client = _HistoryPagingClient()

            async with app.run_test() as pilot:
                db.upsert_conversation(
                    Conversation(
                        conversation_id="chat:1",
                        source_id="1",
                        kind="dm",
                        title="Alex",
                        chat_id="1",
                    )
                )
                db.upsert_message(
                    Message(
                        message_id="m1",
                        conversation_id="chat:1",
                        sender_id="u1",
                        sender_name="Alex",
                        sent_at="1735689600000",
                        text="Newest",
                        raw_payload={"time": 1735689600000},
                    )
                )
                db.upsert_message(
                    Message(
                        message_id="m2",
                        conversation_id="chat:1",
                        sender_id="u1",
                        sender_name="Alex",
                        sent_at="1735689570000",
                        text="Oldest loaded",
                        raw_payload={"time": 1735689570000},
                    )
                )

                app.client = client
                app.app_mode = "main"
                app.selected_conversation_id = "chat:1"
                app.selected_message_id = "m2"
                app.render_selected_conversation()
                await pilot.pause()

                app._load_older_history_now("chat:1")
                await pilot.pause()
                await pilot.pause()

                stored = db.list_messages("chat:1")
                assert [message.message_id for message in stored] == ["m0", "m2", "m1"]
                assert client.calls == [("1", 50, "1735689570000")]
                assert app.selected_message_id == "m2"
                assert app.query_one("#messages", MessageList).index == 1
        finally:
            db.close()

    asyncio.run(exercise())


def test_loading_older_history_marks_exhausted_when_no_more_messages_exist(tmp_path: Path, monkeypatch) -> None:
    class _HistoryPagingClient:
        def __init__(self) -> None:
            self.calls = 0

        def get_messages(self, chat_id: str, limit: int = 50, before: str | None = None) -> list[Message]:
            self.calls += 1
            return []

    async def exercise() -> None:
        db = Database(":memory:")
        try:
            app = CliqTerminalApp(
                _make_config(
                    tmp_path,
                    client_id="client-id",
                    client_secret="client-secret",
                    refresh_token="refresh-token",
                ),
                db,
            )
            monkeypatch.setattr(app, "action_refresh", lambda: None)
            client = _HistoryPagingClient()

            async with app.run_test() as pilot:
                db.upsert_conversation(
                    Conversation(
                        conversation_id="chat:1",
                        source_id="1",
                        kind="dm",
                        title="Alex",
                        chat_id="1",
                    )
                )
                db.upsert_message(
                    Message(
                        message_id="m1",
                        conversation_id="chat:1",
                        sender_id="u1",
                        sender_name="Alex",
                        sent_at="1735689600000",
                        text="Only message",
                        raw_payload={"time": 1735689600000},
                    )
                )

                app.client = client
                app.app_mode = "main"
                app.selected_conversation_id = "chat:1"
                app.selected_message_id = "m1"
                app.render_selected_conversation()
                await pilot.pause()

                app._load_older_history_now("chat:1")
                await pilot.pause()
                await pilot.pause()
                app._load_older_history_now("chat:1")
                await pilot.pause()
                await pilot.pause()

                assert client.calls == 1
                assert "chat:1" in app.history_exhausted_for
                assert "No older messages available" in str(app.query_one("#status").renderable)
        finally:
            db.close()

    asyncio.run(exercise())
