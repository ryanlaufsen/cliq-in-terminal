from __future__ import annotations

from datetime import datetime, timedelta, timezone
from urllib.parse import urlencode

import httpx

from cliq_terminal.auth.token_store import TokenBundle, TokenStore
from cliq_terminal.config import AppConfig


class OAuthError(RuntimeError):
    pass


class OAuthTokenManager:
    def __init__(self, config: AppConfig) -> None:
        self.config = config
        self.store = TokenStore(config.token_path)

    def authorization_url(self) -> str:
        params = {
            "scope": self.config.oauth_scope_string,
            "client_id": self.config.client_id,
            "response_type": "code",
            "redirect_uri": self.config.redirect_uri,
            "access_type": "offline",
            "prompt": "consent",
        }
        return f"{self.config.accounts_base}/oauth/v2/auth?{urlencode(params)}"

    def get_access_token(self) -> str:
        bundle = self.store.load()
        if bundle.is_valid():
            return bundle.access_token
        return self.refresh_access_token(bundle).access_token

    def refresh_access_token(self, existing: TokenBundle | None = None) -> TokenBundle:
        current = existing or self.store.load()
        refresh_token = current.refresh_token or self.config.refresh_token
        if not refresh_token:
            raise OAuthError(
                "No refresh token configured. Complete the OAuth setup in README.md and store the refresh token in .env or tokens.json."
            )
        response = httpx.post(
            f"{self.config.accounts_base}/oauth/v2/token",
            params={
                "refresh_token": refresh_token,
                "grant_type": "refresh_token",
                "client_id": self.config.client_id,
                "client_secret": self.config.client_secret,
                "redirect_uri": self.config.redirect_uri,
                "scope": self.config.oauth_scope_string,
            },
            timeout=30.0,
        )
        if response.status_code >= 400:
            raise OAuthError(f"Token refresh failed: {response.status_code} {response.text}")
        payload = response.json()
        expires_in = int(payload.get("expires_in", 3600))
        bundle = TokenBundle(
            access_token=payload["access_token"],
            refresh_token=refresh_token,
            expires_at=(datetime.now(timezone.utc) + timedelta(seconds=expires_in)).isoformat(),
            scope=payload.get("scope", self.config.oauth_scope_string),
            api_domain=payload.get("api_domain", self.config.api_base),
            token_type=payload.get("token_type", "Bearer"),
        )
        self.store.save(bundle)
        return bundle
