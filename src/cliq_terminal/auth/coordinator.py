from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from threading import Event
from typing import Any
from urllib.parse import parse_qs, urlencode, urlparse
import json
import webbrowser

import httpx

from cliq_terminal.auth.token_store import TokenBundle, TokenStore
from cliq_terminal.config import AppConfig


@dataclass(slots=True)
class CallbackResult:
    code: str = ""
    error: str = ""
    error_description: str = ""


@dataclass(slots=True)
class AuthStatus:
    state: str
    message: str
    auth_url: str = ""


class AuthCoordinator:
    def __init__(self, config: AppConfig) -> None:
        self.config = config
        self.token_store = TokenStore(config.token_path)

    def validate_config(self) -> list[str]:
        missing: list[str] = []
        if not self.config.client_id:
            missing.append("ZOHO_CLIQ_CLIENT_ID")
        if not self.config.client_secret:
            missing.append("ZOHO_CLIQ_CLIENT_SECRET")
        if not self.config.redirect_uri:
            missing.append("ZOHO_CLIQ_REDIRECT_URI")
        return missing

    def is_ready(self) -> bool:
        bundle = self.token_store.load()
        return bool(self.config.refresh_token or bundle.refresh_token)

    def build_authorization_url(self) -> str:
        return f"{self.config.accounts_base}/oauth/v2/auth?{urlencode({
            'scope': self.config.oauth_scope_string,
            'client_id': self.config.client_id,
            'response_type': 'code',
            'redirect_uri': self.config.redirect_uri,
            'access_type': 'offline',
            'prompt': 'consent',
        })}"

    def maybe_open_browser(self, url: str) -> bool:
        try:
            return webbrowser.open(url)
        except Exception:
            return False

    def run_interactive_auth(self, *, open_browser: bool = True) -> AuthStatus:
        missing = self.validate_config()
        if missing:
            return AuthStatus("config_error", f"Missing config: {', '.join(missing)}")

        server, callback, done = self.build_callback_server()
        auth_url = self.build_authorization_url()
        opened = self.maybe_open_browser(auth_url) if open_browser else False
        status_message = "Browser opened for Zoho consent." if opened else "Open the Zoho consent URL manually."

        try:
            server.timeout = 1
            while not done.is_set():
                server.handle_request()
        finally:
            server.server_close()

        if callback.error:
            return AuthStatus(
                "auth_error",
                f"Zoho returned an error: {(callback.error + ' ' + callback.error_description).strip()}",
                auth_url,
            )
        if not callback.code:
            return AuthStatus("auth_error", "No authorization code received.", auth_url)

        try:
            tokens = self.exchange_code_for_tokens(callback.code)
        except Exception as exc:  # noqa: BLE001
            return AuthStatus("token_error", f"Token exchange failed: {exc}", auth_url)

        refresh_token = tokens.get("refresh_token", "")
        if not refresh_token:
            return AuthStatus(
                "token_error",
                f"No refresh token returned. Response keys: {sorted(tokens.keys())}",
                auth_url,
            )

        self.persist_tokens(tokens)
        return AuthStatus("success", "Zoho authorization completed. Loading chats...", auth_url)

    def exchange_code_for_tokens(self, code: str) -> dict[str, Any]:
        response = httpx.post(
            f"{self.config.accounts_base}/oauth/v2/token",
            params={
                "code": code,
                "grant_type": "authorization_code",
                "client_id": self.config.client_id,
                "client_secret": self.config.client_secret,
                "redirect_uri": self.config.redirect_uri,
                "scope": self.config.oauth_scope_string,
            },
            timeout=30.0,
        )
        response.raise_for_status()
        return response.json()

    def persist_tokens(self, tokens: dict[str, Any]) -> None:
        refresh_token = tokens.get("refresh_token", "")
        env_path = Path(".env")
        if env_path.exists() and refresh_token:
            update_env_value(env_path, "ZOHO_CLIQ_REFRESH_TOKEN", refresh_token)

        expires_in = int(tokens.get("expires_in", 3600))
        bundle = TokenBundle(
            access_token=tokens.get("access_token", ""),
            refresh_token=refresh_token or self.config.refresh_token,
            expires_at=(datetime.now(timezone.utc) + timedelta(seconds=expires_in)).isoformat(),
            scope=tokens.get("scope", self.config.oauth_scope_string),
            api_domain=tokens.get("api_domain", self.config.api_base),
            token_type=tokens.get("token_type", "Bearer"),
        )
        self.token_store.save(bundle)

    def build_callback_server(self) -> tuple[HTTPServer, CallbackResult, Event]:
        result = CallbackResult()
        done = Event()

        class CallbackHandler(BaseHTTPRequestHandler):
            def do_GET(self) -> None:  # noqa: N802
                parsed = urlparse(self.path)
                params = parse_qs(parsed.query)
                result.code = params.get("code", [""])[0]
                result.error = params.get("error", [""])[0]
                result.error_description = params.get("error_description", [""])[0]
                status = 200 if result.code else 400
                body = (
                    "Zoho authorization captured. Return to the terminal app."
                    if result.code
                    else f"Authorization failed: {result.error or 'unknown error'}"
                )
                self.send_response(status)
                self.send_header("Content-Type", "text/plain; charset=utf-8")
                self.end_headers()
                self.wfile.write(body.encode("utf-8"))
                done.set()

            def log_message(self, format: str, *args: object) -> None:
                return

        server = HTTPServer(("127.0.0.1", 8765), CallbackHandler)
        return server, result, done


def update_env_value(env_path: Path, key: str, value: str) -> None:
    if env_path.exists():
        lines = env_path.read_text(encoding="utf-8").splitlines()
    else:
        lines = []
    updated = False
    rewritten: list[str] = []
    for line in lines:
        if line.startswith(f"{key}="):
            rewritten.append(f"{key}={value}")
            updated = True
        else:
            rewritten.append(line)
    if not updated:
        rewritten.append(f"{key}={value}")
    env_path.write_text("\n".join(rewritten) + "\n", encoding="utf-8")
