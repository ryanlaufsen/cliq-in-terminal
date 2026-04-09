from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import os


DEFAULT_SCOPES = [
    "ZohoCliq.Chats.READ",
    "ZohoCliq.Channels.READ",
    "ZohoCliq.Messages.READ",
    "ZohoCliq.Attachments.READ",
    "ZohoCliq.messageactions.READ",
    "ZohoCliq.messageactions.CREATE",
    "ZohoCliq.messageactions.DELETE",
    "ZohoCliq.Webhooks.CREATE",
]


@dataclass(slots=True)
class AppConfig:
    client_id: str
    client_secret: str
    redirect_uri: str
    refresh_token: str
    accounts_base: str
    api_base: str
    poll_interval_seconds: int
    focus_policy: str
    terminal_title: str
    db_path: Path
    token_path: Path

    @property
    def oauth_scope_string(self) -> str:
        return ",".join(DEFAULT_SCOPES)



def _read_env_file() -> None:
    env_path = Path(".env")
    if not env_path.exists():
        return
    for line in env_path.read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or "=" not in stripped:
            continue
        key, value = stripped.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip())



def load_config() -> AppConfig:
    _read_env_file()
    db_path = Path(os.getenv("ZOHO_CLIQ_DB_PATH", ".cliq-terminal/cliq.sqlite3"))
    token_path = Path(os.getenv("ZOHO_CLIQ_TOKEN_PATH", ".cliq-terminal/tokens.json"))
    db_path.parent.mkdir(parents=True, exist_ok=True)
    token_path.parent.mkdir(parents=True, exist_ok=True)
    return AppConfig(
        client_id=os.getenv("ZOHO_CLIQ_CLIENT_ID", ""),
        client_secret=os.getenv("ZOHO_CLIQ_CLIENT_SECRET", ""),
        redirect_uri=os.getenv("ZOHO_CLIQ_REDIRECT_URI", "http://localhost:8765/callback"),
        refresh_token=os.getenv("ZOHO_CLIQ_REFRESH_TOKEN", ""),
        accounts_base=os.getenv("ZOHO_CLIQ_ACCOUNTS_BASE", "https://accounts.zoho.com").rstrip("/"),
        api_base=os.getenv("ZOHO_CLIQ_API_BASE", "https://cliq.zoho.com").rstrip("/"),
        poll_interval_seconds=int(os.getenv("ZOHO_CLIQ_POLL_INTERVAL_SECONDS", "30")),
        focus_policy=os.getenv("ZOHO_CLIQ_FOCUS_POLICY", "notify_on_unknown"),
        terminal_title=os.getenv("ZOHO_CLIQ_TERMINAL_TITLE", "Cliq in Terminal"),
        db_path=db_path,
        token_path=token_path,
    )
