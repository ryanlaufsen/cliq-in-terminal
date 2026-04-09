from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timezone, tzinfo
import os
from pathlib import Path
import threading
import tempfile
import webbrowser

from textual import on, work
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Container, Horizontal, Vertical, VerticalScroll
from textual.css.query import NoMatches
from textual.events import AppBlur, AppFocus, Key
from textual.message import Message as TextualMessage
from textual.reactive import reactive
from textual.screen import ModalScreen
from textual.timer import Timer
from textual.widgets import Button, Footer, Header, Input, Label, ListItem, ListView, Select, Static

from cliq_terminal.api.client import ZohoCliqClient
from cliq_terminal.auth.coordinator import AuthCoordinator, AuthStatus, update_env_value
from cliq_terminal.auth.oauth import OAuthTokenManager
from cliq_terminal.config import AppConfig
from cliq_terminal.models import Conversation, Message
from cliq_terminal.notify.manager import NotificationManager
from cliq_terminal.store.db import Database
from cliq_terminal.sync.engine import SyncEngine, conversation_is_muted
from cliq_terminal.ui.retry_countdown import RetryCountdown, countdown_from_text, render_countdown_text


THEME_PREFERENCE_KEY = "ui.theme"
REACTION_SHORTCODES: tuple[tuple[str, str], ...] = (
    (":thumbsup:", ":thumbsup:"),
    (":thumbsdown:", ":thumbsdown:"),
    (":smile:", ":smile:"),
    (":heart:", ":heart:"),
    (":tada:", ":tada:"),
    (":rocket:", ":rocket:"),
    (":eyes:", ":eyes:"),
    (":fire:", ":fire:"),
)


def _parse_message_timestamp(value: object) -> datetime | None:
    if value is None:
        return None
    if isinstance(value, (int, float)):
        return datetime.fromtimestamp(float(value) / 1000, tz=timezone.utc)
    text = str(value).strip()
    if not text:
        return None
    if text.isdigit():
        return datetime.fromtimestamp(int(text) / 1000, tz=timezone.utc)
    normalized = text[:-1] + "+00:00" if text.endswith("Z") else text
    try:
        parsed = datetime.fromisoformat(normalized)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=timezone.utc)
    return parsed


def format_message_timestamp(value: object, *, local_tz: tzinfo | None = None) -> str:
    parsed = _parse_message_timestamp(value)
    if parsed is None:
        return str(value).strip()
    return parsed.astimezone(local_tz).strftime("%Y-%m-%d %H:%M")


def format_message_body_for_list(message: Message) -> str:
    text = message.text.strip()
    if not text:
        return ""
    content = message.raw_payload.get("content") if isinstance(message.raw_payload, dict) else None
    has_attachment = isinstance(content, dict) and isinstance(content.get("file"), dict)
    if has_attachment:
        return " ".join(part.strip() for part in text.splitlines() if part.strip())
    return text


class PromptScreen(ModalScreen[str | None]):
    BINDINGS = [
        Binding("escape", "cancel", "Cancel"),
    ]

    def __init__(self, title: str, placeholder: str = "") -> None:
        super().__init__()
        self.title_text = title
        self.placeholder = placeholder

    def compose(self) -> ComposeResult:
        yield Container(
            Label(self.title_text, id="prompt_title"),
            Input(placeholder=self.placeholder, id="prompt_input"),
            id="prompt_dialog",
        )

    @on(Input.Submitted, "#prompt_input")
    def submit(self, event: Input.Submitted) -> None:
        self.dismiss(event.value)

    def action_cancel(self) -> None:
        self.dismiss(None)


class ReactionPickerScreen(ModalScreen[str | None]):
    BINDINGS = [
        Binding("escape", "cancel", "Cancel"),
        Binding("enter", "submit", "Apply"),
    ]

    def __init__(self, title: str, *, selected: str = ":thumbsup:") -> None:
        super().__init__()
        self.title_text = title
        self.selected = selected if is_valid_reaction_shortcode(selected) else REACTION_SHORTCODES[0][1]

    def compose(self) -> ComposeResult:
        yield Container(
            Label(self.title_text, id="reaction_picker_title"),
            Select(REACTION_SHORTCODES, allow_blank=False, value=self.selected, id="reaction_select"),
            Horizontal(
                Button("Apply", id="reaction_apply", variant="primary"),
                Button("Cancel", id="reaction_cancel"),
                id="reaction_picker_actions",
            ),
            id="reaction_picker_dialog",
        )

    def action_submit(self) -> None:
        value = self.query_one("#reaction_select", Select).value
        self.dismiss(value if isinstance(value, str) else None)

    def action_cancel(self) -> None:
        self.dismiss(None)

    @on(Button.Pressed, "#reaction_apply")
    def handle_apply(self, _: Button.Pressed) -> None:
        self.action_submit()

    @on(Button.Pressed, "#reaction_cancel")
    def handle_cancel(self, _: Button.Pressed) -> None:
        self.action_cancel()


class MutedConversationScreen(ModalScreen[str | None]):
    BINDINGS = [
        Binding("u", "submit", "Unhide"),
        Binding("escape", "cancel", "Cancel"),
        Binding("enter", "submit", "Unhide"),
    ]

    def __init__(self, conversations: list[Conversation]) -> None:
        super().__init__()
        self.conversations = conversations

    def compose(self) -> ComposeResult:
        options = [
            (f"{conversation.title} [{conversation.kind}]", conversation.conversation_id)
            for conversation in self.conversations
        ]
        first_value = options[0][1] if options else Select.BLANK
        yield Container(
            Label("Locally muted conversations", id="muted_conversation_title"),
            Static("Press u or Enter to unhide the selected conversation.", id="muted_conversation_hint"),
            Select(options, allow_blank=False, value=first_value, id="muted_conversation_select"),
            Horizontal(
                Button("Unhide", id="muted_conversation_apply", variant="primary"),
                Button("Cancel", id="muted_conversation_cancel"),
                id="muted_conversation_actions",
            ),
            id="muted_conversation_dialog",
        )

    def action_submit(self) -> None:
        value = self.query_one("#muted_conversation_select", Select).value
        self.dismiss(value if isinstance(value, str) else None)

    def action_cancel(self) -> None:
        self.dismiss(None)

    @on(Button.Pressed, "#muted_conversation_apply")
    def handle_apply(self, _: Button.Pressed) -> None:
        self.action_submit()

    @on(Button.Pressed, "#muted_conversation_cancel")
    def handle_cancel(self, _: Button.Pressed) -> None:
        self.action_cancel()


class ConversationSelected(TextualMessage):
    def __init__(self, conversation_id: str) -> None:
        self.conversation_id = conversation_id
        super().__init__()


class MessageSelected(TextualMessage):
    def __init__(self, message_id: str) -> None:
        self.message_id = message_id
        super().__init__()


class OlderHistoryRequested(TextualMessage):
    def __init__(self) -> None:
        super().__init__()


class ConversationList(ListView):
    def __init__(self, *children: ListItem, **kwargs) -> None:
        super().__init__(*children, **kwargs)
        self._pending_conversations: list[Conversation] = []
        self._refresh_scheduled = False

    def set_items(self, conversations: list[Conversation]) -> None:
        self._pending_conversations = list(conversations)
        if self._refresh_scheduled:
            return
        self._refresh_scheduled = True
        self.clear()
        self.call_after_refresh(self._apply_pending_items)

    def _apply_pending_items(self) -> None:
        conversations = self._pending_conversations
        self._pending_conversations = []
        self._refresh_scheduled = False
        for conversation in conversations:
            subtitle = conversation.recipient_summary or conversation.kind
            unread_badge = f" ({conversation.unread_count} new)" if conversation.unread_count else ""
            item = ListItem(
                Label(f"{conversation.title}{unread_badge}\n[{conversation.kind}] {subtitle}", classes="conversation_label"),
                name=conversation.conversation_id,
            )
            self.append(item)

    @on(ListView.Selected)
    def emit_selection(self, event: ListView.Selected) -> None:
        if event.item and event.item.name:
            self.post_message(ConversationSelected(event.item.name))


class MessageList(ListView):
    def __init__(self, *children: ListItem, **kwargs) -> None:
        super().__init__(*children, **kwargs)
        self._pending_messages: list[Message] = []
        self._pending_selected_message_id: str | None = None
        self._refresh_scheduled = False

    def set_items(self, messages: list[Message], *, selected_message_id: str | None = None) -> None:
        self._pending_messages = list(messages)
        self._pending_selected_message_id = selected_message_id
        if self._refresh_scheduled:
            return
        self._refresh_scheduled = True
        self.clear()
        self.call_after_refresh(self._apply_pending_items)

    def _apply_pending_items(self) -> None:
        messages = self._pending_messages
        selected_message_id = self._pending_selected_message_id
        self._pending_messages = []
        self._pending_selected_message_id = None
        self._refresh_scheduled = False
        selected_index: int | None = None
        for index, message in enumerate(messages):
            reactions = " ".join(f"{item.emoji} x{item.count}" for item in message.reactions)
            reply_tag = f" (reply to {message.reply_to})" if message.reply_to else ""
            timestamp_text = format_message_timestamp(message.raw_payload.get("time") or message.sent_at)
            body_text = format_message_body_for_list(message)
            text = f"[{timestamp_text}] {message.sender_name}{reply_tag}: {body_text}"
            if reactions:
                text += f" [{reactions}]"
            self.append(
                ListItem(
                    Label(text, classes="message_label", markup=False),
                    name=message.message_id,
                )
            )
            if message.message_id == selected_message_id:
                selected_index = index
        if messages:
            self.index = selected_index if selected_index is not None else len(messages) - 1

    @on(ListView.Highlighted)
    def emit_highlight(self, event: ListView.Highlighted) -> None:
        if event.item and event.item.name:
            self.post_message(MessageSelected(event.item.name))

    @on(Key)
    def request_older_history_at_top(self, event: Key) -> None:
        if event.key not in {"up", "pageup", "home"}:
            return
        if self.index not in {None, 0}:
            return
        self.post_message(OlderHistoryRequested())


class CliqTerminalApp(App[None]):
    CSS = """
    Screen {
        layout: vertical;
        background: #11161b;
        color: #e8edf2;
    }

    #main_container {
        layout: vertical;
        height: 1fr;
        padding: 1 2;
    }

    #main {
        height: 1fr;
        min-height: 10;
    }

    #left,
    #right,
    #auth_panel,
    #status {
        padding: 1 2;
        color: #e8edf2;
    }

    #left {
        width: 34%;
        height: 1fr;
        min-height: 8;
        border: round #6c8;
        margin: 0 1 0 0;
    }

    #right {
        width: 66%;
        height: 1fr;
        min-height: 8;
        border: round #6c8;
        margin: 0 0 0 1;
    }

    #conversations {
        height: 1fr;
        min-height: 4;
    }

    #messages {
        height: 1fr;
        min-height: 4;
        margin: 1 0 0 0;
        padding: 0 1;
        border: round #4f6f75;
        background: #11161b;
        color: #e8edf2;
    }

    #composer {
        margin: 1 0 0 0;
        background: #11161b;
        color: #f6f8fa;
        border: round #888;
    }

    #attachment_actions {
        height: auto;
        margin: 1 0 0 0;
    }

    #open_attachment {
        margin: 0 1 0 0;
    }

    #status {
        height: auto;
        min-height: 1;
        margin: 0 2 0 2;
        padding: 0 1;
        border: round #888;
    }

    #sync_notice {
        height: auto;
        min-height: 1;
        margin: 0 2 0 2;
        padding: 0 1;
        border: round #f0c674;
        background: #2b2112;
        color: #f6d08d;
    }

    #prompt_dialog {
        width: 60;
        height: 7;
        padding: 1 2;
        border: round #f0c674;
        background: #20262e;
        color: #f6f8fa;
    }

    #reaction_picker_dialog {
        width: 60;
        height: 10;
        padding: 1 2;
        border: round #f0c674;
        background: #20262e;
        color: #f6f8fa;
    }

    #muted_conversation_dialog {
        width: 70;
        height: auto;
        padding: 1 2;
        border: round #f0c674;
        background: #20262e;
        color: #f6f8fa;
    }

    #muted_conversation_title {
        margin: 0 0 1 0;
    }

    #muted_conversation_hint {
        margin: 0 0 1 0;
        color: #b7c0c9;
    }

    #muted_conversation_select {
        margin: 0 0 1 0;
    }

    #muted_conversation_apply {
        margin: 0 1 0 0;
    }

    #reaction_picker_title {
        margin: 0 0 1 0;
    }

    #reaction_select {
        margin: 0 0 1 0;
    }

    #reaction_apply {
        margin: 0 1 0 0;
    }

    #auth_panel {
        height: 1fr;
        border: round #f0c674;
        background: #11161b;
    }

    #auth_body,
    #message_panel,
    #conversation_panel {
        height: 1fr;
    }

    #auth_header,
    #left_header,
    #right_header {
        margin: 0 0 1 0;
    }

    #auth_title {
        text-style: bold;
    }

    #auth_summary {
        margin: 0 0 1 0;
    }

    #auth_credentials_row {
        height: auto;
        margin: 0 0 1 0;
    }

    #client_id_input {
        width: 1fr;
        margin: 0 1 0 0;
    }

    #client_secret_input {
        width: 1fr;
        margin: 0 1 0 0;
    }

    #auth_url_row {
        height: auto;
        margin: 1 0 0 0;
    }

    #auth_url_label {
        width: auto;
        margin: 1 1 0 0;
    }

    #auth_url {
        height: 4;
        margin: 1 0 0 0;
        padding: 1 2;
        border: round #888;
        background: #11161b;
        color: #d9e2ec;
    }

    #start_auth {
        margin: 0 1 0 0;
    }

    #copy_auth_url {
        margin: 0 1 0 0;
    }

    .panel_title {
        text-style: bold;
        color: #f6f8fa;
    }

    .panel_hint {
        color: #b7c0c9;
    }

    .loading_indicator {
        color: #f0c674;
        margin: 0 0 1 0;
    }

    .conversation_label {
        width: 100%;
        color: #e8edf2;
    }

    .message_label {
        width: 100%;
        color: #e8edf2;
    }

    ListView {
        background: #11161b;
        color: #e8edf2;
    }

    ListItem {
        color: #e8edf2;
    }

    ListItem.--highlight,
    ListItem:focus {
        background: #1c2731;
        color: #fdfdfd;
    }

    Input {
        color: #f6f8fa;
    }

    Input .input--placeholder {
        color: #7f8c99;
    }

    Static,
    Label {
        color: #e8edf2;
    }

    .hidden {
        display: none;
    }
    """
    BINDINGS = [
        Binding("q", "quit", "Quit"),
        Binding("r", "refresh", "Refresh"),
        Binding("l", "logout", "Log Out"),
        Binding("c", "focus_conversations", "Conversations", priority=True),
        Binding("v", "focus_messages", "Messages", priority=True),
        Binding("m", "focus_composer", "Compose", priority=True),
        Binding("escape", "cancel", "Cancel"),
        Binding("R", "reply", "Reply"),
        Binding("+", "react", "Add Reaction"),
        Binding("-", "unreact", "Remove Reaction"),
        Binding("o", "open_attachment", "Open Attachment"),
        Binding("M", "mute_conversation_locally", "Mute Locally"),
        Binding("u", "manage_muted_conversations", "Muted List"),
        Binding("a", "start_auth", "Authenticate"),
        Binding("y", "copy_auth_url", "Copy Auth URL"),
    ]

    selected_conversation_id: reactive[str | None] = reactive(None)
    selected_message_id: reactive[str | None] = reactive(None)
    app_mode: reactive[str] = reactive("auth")
    is_refreshing: reactive[bool] = reactive(False)
    is_history_loading: reactive[bool] = reactive(False)

    def __init__(self, config: AppConfig, db: Database) -> None:
        super().__init__()
        self.config = config
        self.db = db
        self.auth = AuthCoordinator(config)
        self.notifier = NotificationManager(db, focus_policy=config.focus_policy)
        self.token_manager: OAuthTokenManager | None = None
        self.client: ZohoCliqClient | None = None
        self.sync_engine: SyncEngine | None = None
        self.reply_target: str | None = None
        self.history_loading_for: set[str] = set()
        self.history_exhausted_for: set[str] = set()
        self.pending_selected_message_id: str | None = None
        self.attachment_open_path_by_message_id: dict[str, Path] = {}
        self.poll_timer: Timer | None = None
        self.retry_countdown_timer: Timer | None = None
        self.status_text = "Ready"
        self.status_retry_countdown: RetryCountdown | None = None
        self.sync_notice_text = ""
        self.sync_notice_retry_countdown: RetryCountdown | None = None

    def compose(self) -> ComposeResult:
        yield Header(show_clock=True)
        yield Container(
            VerticalScroll(
                Static("Zoho Cliq Setup", id="auth_title"),
                Static("", id="auth_summary"),
                Horizontal(
                    Input(value=self.config.client_id, placeholder="Zoho Client ID", id="client_id_input"),
                    Input(value=self.config.client_secret, placeholder="Zoho Client Secret", password=True, id="client_secret_input"),
                    Button("Save Credentials", id="save_auth_config"),
                    id="auth_credentials_row",
                ),
                Horizontal(
                    Static("Consent URL", id="auth_url_label", classes="panel_title"),
                    Button("Start OAuth", id="start_auth", variant="primary"),
                    Button("Copy URL", id="copy_auth_url"),
                    Button("Retry Load", id="retry_auth"),
                    id="auth_url_row",
                ),
                Static("", id="auth_url"),
                id="auth_panel",
            ),
            Horizontal(
                Vertical(
                    Static("Conversations", id="left_header", classes="panel_title"),
                    Static("DMs, group chats, and channels", classes="panel_hint"),
                    Static("Refreshing conversations...", id="conversation_loading", classes="loading_indicator hidden"),
                    ConversationList(id="conversations"),
                    id="left",
                ),
                Vertical(
                    Static("Messages", id="right_header", classes="panel_title"),
                    Static("History, replies, and reactions", classes="panel_hint"),
                    Static("Refreshing messages...", id="message_loading", classes="loading_indicator hidden"),
                    MessageList(id="messages"),
                    Horizontal(
                        Button("Open Attachment", id="open_attachment"),
                        id="attachment_actions",
                        classes="hidden",
                    ),
                    Input(placeholder="Type a message and press Enter", id="composer"),
                    id="right",
                ),
                id="main",
            ),
            id="main_container",
        )
        yield Static("", id="sync_notice", classes="hidden")
        yield Static("Ready", id="status")
        yield Footer()

    def on_mount(self) -> None:
        self.title = self.config.terminal_title
        self._restore_theme_preference()
        self.poll_timer = self.set_interval(self.config.poll_interval_seconds, self._poll_refresh, pause=True)
        self.retry_countdown_timer = self.set_interval(1, self._refresh_retry_countdowns, pause=True)
        self.call_after_refresh(self._initialize_state)

    def watch_app_mode(self, _: str) -> None:
        self.refresh_bindings()

    def watch_theme(self, theme: str) -> None:
        if theme in self.available_themes:
            self.db.set_sync_value(THEME_PREFERENCE_KEY, theme)

    def watch_is_refreshing(self, is_refreshing: bool) -> None:
        self._set_indicator_visibility("#conversation_loading", is_refreshing)
        if not self.is_history_loading:
            self._set_indicator_visibility("#message_loading", is_refreshing)

    def watch_is_history_loading(self, is_history_loading: bool) -> None:
        self._set_indicator_visibility("#message_loading", is_history_loading or self.is_refreshing)

    def check_action(self, action: str, parameters: tuple[object, ...]) -> bool | None:
        auth_only_actions = {"start_auth", "copy_auth_url"}
        main_only_actions = {
            "logout",
            "refresh",
            "focus_conversations",
            "focus_messages",
            "focus_composer",
            "reply",
            "react",
            "unreact",
            "open_attachment",
            "mute_conversation_locally",
            "manage_muted_conversations",
        }
        if isinstance(self.screen, ModalScreen) and action in main_only_actions:
            return False
        if self.app_mode == "auth" and action in main_only_actions:
            return False
        if self.app_mode == "main" and action in auth_only_actions:
            return False
        if action in {"focus_conversations", "focus_messages", "focus_composer"}:
            try:
                composer = self.query_one("#composer", Input)
            except NoMatches:
                return True
            if self.focused is composer and composer.value and action != "focus_composer":
                return False
        return True

    def _restore_theme_preference(self) -> None:
        saved_theme = self.db.get_sync_value(THEME_PREFERENCE_KEY)
        if saved_theme and saved_theme in self.available_themes:
            self.theme = saved_theme

    def on_app_focus(self, _: AppFocus) -> None:
        import os
        os.environ["TEXTUAL_APP_FOCUS"] = "1"
        self.refresh_bindings()

    def on_app_blur(self, _: AppBlur) -> None:
        import os
        os.environ["TEXTUAL_APP_FOCUS"] = "0"

    @on(Key)
    def handle_empty_composer_navigation_shortcut(self, event: Key) -> None:
        if self.app_mode != "main" or event.key != "v":
            return
        try:
            composer = self.query_one("#composer", Input)
        except NoMatches:
            return
        if self.focused is not composer or composer.value:
            return
        event.prevent_default()
        event.stop()
        self.action_focus_messages()

    def _initialize_state(self) -> None:
        missing = self.auth.validate_config()
        if missing:
            self._show_auth_setup(
                AuthStatus(
                    "config_error",
                    "Missing required config in .env: " + ", ".join(missing),
                    self.auth.build_authorization_url() if self.config.client_id else "",
                )
            )
            return
        if not self.auth.is_ready():
            self._show_auth_setup(
                AuthStatus(
                    "needs_auth",
                    "No refresh token found. Start OAuth to connect your Zoho Cliq account.",
                    self.auth.build_authorization_url(),
                )
            )
            return
        self._activate_runtime()
        self.action_refresh()

    def _activate_runtime(self) -> None:
        self.token_manager = OAuthTokenManager(self.config)
        self.client = ZohoCliqClient(self.config, self.token_manager)
        self.sync_engine = SyncEngine(self.db, self.client)
        self.app_mode = "main"
        if self.poll_timer:
            self.poll_timer.resume()
        self._update_layout()
        self._set_status("Authenticated. Loading conversations...")

    def _show_auth_setup(self, status: AuthStatus) -> None:
        self.app_mode = "auth"
        if self.poll_timer:
            self.poll_timer.pause()
        self._update_layout()
        summary = self.query_one("#auth_summary", Static)
        url_widget = self.query_one("#auth_url", Static)
        summary.update(status.message)
        url_widget.update(status.auth_url or "Auth URL will appear here when config is ready.")
        self._set_status(status.message)

    def _update_layout(self) -> None:
        auth_panel = self.query_one("#auth_panel")
        main_panel = self.query_one("#main")
        if self.app_mode == "main":
            auth_panel.add_class("hidden")
            main_panel.remove_class("hidden")
        else:
            main_panel.add_class("hidden")
            auth_panel.remove_class("hidden")

    def _current_auth_url(self) -> str:
        auth_url = str(self.query_one("#auth_url", Static).renderable).strip()
        if not auth_url or auth_url == "Auth URL will appear here when config is ready.":
            return ""
        return auth_url

    def action_start_auth(self) -> None:
        if self.app_mode != "auth":
            return
        self.start_auth_flow()

    def action_copy_auth_url(self) -> None:
        if self.app_mode != "auth":
            return
        auth_url = self._current_auth_url()
        if not auth_url:
            self._set_status("No auth URL available to copy")
            return
        self.copy_to_clipboard(auth_url)
        self._set_status("Copied auth URL to clipboard")

    def action_save_auth_config(self) -> None:
        if self.app_mode != "auth":
            return
        client_id = self.query_one("#client_id_input", Input).value.strip()
        client_secret = self.query_one("#client_secret_input", Input).value.strip()
        if not client_id or not client_secret:
            self._show_auth_setup(
                AuthStatus(
                    "config_error",
                    "Enter both the Zoho client ID and client secret to continue.",
                    self.auth.build_authorization_url() if client_id else "",
                )
            )
            return
        env_path = Path(".env")
        update_env_value(env_path, "ZOHO_CLIQ_CLIENT_ID", client_id)
        update_env_value(env_path, "ZOHO_CLIQ_CLIENT_SECRET", client_secret)
        import os
        os.environ["ZOHO_CLIQ_CLIENT_ID"] = client_id
        os.environ["ZOHO_CLIQ_CLIENT_SECRET"] = client_secret
        self.config = replace(self.config, client_id=client_id, client_secret=client_secret)
        self.auth = AuthCoordinator(self.config)
        self._initialize_state()

    @on(Button.Pressed, "#start_auth")
    def handle_start_auth_button(self, _: Button.Pressed) -> None:
        self.start_auth_flow()

    @on(Button.Pressed, "#copy_auth_url")
    def handle_copy_auth_url_button(self, _: Button.Pressed) -> None:
        self.action_copy_auth_url()

    @on(Button.Pressed, "#save_auth_config")
    def handle_save_auth_config_button(self, _: Button.Pressed) -> None:
        self.action_save_auth_config()

    @on(Button.Pressed, "#retry_auth")
    def handle_retry_auth_button(self, _: Button.Pressed) -> None:
        self._initialize_state()

    @work(exclusive=True, thread=True)
    def start_auth_flow(self) -> None:
        status = self.auth.run_interactive_auth(open_browser=True)
        if status.state == "success":
            self.call_from_thread(self._handle_auth_success)
        else:
            self.call_from_thread(self._show_auth_setup, status)

    def _handle_auth_success(self) -> None:
        self.config = replace(self.config, refresh_token=self.auth.token_store.load().refresh_token)
        self.auth = AuthCoordinator(self.config)
        self._activate_runtime()
        self.action_refresh()

    def action_focus_conversations(self) -> None:
        conversations = self._main_widget("#conversations", ConversationList)
        if self._main_interaction_available() and conversations is not None:
            conversations.focus()

    def action_focus_messages(self) -> None:
        messages = self._main_widget("#messages", MessageList)
        if self._main_interaction_available() and messages is not None:
            messages.focus()

    def action_focus_composer(self) -> None:
        composer = self._main_widget("#composer", Input)
        if self._main_interaction_available() and composer is not None:
            composer.focus()

    def action_logout(self) -> None:
        if self.app_mode != "main":
            return
        env_path = Path(".env")
        update_env_value(env_path, "ZOHO_CLIQ_REFRESH_TOKEN", "")
        import os
        os.environ["ZOHO_CLIQ_REFRESH_TOKEN"] = ""
        self.auth.token_store.clear()
        self.config = replace(self.config, refresh_token="")
        self.auth = AuthCoordinator(self.config)
        self.token_manager = None
        self.client = None
        self.sync_engine = None
        if self.poll_timer:
            self.poll_timer.pause()
        self.reply_target = None
        self.history_loading_for.clear()
        self.history_exhausted_for.clear()
        self.pending_selected_message_id = None
        self.attachment_open_path_by_message_id.clear()
        self.selected_conversation_id = None
        self.selected_message_id = None
        conversations = self._main_widget("#conversations", ConversationList)
        if conversations is not None:
            conversations.set_items([])
        messages = self._main_widget("#messages", MessageList)
        if messages is not None:
            messages.set_items([])
        composer = self._main_widget("#composer", Input)
        if composer is not None:
            composer.value = ""
        self._initialize_state()

    def action_reply(self) -> None:
        if self.selected_message_id:
            self.reply_target = self.selected_message_id
            self._set_status(f"Replying to {self.selected_message_id}")
            self.action_focus_composer()

    def action_cancel(self) -> None:
        if self.app_mode != "main":
            return
        self.reply_target = None
        composer = self._main_widget("#composer", Input)
        if composer is not None:
            composer.value = ""
        self.action_focus_conversations()
        conversation = self.db.get_conversation(self.selected_conversation_id) if self.selected_conversation_id else None
        if conversation:
            self._set_status(f"Viewing {conversation.title}")
        else:
            self._set_status("Compose cancelled")

    def action_react(self) -> None:
        if self.app_mode != "main":
            return
        if not self.selected_message_id or not self.selected_conversation_id:
            self._set_status("Select a message first")
            return
        self.push_screen(ReactionPickerScreen("Add reaction", selected=":thumbsup:"), self._add_reaction)

    def action_unreact(self) -> None:
        if self.app_mode != "main":
            return
        if not self.selected_message_id or not self.selected_conversation_id:
            self._set_status("Select a message first")
            return
        self.push_screen(ReactionPickerScreen("Remove reaction", selected=":thumbsup:"), self._remove_reaction)

    def action_open_attachment(self) -> None:
        if self.app_mode != "main":
            return
        if not self.selected_message_id:
            self._set_status("Select a message first")
            return
        self.open_selected_attachment()

    def action_mute_conversation_locally(self) -> None:
        if self.app_mode != "main" or not self.selected_conversation_id:
            self._set_status("Select a conversation first")
            return
        conversation = self.db.get_conversation(self.selected_conversation_id)
        if not conversation:
            self._set_status("Select a conversation first")
            return
        self.db.set_local_conversation_muted(conversation.conversation_id, True)
        self.selected_message_id = None
        self._refresh_visible_conversations_from_cache()
        self._set_status(f"Muted locally: {conversation.title}")

    def action_manage_muted_conversations(self) -> None:
        if self.app_mode != "main":
            return
        muted_ids = self.db.get_local_muted_conversation_ids()
        if not muted_ids:
            self._set_status("No locally muted conversations")
            return
        conversations = [
            conversation
            for conversation in self.db.list_conversations()
            if conversation.conversation_id in muted_ids
        ]
        if not conversations:
            self._set_status("No locally muted conversations")
            return
        self.push_screen(MutedConversationScreen(conversations), self._unmute_local_conversation)

    def _add_reaction(self, emoji: str | None) -> None:
        if emoji and not is_valid_reaction_shortcode(emoji):
            self._set_status("Select a valid reaction shortcode")
            return
        if emoji and self.selected_conversation_id and self.selected_message_id and self.client:
            conversation = self.db.get_conversation(self.selected_conversation_id)
            if conversation:
                self.client.add_reaction(conversation.chat_id, self.selected_message_id, emoji)
                self.action_refresh()

    def _remove_reaction(self, emoji: str | None) -> None:
        if emoji and not is_valid_reaction_shortcode(emoji):
            self._set_status("Select a valid reaction shortcode")
            return
        if emoji and self.selected_conversation_id and self.selected_message_id and self.client:
            conversation = self.db.get_conversation(self.selected_conversation_id)
            if conversation:
                self.client.remove_reaction(conversation.chat_id, self.selected_message_id, emoji)
                self.action_refresh()

    @work(exclusive=True, thread=True)
    def action_refresh(self) -> None:
        if not self.sync_engine:
            return
        self._schedule_refreshing(True)
        try:
            result = self.sync_engine.sync_once()
            self.call_from_thread(self._apply_sync_result, result)
        except Exception as exc:  # noqa: BLE001 - keep automatic polling failures visible
            self.call_from_thread(self._handle_refresh_failure, str(exc))
        finally:
            self._schedule_refreshing(False)

    def _poll_refresh(self) -> None:
        if self.app_mode != "main" or self.is_refreshing or not self.sync_engine:
            return
        self.action_refresh()

    def _apply_sync_result(self, result) -> None:
        if self.app_mode != "main":
            return
        self._refresh_visible_conversations(result.conversations, focus_if_selected_missing=True)
        for event in result.events:
            conversation = self.db.get_conversation(event.conversation_id)
            if conversation:
                self.notifier.publish(conversation.title, event.summary, event)
        self._set_sync_notice(self._channel_sync_notice(result.errors))
        status = f"Synced {len(result.conversations)} conversations, {len(result.events)} new events"
        if result.errors:
            backoff_seconds = self.sync_engine.backoff_seconds(self.config.poll_interval_seconds) if self.sync_engine else self.config.poll_interval_seconds
            status += f" | errors: {len(result.errors)} | retry in {backoff_seconds}s"
        self._set_status(status)

    @on(ConversationSelected)
    def handle_conversation_selected(self, event: ConversationSelected) -> None:
        if not self._main_interaction_available():
            return
        self.selected_conversation_id = event.conversation_id
        self.selected_message_id = None
        self.render_selected_conversation()
        self.action_focus_messages()

    @on(MessageSelected)
    def handle_message_selected(self, event: MessageSelected) -> None:
        if not self._main_interaction_available():
            return
        if self.pending_selected_message_id and event.message_id != self.pending_selected_message_id:
            return
        self.selected_message_id = event.message_id
        if self.pending_selected_message_id == event.message_id:
            self.call_after_refresh(self._clear_pending_selected_message_id, event.message_id)
        self._refresh_attachment_actions()
        conversation = self.db.get_conversation(self.selected_conversation_id) if self.selected_conversation_id else None
        if conversation:
            selected_message = self._selected_message()
            if selected_message:
                timestamp_text = format_message_timestamp(selected_message.raw_payload.get("time") or selected_message.sent_at)
                self._set_status(f"Viewing {conversation.title} | {timestamp_text}")
            else:
                self._set_status(f"Viewing {conversation.title}")

    @on(OlderHistoryRequested)
    def handle_older_history_requested(self, _: OlderHistoryRequested) -> None:
        if self.app_mode != "main" or not self.selected_conversation_id:
            return
        self.load_older_history(self.selected_conversation_id)

    @on(Input.Submitted, "#composer")
    def send_message(self, event: Input.Submitted) -> None:
        if self.app_mode != "main" or not self.client:
            return
        text = event.value.strip()
        if not text or not self.selected_conversation_id:
            return
        conversation = self.db.get_conversation(self.selected_conversation_id)
        if not conversation:
            return
        sent_message_id = ""
        if conversation.kind == "channel" and conversation.channel_unique_name:
            sent_message_id = self.client.send_channel_message(
                conversation.channel_unique_name,
                text,
                reply_to=self.reply_target,
            )
        else:
            sent_message_id = self.client.send_chat_message(
                conversation.chat_id,
                text,
                reply_to=self.reply_target,
            )
        if sent_message_id:
            self.db.upsert_message(
                Message(
                    message_id=sent_message_id,
                    conversation_id=conversation.conversation_id,
                    sender_id="me",
                    sender_name="Me",
                    sent_at=datetime.now(timezone.utc).isoformat(),
                    text=text,
                    reply_to=self.reply_target,
                    is_outbound=True,
                    raw_payload={"id": sent_message_id, "content": {"text": text}},
                )
            )
        event.input.value = ""
        self.reply_target = None
        self.action_focus_messages()
        self.action_refresh()

    def render_selected_conversation(self) -> None:
        if not self.selected_conversation_id:
            return
        visible_conversations = self._visible_conversations()
        if not any(conversation.conversation_id == self.selected_conversation_id for conversation in visible_conversations):
            self.selected_conversation_id = visible_conversations[0].conversation_id if visible_conversations else None
            self.selected_message_id = None
            if not self.selected_conversation_id:
                conversations_widget = self._main_widget("#conversations", ConversationList)
                if conversations_widget is not None:
                    conversations_widget.set_items([])
                messages_widget = self._main_widget("#messages", MessageList)
                if messages_widget is not None:
                    messages_widget.set_items([])
                self._refresh_attachment_actions()
                self._set_status("All visible conversations are muted")
                return
        self.db.clear_unread_count(self.selected_conversation_id)
        requested_selected_message_id = self.selected_message_id
        messages = self.db.list_messages(self.selected_conversation_id, limit=100)
        messages_widget = self._main_widget("#messages", MessageList)
        if messages_widget is not None:
            messages_widget.set_items(
                messages,
                selected_message_id=requested_selected_message_id,
            )
        if requested_selected_message_id:
            self.pending_selected_message_id = requested_selected_message_id
            self.call_after_refresh(self._stabilize_message_selection, requested_selected_message_id)
        conversations_widget = self._main_widget("#conversations", ConversationList)
        if conversations_widget is not None:
            conversations_widget.set_items(visible_conversations)
        if messages and self.selected_message_id is None:
            self.selected_message_id = messages[-1].message_id
        self._refresh_attachment_actions()
        conversation = self.db.get_conversation(self.selected_conversation_id)
        if conversation:
            self._set_status(f"Viewing {conversation.title}")

    def _visible_conversations(self, conversations: list[Conversation] | None = None) -> list[Conversation]:
        source = conversations if conversations is not None else self.db.list_conversations()
        local_muted_ids = self.db.get_local_muted_conversation_ids()
        return [conversation for conversation in source if not conversation_is_muted(conversation, local_muted_ids)]

    def _refresh_visible_conversations(self, conversations: list[Conversation] | None = None, *, focus_if_selected_missing: bool = False) -> None:
        visible_conversations = self._visible_conversations(conversations)
        conversations_widget = self._main_widget("#conversations", ConversationList)
        if conversations_widget is not None:
            conversations_widget.set_items(visible_conversations)
        selected_was_hidden = False
        if self.selected_conversation_id and not any(
            conversation.conversation_id == self.selected_conversation_id for conversation in visible_conversations
        ):
            self.selected_conversation_id = visible_conversations[0].conversation_id if visible_conversations else None
            self.selected_message_id = None
            selected_was_hidden = True
        if not self.selected_conversation_id and visible_conversations:
            self.selected_conversation_id = visible_conversations[0].conversation_id
            self.render_selected_conversation()
            if focus_if_selected_missing or selected_was_hidden:
                self.action_focus_messages()
            return
        if not visible_conversations:
            messages_widget = self._main_widget("#messages", MessageList)
            if messages_widget is not None:
                messages_widget.set_items([])
            self._refresh_attachment_actions()
            self._set_status("All visible conversations are muted")
            return
        self.render_selected_conversation()
        if focus_if_selected_missing and selected_was_hidden:
            self.action_focus_messages()

    def _refresh_visible_conversations_from_cache(self) -> None:
        self._refresh_visible_conversations(self.db.list_conversations(), focus_if_selected_missing=True)

    def _unmute_local_conversation(self, conversation_id: str | None) -> None:
        if not conversation_id:
            return
        conversation = self.db.get_conversation(conversation_id)
        self.db.set_local_conversation_muted(conversation_id, False)
        self._refresh_visible_conversations_from_cache()
        if conversation:
            self.selected_conversation_id = conversation_id
            self.selected_message_id = None
            self.render_selected_conversation()
            self.action_focus_messages()
            self._set_status(f"Unmuted locally: {conversation.title}")

    @on(Button.Pressed, "#open_attachment")
    def handle_open_attachment_button(self, _: Button.Pressed) -> None:
        self.action_open_attachment()

    def _set_status(self, text: str) -> None:
        self.status_text = text
        self.status_retry_countdown = countdown_from_text(text)
        self._sync_retry_countdown_timer()
        rendered = render_countdown_text(self.status_text, self.status_retry_countdown)
        status_widget = self._main_widget("#status", Static)
        if status_widget is not None:
            status_widget.update(rendered)

    def _set_sync_notice(self, text: str | None) -> None:
        self.sync_notice_text = text or ""
        self.sync_notice_retry_countdown = countdown_from_text(self.sync_notice_text)
        self._sync_retry_countdown_timer()
        notice = self._main_widget("#sync_notice", Static)
        if notice is None:
            return
        if text:
            notice.update(render_countdown_text(self.sync_notice_text, self.sync_notice_retry_countdown))
            notice.remove_class("hidden")
        else:
            notice.update("")
            notice.add_class("hidden")

    def _refresh_retry_countdowns(self) -> None:
        if self.app_mode != "main":
            return
        self._render_status()
        self._render_sync_notice()
        self._sync_retry_countdown_timer()

    def _render_status(self) -> None:
        status_widget = self._main_widget("#status", Static)
        if status_widget is not None:
            status_widget.update(render_countdown_text(self.status_text, self.status_retry_countdown))

    def _render_sync_notice(self) -> None:
        if not self.sync_notice_text:
            return
        notice = self._main_widget("#sync_notice", Static)
        if notice is not None:
            notice.update(render_countdown_text(self.sync_notice_text, self.sync_notice_retry_countdown))

    def _sync_retry_countdown_timer(self) -> None:
        if not self.retry_countdown_timer:
            return
        if self.status_retry_countdown or self.sync_notice_retry_countdown:
            self.retry_countdown_timer.resume()
        else:
            self.retry_countdown_timer.pause()

    def _handle_refresh_failure(self, error: str) -> None:
        self._set_sync_notice(f"Refresh failed: {error}")
        self._set_status(f"Refresh failed: {error}")

    @work(exclusive=False, thread=True)
    def load_older_history(self, conversation_id: str) -> None:
        self._schedule_history_loading(True)
        self._load_older_history_now(conversation_id)

    def _load_older_history_now(self, conversation_id: str) -> None:
        self._schedule_history_loading(True)
        if not self.client or conversation_id in self.history_loading_for:
            self._schedule_history_loading(False)
            return
        if conversation_id in self.history_exhausted_for:
            self._schedule_status_update("No older messages available")
            self._schedule_history_loading(False)
            return

        conversation = self.db.get_conversation(conversation_id)
        if not conversation:
            self._schedule_history_loading(False)
            return
        existing_messages = self.db.list_messages(conversation_id, limit=100)
        if not existing_messages:
            self._schedule_status_update("No cached messages available yet")
            self._schedule_history_loading(False)
            return

        oldest_message = existing_messages[0]
        older_history_cursor = self._message_history_cursor(oldest_message)
        if not older_history_cursor:
            self._schedule_status_update("Unable to determine an older-history cursor for this message")
            self._schedule_history_loading(False)
            return
        self.history_loading_for.add(conversation_id)
        try:
            older_messages = self.client.get_messages(
                conversation.chat_id,
                limit=50,
                before=older_history_cursor,
            )
            inserted_count = 0
            for message in older_messages:
                message.conversation_id = conversation_id
                if conversation.channel_unique_name:
                    message.raw_payload.setdefault("channel_unique_name", conversation.channel_unique_name)
                if self.db.upsert_message(message):
                    inserted_count += 1
            if not older_messages or inserted_count == 0:
                self.history_exhausted_for.add(conversation_id)
                self._on_ui_thread(self._render_history_page_result, conversation_id, oldest_message.message_id)
                self._schedule_status_update("No older messages available")
                return
            self._on_ui_thread(self._render_history_page_result, conversation_id, oldest_message.message_id)
            self._schedule_status_update(f"Loaded {inserted_count} older messages")
        except Exception as exc:  # noqa: BLE001 - keep history paging resilient
            self._schedule_status_update(f"Failed to load older messages: {exc}")
        finally:
            self.history_loading_for.discard(conversation_id)
            self._schedule_history_loading(False)

    def _render_history_page_result(self, conversation_id: str, selected_message_id: str) -> None:
        if self.selected_conversation_id != conversation_id:
            return
        self.pending_selected_message_id = selected_message_id
        self.selected_message_id = selected_message_id
        self.render_selected_conversation()
        self.call_after_refresh(self._stabilize_message_selection, selected_message_id)

    def _on_ui_thread(self, callback, *args) -> None:
        if self._thread_id == threading.get_ident():
            callback(*args)
            return
        self.call_from_thread(callback, *args)

    def _schedule_status_update(self, text: str) -> None:
        self._on_ui_thread(self._queue_status_update, text)

    def _queue_status_update(self, text: str) -> None:
        self.call_after_refresh(self._set_status, text)

    def _stabilize_message_selection(self, message_id: str) -> None:
        messages = self._main_widget("#messages", MessageList)
        if messages is None:
            return
        for index, item in enumerate(messages.query("ListItem")):
            if item.name == message_id:
                self.pending_selected_message_id = message_id
                self.selected_message_id = message_id
                messages.index = index
                return

    def _clear_pending_selected_message_id(self, message_id: str) -> None:
        if self.pending_selected_message_id == message_id:
            self.pending_selected_message_id = None

    def _set_indicator_visibility(self, selector: str, visible: bool) -> None:
        indicator = self._main_widget(selector, Static)
        if indicator is None:
            return
        if visible:
            indicator.remove_class("hidden")
        else:
            indicator.add_class("hidden")

    def _schedule_refreshing(self, is_refreshing: bool) -> None:
        self._on_ui_thread(self._set_refreshing, is_refreshing)

    def _set_refreshing(self, is_refreshing: bool) -> None:
        self.is_refreshing = is_refreshing

    def _schedule_history_loading(self, is_history_loading: bool) -> None:
        self._on_ui_thread(self._set_history_loading, is_history_loading)

    def _set_history_loading(self, is_history_loading: bool) -> None:
        self.is_history_loading = is_history_loading

    @staticmethod
    def _message_history_cursor(message: Message) -> str | None:
        raw_time = message.raw_payload.get("time") if isinstance(message.raw_payload, dict) else None
        if raw_time is not None and str(raw_time).strip():
            return str(raw_time)
        sent_at = str(message.sent_at).strip()
        if sent_at.isdigit():
            return sent_at
        return None

    @work(exclusive=False, thread=True)
    def open_selected_attachment(self) -> None:
        if not self.selected_conversation_id or not self.selected_message_id or not self.client:
            return
        message = next(
            (item for item in self.db.list_messages(self.selected_conversation_id, limit=100) if item.message_id == self.selected_message_id),
            None,
        )
        if not message:
            self._schedule_status_update("Unable to find the selected message")
            return
        attachment = self._message_attachment(message)
        if not attachment:
            self._schedule_status_update("Selected message does not include an attachment")
            return
        file_id = str(attachment.get("id") or "").strip()
        file_name = str(attachment.get("name") or "attachment").strip() or "attachment"
        if not file_id:
            self._schedule_status_update("Attachment is missing a file identifier")
            return
        try:
            content, _ = self.client.download_file(file_id)
            target_path = self._write_attachment_temp_file(file_name, content)
            webbrowser.open(target_path.as_uri())
            self._schedule_status_update(f"Opened attachment in browser: {file_name}")
        except Exception as exc:  # noqa: BLE001 - keep attachment open resilient
            self._schedule_status_update(self._attachment_open_error_message(exc))

    def _refresh_attachment_actions(self) -> None:
        actions = self._main_widget("#attachment_actions", Horizontal)
        if actions is None:
            return
        message = self._selected_message()
        if message and self._message_attachment(message):
            actions.remove_class("hidden")
        else:
            actions.add_class("hidden")

    def _selected_message(self) -> Message | None:
        if not self.selected_conversation_id or not self.selected_message_id:
            return None
        for message in self.db.list_messages(self.selected_conversation_id, limit=100):
            if message.message_id == self.selected_message_id:
                return message
        return None

    def _main_interaction_available(self) -> bool:
        return self.app_mode == "main" and not isinstance(self.screen, ModalScreen)

    def _main_widget(self, selector: str, widget_type=None):
        try:
            if isinstance(self.screen, ModalScreen) and len(self.screen_stack) >= 2:
                screen = self.screen_stack[-2]
                if widget_type is None:
                    return screen.query_one(selector)
                return screen.query_one(selector, widget_type)
            if widget_type is None:
                return self.query_one(selector)
            return self.query_one(selector, widget_type)
        except NoMatches:
            return None

    @staticmethod
    def _message_attachment(message: Message) -> dict[str, object] | None:
        content = message.raw_payload.get("content") if isinstance(message.raw_payload, dict) else None
        if not isinstance(content, dict):
            return None
        file_info = content.get("file")
        return file_info if isinstance(file_info, dict) else None

    @staticmethod
    def _channel_sync_notice(errors: list[str]) -> str | None:
        for error in errors:
            text = error.strip()
            lowered = text.lower()
            if "channel refresh backoff active" in lowered:
                return f"Channels unavailable: {text}"
            if "channels api throttled" in lowered:
                return f"Channels unavailable: {text}"
            if "channel fetch failed" in lowered:
                return f"Channels unavailable: {text}"
            if "get /channels" in lowered and ("throttl" in lowered or "limit" in lowered or "backoff" in lowered):
                return f"Channels unavailable: {text}"
        return None

    def _write_attachment_temp_file(self, file_name: str, content: bytes) -> Path:
        safe_name = Path(file_name).name or "attachment"
        suffix = Path(safe_name).suffix
        stem = Path(safe_name).stem or "attachment"
        fd, temp_path = tempfile.mkstemp(prefix=f"cliq-{stem}-", suffix=suffix)
        path = Path(temp_path)
        with os.fdopen(fd, "wb") as handle:
            handle.write(content)
        self.attachment_open_path_by_message_id[self.selected_message_id or path.name] = path
        return path

    @staticmethod
    def _attachment_open_error_message(exc: Exception) -> str:
        text = str(exc)
        if "oauthtoken_scope_invalid" in text and "/files/" in text:
            return "Failed to open attachment: missing ZohoCliq.Attachments.READ scope. Log out and authenticate again."
        return f"Failed to open attachment: {text}"


def is_valid_reaction_shortcode(value: str) -> bool:
    return value in {shortcode for _, shortcode in REACTION_SHORTCODES}
