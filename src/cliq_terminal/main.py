from __future__ import annotations

from cliq_terminal.config import load_config
from cliq_terminal.store.db import Database
from cliq_terminal.ui.app import CliqTerminalApp


def main() -> None:
    config = load_config()
    db = Database(config.db_path)
    app = CliqTerminalApp(config, db)
    try:
        app.run()
    finally:
        db.close()


if __name__ == "__main__":
    main()
