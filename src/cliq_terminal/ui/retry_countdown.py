from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import re


RETRY_COUNTDOWN_PATTERN = re.compile(r"retry in (\d+)s", re.IGNORECASE)
RETRY_SECONDS_TOKEN = "__cliq_retry_seconds__"


@dataclass(slots=True)
class RetryCountdown:
    template: str
    retry_at: datetime


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def countdown_from_text(text: str) -> RetryCountdown | None:
    match = RETRY_COUNTDOWN_PATTERN.search(text)
    if not match:
        return None
    seconds = int(match.group(1))
    template = RETRY_COUNTDOWN_PATTERN.sub(f"retry in {RETRY_SECONDS_TOKEN}s", text, count=1)
    return RetryCountdown(template=template, retry_at=utc_now() + timedelta(seconds=seconds))


def render_countdown_text(text: str, countdown: RetryCountdown | None) -> str:
    if not countdown:
        return text
    remaining = max(int((countdown.retry_at - utc_now()).total_seconds()), 0)
    return countdown.template.replace(RETRY_SECONDS_TOKEN, str(remaining), 1)
