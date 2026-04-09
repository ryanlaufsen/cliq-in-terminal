from dataclasses import replace

from cliq_terminal.api.client import ZohoCliqClient
from cliq_terminal.config import AppConfig, DEFAULT_SCOPES


class _TokenManagerStub:
    def get_access_token(self) -> str:
        return "token"


def _make_config() -> AppConfig:
    from pathlib import Path

    return AppConfig(
        client_id="client-id",
        client_secret="client-secret",
        redirect_uri="http://localhost:8765/callback",
        refresh_token="refresh-token",
        accounts_base="https://accounts.zoho.com",
        api_base="https://cliq.zoho.com",
        poll_interval_seconds=30,
        focus_policy="notify_on_unknown",
        terminal_title="Cliq in Terminal",
        db_path=Path(":memory:"),
        token_path=Path("tokens.json"),
    )


def test_default_scopes_include_messageactions_permissions() -> None:
    assert "ZohoCliq.messageactions.READ" in DEFAULT_SCOPES
    assert "ZohoCliq.messageactions.CREATE" in DEFAULT_SCOPES
    assert "ZohoCliq.messageactions.DELETE" in DEFAULT_SCOPES


def test_add_reaction_uses_emoji_code_payload(monkeypatch) -> None:
    client = ZohoCliqClient(_make_config(), _TokenManagerStub())
    captured: dict[str, object] = {}

    def fake_request(method: str, path: str, *, params=None, json_body=None):
        captured["method"] = method
        captured["path"] = path
        captured["json_body"] = json_body
        return {}

    monkeypatch.setattr(client, "_request", fake_request)
    client.add_reaction("chat-1", "message-1", ":smile:")

    assert captured == {
        "method": "POST",
        "path": "/chats/chat-1/messages/message-1/reactions",
        "json_body": {"emoji_code": ":smile:"},
    }


def test_remove_reaction_uses_delete_body_instead_of_path_parameter(monkeypatch) -> None:
    client = ZohoCliqClient(_make_config(), _TokenManagerStub())
    captured: dict[str, object] = {}

    def fake_request(method: str, path: str, *, params=None, json_body=None):
        captured["method"] = method
        captured["path"] = path
        captured["json_body"] = json_body
        return {}

    monkeypatch.setattr(client, "_request", fake_request)
    client.remove_reaction("chat-1", "message-1", ":smile:")

    assert captured == {
        "method": "DELETE",
        "path": "/chats/chat-1/messages/message-1/reactions",
        "json_body": {"emoji_code": ":smile:"},
    }


def test_get_messages_uses_totime_for_older_history_paging(monkeypatch) -> None:
    client = ZohoCliqClient(_make_config(), _TokenManagerStub())
    captured: dict[str, object] = {}

    def fake_request(method: str, path: str, *, params=None, json_body=None):
        captured["method"] = method
        captured["path"] = path
        captured["params"] = params
        return {"data": []}

    monkeypatch.setattr(client, "_request", fake_request)
    client.get_messages("chat-1", limit=25, before="1712623325000")

    assert captured == {
        "method": "GET",
        "path": "/chats/chat-1/messages",
        "params": {"limit": 25, "totime": "1712623325000"},
    }


def test_list_channels_stops_after_first_page_when_cutoff_is_reached(monkeypatch) -> None:
    client = ZohoCliqClient(_make_config(), _TokenManagerStub())
    calls: list[dict[str, object] | None] = []
    responses = [
        {
            "channels": [
                {
                    "channel_id": "chan-1",
                    "chat_id": "chat-1",
                    "unique_name": "eng",
                    "name": "Engineering",
                    "last_message_info": {"time": "2026-01-01T00:00:00+00:00"},
                }
            ],
            "next_token": "page-2",
        }
    ]

    def fake_request(method: str, path: str, *, params=None, json_body=None):
        calls.append(params)
        return responses[len(calls) - 1]

    monkeypatch.setattr(client, "_request", fake_request)

    channels = client.list_channels("2026-02-01T00:00:00+00:00")

    assert len(channels) == 1
    assert calls == [{"joined": "true", "limit": 100}]


def test_list_channels_continues_pagination_when_oldest_channel_is_newer_than_cutoff(monkeypatch) -> None:
    client = ZohoCliqClient(_make_config(), _TokenManagerStub())
    calls: list[dict[str, object] | None] = []
    responses = [
        {
            "channels": [
                {
                    "channel_id": "chan-1",
                    "chat_id": "chat-1",
                    "unique_name": "eng",
                    "name": "Engineering",
                    "last_message_info": {"time": "2026-03-01T00:00:00+00:00"},
                }
            ],
            "next_token": "page-2",
        },
        {
            "channels": [
                {
                    "channel_id": "chan-2",
                    "chat_id": "chat-2",
                    "unique_name": "ops",
                    "name": "Operations",
                    "last_message_info": {"time": "2026-01-01T00:00:00+00:00"},
                }
            ]
        },
    ]

    def fake_request(method: str, path: str, *, params=None, json_body=None):
        calls.append(params)
        return responses[len(calls) - 1]

    monkeypatch.setattr(client, "_request", fake_request)

    channels = client.list_channels("2026-02-01T00:00:00+00:00")

    assert [channel.conversation_id for channel in channels] == ["channel:chan-1", "channel:chan-2"]
    assert calls == [
        {"joined": "true", "limit": 100},
        {"joined": "true", "limit": 100, "next_token": "page-2"},
    ]
