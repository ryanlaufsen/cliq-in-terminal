from __future__ import annotations

import json

from cliq_terminal.auth.coordinator import AuthCoordinator
from cliq_terminal.config import load_config


def main() -> None:
    config = load_config()
    coordinator = AuthCoordinator(config)
    status = coordinator.run_interactive_auth(open_browser=False)
    print(status.message)
    if status.auth_url:
        print(status.auth_url)
    if status.state != "success":
        raise SystemExit(1)
    bundle = coordinator.token_store.load()
    print(json.dumps({"scope": bundle.scope, "api_domain": bundle.api_domain}, indent=2))


if __name__ == "__main__":
    main()
