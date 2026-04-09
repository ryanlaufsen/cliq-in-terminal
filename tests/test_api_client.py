from dataclasses import replace

from cliq_terminal.api.client import ZohoCliqClient, ZohoCliqPartialChannelsError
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
    assert "ZohoCliq.Attachments.READ" in DEFAULT_SCOPES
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


def test_download_file_uses_files_endpoint(monkeypatch) -> None:
    client = ZohoCliqClient(_make_config(), _TokenManagerStub())

    class _Response:
        status_code = 200
        content = b"pdf-bytes"
        text = ""
        headers = {"Content-Type": "application/pdf"}

    captured: dict[str, object] = {}

    def fake_request(method: str, url: str, *, headers=None):
        captured["method"] = method
        captured["url"] = url
        captured["headers"] = headers
        return _Response()

    monkeypatch.setattr(client._client, "request", fake_request)
    content, content_type = client.download_file("file-1")

    assert content == b"pdf-bytes"
    assert content_type == "application/pdf"
    assert captured == {
        "method": "GET",
        "url": "https://cliq.zoho.com/api/v2/files/file-1",
        "headers": {"Authorization": "Zoho-oauthtoken token"},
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
    assert calls == [{"joined": "true", "limit": 100, "order_by": "-last_modified_time"}]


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
        {"joined": "true", "limit": 100, "order_by": "-last_modified_time"},
        {"joined": "true", "limit": 100, "next_token": "page-2", "order_by": "-last_modified_time"},
    ]


def test_list_channels_preserves_first_page_when_later_page_fails(monkeypatch) -> None:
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
        }
    ]

    def fake_request(method: str, path: str, *, params=None, json_body=None):
        calls.append(params)
        if len(calls) == 1:
            return responses[0]
        raise RuntimeError('Cliq API error 429 for GET /channels: {"code":"request_limit_exceeded","message":"You have exceeded the URL throttle limits."}')

    monkeypatch.setattr(client, "_request", fake_request)

    try:
        client.list_channels("2026-02-01T00:00:00+00:00")
        assert False, "Expected partial channel error"
    except ZohoCliqPartialChannelsError as exc:
        assert [channel.conversation_id for channel in exc.channels] == ["channel:chan-1"]

    assert calls == [
        {"joined": "true", "limit": 100, "order_by": "-last_modified_time"},
        {"joined": "true", "limit": 100, "next_token": "page-2", "order_by": "-last_modified_time"},
    ]
