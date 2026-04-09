from __future__ import annotations

import os
import subprocess
import sys
from typing import Literal

from cliq_terminal.models import SyncEvent
from cliq_terminal.store.db import Database

FocusState = Literal["focused", "unfocused", "unknown"]


class FocusDetector:
    def current_state(self) -> FocusState:
        forced = os.getenv("ZOHO_CLIQ_FORCE_FOCUS_STATE", "").strip().lower()
        if forced in {"focused", "unfocused", "unknown"}:
            return forced  # type: ignore[return-value]
        if os.getenv("TEXTUAL_APP_FOCUS") == "1":
            return "focused"
        if os.getenv("TEXTUAL_APP_FOCUS") == "0":
            return "unfocused"
        return "unknown"


class NotificationManager:
    def __init__(self, db: Database, focus_policy: str = "notify_on_unknown") -> None:
        self.db = db
        self.focus_policy = focus_policy
        self.focus_detector = FocusDetector()

    def should_notify(self) -> bool:
        state = self.focus_detector.current_state()
        if state == "unfocused":
            return True
        if state == "focused":
            return False
        return self.focus_policy == "notify_on_unknown"

    def publish(self, title: str, body: str, event: SyncEvent) -> bool:
        if self.db.has_seen_notification(self.db.notification_key(event)):
            return False
        if not self.should_notify():
            return False
        self._dispatch(title, body)
        self.db.record_notification(event)
        return True

    def _dispatch(self, title: str, body: str) -> None:
        if sys.platform.startswith("win"):
            script = (
                "Add-Type -AssemblyName System.Windows.Forms;"
                "$n = New-Object System.Windows.Forms.NotifyIcon;"
                "$n.Icon = [System.Drawing.SystemIcons]::Information;"
                "$n.BalloonTipTitle = '%s';"
                "$n.BalloonTipText = '%s';"
                "$n.Visible = $true;"
                "$n.ShowBalloonTip(5000);"
                "Start-Sleep -Seconds 6;"
                "$n.Dispose();"
            ) % (title.replace("'", "''"), body.replace("'", "''"))
            subprocess.Popen(["powershell", "-NoProfile", "-Command", script])
            return
        if sys.platform == "darwin":
            subprocess.Popen(["osascript", "-e", f'display notification "{body}" with title "{title}"'])
            return
        subprocess.Popen(["notify-send", title, body])
