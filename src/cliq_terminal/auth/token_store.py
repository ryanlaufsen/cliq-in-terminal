from __future__ import annotations

from dataclasses import dataclass, asdict
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path


@dataclass(slots=True)
class TokenBundle:
    access_token: str = ""
    refresh_token: str = ""
    expires_at: str = ""
    scope: str = ""
    api_domain: str = ""
    token_type: str = "Bearer"

    def is_valid(self, skew_seconds: int = 60) -> bool:
        if not self.access_token or not self.expires_at:
            return False
        try:
            expires = datetime.fromisoformat(self.expires_at)
        except ValueError:
            return False
        return expires > datetime.now(timezone.utc) + timedelta(seconds=skew_seconds)


class TokenStore:
    def __init__(self, path: Path) -> None:
        self.path = path

    def load(self) -> TokenBundle:
        if not self.path.exists():
            return TokenBundle()
        data = json.loads(self.path.read_text(encoding="utf-8"))
        return TokenBundle(**data)

    def save(self, bundle: TokenBundle) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(asdict(bundle), indent=2), encoding="utf-8")

    def clear(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(asdict(TokenBundle()), indent=2), encoding="utf-8")
