import asyncio

from cliq_terminal.config import load_config
from cliq_terminal.store.db import Database
from cliq_terminal.ui.app import CliqTerminalApp


def test_compact_layout_keeps_key_text_visible() -> None:
    async def run() -> None:
        config = load_config()
        db = Database(":memory:")
        try:
            app = CliqTerminalApp(config, db)
            async with app.run_test(headless=True, size=(86, 12)) as pilot:
                await pilot.pause(1.0)
                svg = app.export_screenshot()
            assert "Conversations" in svg
            assert "Messages" in svg
            assert "Authenticated" in svg or "No refresh token found" in svg or "Missing required config" in svg
        finally:
            db.close()

    asyncio.run(run())
