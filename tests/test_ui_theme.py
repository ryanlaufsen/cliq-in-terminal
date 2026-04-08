from pathlib import Path

from cliq_terminal.config import AppConfig
from cliq_terminal.store.db import Database
from cliq_terminal.ui.app import CliqTerminalApp, THEME_PREFERENCE_KEY


def build_config() -> AppConfig:
    return AppConfig(
        client_id="",
        client_secret="",
        redirect_uri="http://localhost:8765/callback",
        refresh_token="",
        accounts_base="https://accounts.zoho.com",
        api_base="https://cliq.zoho.com",
        poll_interval_seconds=30,
        focus_policy="notify_on_unknown",
        terminal_title="Cliq in Terminal",
        db_path=Path(":memory:"),
        token_path=Path(".cliq-terminal/tokens.json"),
    )


def test_selected_theme_is_saved_to_local_state() -> None:
    db = Database(":memory:")
    try:
        app = CliqTerminalApp(build_config(), db)
        app.watch_theme("textual-light")
        assert db.get_sync_value(THEME_PREFERENCE_KEY) == "textual-light"
    finally:
        db.close()


def test_saved_theme_is_restored_on_startup() -> None:
    db = Database(":memory:")
    try:
        db.set_sync_value(THEME_PREFERENCE_KEY, "textual-light")
        app = CliqTerminalApp(build_config(), db)
        app._restore_theme_preference()
        assert app.theme == "textual-light"
    finally:
        db.close()
