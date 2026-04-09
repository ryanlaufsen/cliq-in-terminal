from __future__ import annotations

from collections.abc import Iterable
from datetime import datetime, timezone
import json
import re
from typing import Any

import httpx

from cliq_terminal.auth.oauth import OAuthTokenManager
from cliq_terminal.config import AppConfig
from cliq_terminal.models import Conversation, Message, ReactionSummary


class ZohoCliqError(RuntimeError):
    pass


class ZohoCliqPartialChannelsError(ZohoCliqError):
    def __init__(self, message: str, *, channels: list[Conversation]) -> None:
        super().__init__(message)
        self.channels = channels


class ZohoCliqClient:
    def __init__(self, config: AppConfig, token_manager: OAuthTokenManager) -> None:
        self.config = config
        self.token_manager = token_manager
        self._client = httpx.Client(timeout=30.0)

    def _headers(self) -> dict[str, str]:
        token = self.token_manager.get_access_token()
        return {
            "Authorization": f"Zoho-oauthtoken {token}",
            "Content-Type": "application/json",
        }

    def _auth_headers(self) -> dict[str, str]:
        token = self.token_manager.get_access_token()
        return {
            "Authorization": f"Zoho-oauthtoken {token}",
        }

    def _request(self, method: str, path: str, *, params: dict[str, Any] | None = None, json_body: dict[str, Any] | None = None) -> dict[str, Any]:
        response = self._client.request(
            method,
            f"{self.config.api_base}/api/v2{path}",
            headers=self._headers(),
            params=params,
            json=json_body,
        )
        if response.status_code >= 400:
            raise ZohoCliqError(f"Cliq API error {response.status_code} for {method} {path}: {response.text}")
        if response.status_code == 204 or not response.text.strip():
            return {}
        return response.json()

    def list_chats(self) -> list[Conversation]:
        payload = self._request("GET", "/chats", params={"limit": 100})
        return [normalize_chat(item) for item in payload.get("chats", []) if item.get("chat_type") != "bot"]

    def list_channels(self, oldest_non_channel_at: str | None = None) -> list[Conversation]:
        channels: list[Conversation] = []
        next_token: str | None = None
        while True:
            params = {"joined": "true", "limit": 100, "order_by": "-last_modified_time"}
            if next_token:
                params["next_token"] = next_token
            try:
                payload = self._request("GET", "/channels", params=params)
            except Exception as exc:
                if channels:
                    raise ZohoCliqPartialChannelsError(str(exc), channels=list(channels)) from exc
                raise
            for item in payload.get("channels", []):
                channels.append(normalize_channel(item))
            next_token = payload.get("next_token")
            if not next_token or _should_stop_channel_pagination(channels, oldest_non_channel_at):
                break
        return channels

    def get_messages(self, chat_id: str, limit: int = 50, before: str | None = None) -> list[Message]:
        params: dict[str, Any] = {"limit": limit}
        if before:
            params["totime"] = before
        payload = self._request("GET", f"/chats/{chat_id}/messages", params=params)
        return [normalize_message(chat_id, item) for item in payload.get("data", payload.get("messages", []))]

    def get_reactions(self, chat_id: str, message_id: str) -> list[ReactionSummary]:
        payload = self._request("GET", f"/chats/{chat_id}/messages/{message_id}/reactions")
        return normalize_reactions(payload)

    def send_chat_message(self, chat_id: str, text: str, reply_to: str | None = None, mark_as_read: bool = True) -> str:
        body: dict[str, Any] = {"text": text, "mark_as_read": mark_as_read}
        if reply_to:
            body["reply_to"] = reply_to
        payload = self._request("POST", f"/chats/{chat_id}/message", json_body=body)
        return str(payload.get("message_id", ""))

    def send_channel_message(self, channel_unique_name: str, text: str, reply_to: str | None = None) -> str:
        body: dict[str, Any] = {"text": text}
        if reply_to:
            body["reply_to"] = reply_to
        payload = self._request("POST", f"/channelsbyname/{channel_unique_name}/message", json_body=body)
        return str(payload.get("message_id", ""))

    def add_reaction(self, chat_id: str, message_id: str, emoji: str) -> None:
        self._request("POST", f"/chats/{chat_id}/messages/{message_id}/reactions", json_body={"emoji_code": emoji})

    def remove_reaction(self, chat_id: str, message_id: str, emoji: str) -> None:
        self._request("DELETE", f"/chats/{chat_id}/messages/{message_id}/reactions", json_body={"emoji_code": emoji})

    def download_file(self, file_id: str) -> tuple[bytes, str]:
        response = self._client.request(
            "GET",
            f"{self.config.api_base}/api/v2/files/{file_id}",
            headers=self._auth_headers(),
        )
        if response.status_code >= 400:
            raise ZohoCliqError(f"Cliq API error {response.status_code} for GET /files/{file_id}: {response.text}")
        return response.content, response.headers.get("Content-Type", "application/octet-stream")


def normalize_chat(item: dict[str, Any]) -> Conversation:
    participants = ", ".join(member.get("name", "") for member in item.get("recipients_summary", []))
    title = item.get("name") or participants or item.get("chat_id", "Unknown chat")
    chat_type = str(item.get("chat_type") or "").lower()
    return Conversation(
        conversation_id=f"chat:{item['chat_id']}",
        source_id=item["chat_id"],
        kind="dm" if chat_type == "dm" else "group",
        title=title,
        chat_id=item["chat_id"],
        recipient_summary=participants,
        last_message_at=(item.get("last_message_info") or {}).get("time"),
        raw_json=json.dumps(item),
    )



def normalize_channel(item: dict[str, Any]) -> Conversation:
    channel_id = str(item.get("channel_id") or item.get("id") or item.get("unique_name") or "")
    if not channel_id:
        raise ZohoCliqError(f"Channel payload missing channel identifier: {item}")
    title = item.get("name") or item.get("unique_name") or channel_id or "Unknown channel"
    chat_id = item.get("chat_id") or channel_id
    return Conversation(
        conversation_id=f"channel:{channel_id}",
        source_id=channel_id,
        kind="channel",
        title=title,
        chat_id=str(chat_id),
        channel_unique_name=item.get("unique_name"),
        recipient_summary=item.get("description", ""),
        last_message_at=(item.get("last_message_info") or {}).get("time"),
        raw_json=json.dumps(item),
    )



def normalize_message(chat_id: str, item: dict[str, Any]) -> Message:
    sender = item.get("sender") or {}
    content = item.get("content") or {}
    raw_reactions = item.get("reactions") or []
    text = message_text_from_payload(item)
    return Message(
        message_id=str(item.get("id") or item.get("message_id") or ""),
        conversation_id=f"chat:{chat_id}",
        sender_id=str(sender.get("id") or item.get("sender_id") or ""),
        sender_name=sender.get("name") or item.get("sender_name") or "Unknown",
        sent_at=str(item.get("time") or item.get("sent_time") or ""),
        text=text,
        reply_to=item.get("reply_to"),
        reactions=list(_coerce_reactions(raw_reactions)),
        raw_payload=item,
    )



def _coerce_reactions(items: Iterable[dict[str, Any]]) -> Iterable[ReactionSummary]:
    for reaction in items:
        yield ReactionSummary(
            emoji=str(reaction.get("reaction") or reaction.get("emoji_code") or reaction.get("emoji") or ""),
            count=int(reaction.get("count") or len(reaction.get("users", [])) or 0),
            reactors=tuple(user.get("name", "") for user in reaction.get("users", [])),
            reacted_by_me=bool(reaction.get("reacted_by_you") or reaction.get("reacted_by_me")),
        )



def normalize_reactions(payload: dict[str, Any]) -> list[ReactionSummary]:
    items = payload.get("reactions") or payload.get("data") or []
    return list(_coerce_reactions(items))


def _replace_mentions(text: str, mentions: Iterable[dict[str, Any]] | dict[str, dict[str, Any]]) -> str:
    mention_items = mentions.values() if isinstance(mentions, dict) else mentions
    mention_names = {
        str(mention.get("user_id") or mention.get("id") or ""): mention.get("name") or ""
        for mention in mention_items
        if (mention.get("user_id") or mention.get("id")) and mention.get("name")
    }
    if not mention_names:
        return text

    def replace(match: re.Match[str]) -> str:
        user_id = match.group(1)
        name = mention_names.get(user_id)
        return f"@{name}" if name else match.group(0)

    return re.sub(r"\{@([^}]+)\}", replace, text)


def message_text_from_payload(item: dict[str, Any]) -> str:
    content = item.get("content") or {}
    mentions = item.get("mentions") or []
    explicit_text = content.get("text") or item.get("text") or ""
    if explicit_text:
        return _replace_mentions(explicit_text, mentions)

    attachment_label = _attachment_label(content)
    attachment_comment = content.get("comment") or item.get("comment") or ""
    if attachment_label and attachment_comment:
        return f"{attachment_label}\n{_replace_mentions(attachment_comment, mentions)}"
    if attachment_label:
        return attachment_label
    if attachment_comment:
        return _replace_mentions(attachment_comment, mentions)
    return ""


def _attachment_label(content: dict[str, Any]) -> str:
    file_info = content.get("file") or {}
    name = str(file_info.get("name") or "").strip()
    return f"[{name}]" if name else ""


def _should_stop_channel_pagination(channels: list[Conversation], oldest_non_channel_at: str | None) -> bool:
    cutoff = _parse_timestamp(oldest_non_channel_at)
    if cutoff is None:
        return True
    channel_timestamps = [_parse_timestamp(channel.last_message_at) for channel in channels]
    valid_timestamps = [timestamp for timestamp in channel_timestamps if timestamp is not None]
    if not valid_timestamps:
        return True
    return min(valid_timestamps) <= cutoff


def _parse_timestamp(value: str | None) -> datetime | None:
    if not value:
        return None
    normalized = value.strip()
    if not normalized:
        return None
    if normalized.endswith("Z"):
        normalized = normalized[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(normalized)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=timezone.utc)
    return parsed
