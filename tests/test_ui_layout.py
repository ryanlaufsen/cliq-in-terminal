import asyncio
from pathlib import Path

from cliq_terminal.config import AppConfig
from cliq_terminal.store.db import Database
from cliq_terminal.ui.app import CliqTerminalApp


def _auth_config() -> AppConfig:
    return AppConfig(
        client_id="client-id",
        client_secret="",
        redirect_uri="http://localhost:8765/callback",
        refresh_token="",
        accounts_base="https://accounts.zoho.com",
        api_base="https://cliq.zoho.com",
        poll_interval_seconds=30,
        focus_policy="notify_on_unknown",
        terminal_title="Cliq in Terminal",
        db_path=Path(":memory:"),
        token_path=Path(".cliq-terminal/test-layout-tokens.json"),
    )


def test_compact_layout_keeps_key_text_visible() -> None:
    async def run() -> None:
        config = _auth_config()
        db = Database(":memory:")
        try:
            app = CliqTerminalApp(config, db)
            async with app.run_test(headless=True, size=(86, 12)) as pilot:
                await pilot.pause(1.0)
                title = app.query_one("#auth_title")
                save_button = app.query_one("#save_auth_config")
                start_button = app.query_one("#start_auth")
                assert title.region.height > 0
                assert save_button.region.height > 0
                assert start_button.region.height > 0
                assert title.region.y < app.size.height
                assert save_button.region.y < app.size.height
                assert start_button.region.y < app.size.height
        finally:
            db.close()

    asyncio.run(run())


def test_auth_layout_keeps_consent_actions_visible_in_short_window() -> None:
    async def run() -> None:
        config = _auth_config()
        db = Database(":memory:")
        try:
            app = CliqTerminalApp(config, db)
            async with app.run_test(headless=True, size=(86, 14)) as pilot:
                await pilot.pause(1.0)
                start_button = app.query_one("#start_auth")
                copy_button = app.query_one("#copy_auth_url")
                save_button = app.query_one("#save_auth_config")
                screen_height = app.size.height
                assert start_button.region.height > 0
                assert copy_button.region.height > 0
                assert save_button.region.height > 0
                assert start_button.region.y < screen_height
                assert copy_button.region.y < screen_height
                assert save_button.region.y < screen_height
                assert start_button.region.x + start_button.region.width <= app.size.width
                assert copy_button.region.x + copy_button.region.width <= app.size.width
        finally:
            db.close()

    asyncio.run(run())
