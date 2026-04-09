# Cliq in Terminal

A local TUI client for Zoho Cliq built around Zoho's official OAuth 2.0 and REST APIs. It focuses on personal terminal use with direct messages, group chats, channels, message history, replies, reactions, polling-based sync, SQLite-backed local state, and best-effort desktop notifications.

Calls, audio, and video are intentionally out of scope.

## Current Status

The app currently supports:

- Browsing DMs, group chats, and channels in one normalized conversation list
- Reading recent message history for the selected conversation
- Loading older history when you scroll to the top of the message list
- Sending new messages
- Replying to a selected message
- Viewing reaction summaries on messages
- Adding and removing your own reactions
- Polling for new messages and reaction changes
- SQLite-backed local cache, unread tracking, and notification dedupe
- Hiding muted conversations from the visible UI
- Falling back to a local mute registry for chats when Zoho does not expose chat mute state
- Opening file and image attachments in your browser after downloading them through the official API
- Best-effort desktop notifications when the app is not focused
- In-app first-run auth and credential entry

## Official API Mapping

Based on Zoho Cliq REST API v2 and Zoho OAuth docs:

- OAuth authorization and refresh: `{accounts_base}/oauth/v2/auth`, `{accounts_base}/oauth/v2/token`
- Chats list for DMs and group chats: `GET /api/v2/chats`
- Channels list: `GET /api/v2/channels`
- Message history: `GET /api/v2/chats/{chat_id}/messages`
- Send chat message or reply: `POST /api/v2/chats/{chat_id}/message`
- Send channel message or reply: `POST /api/v2/channelsbyname/{channel_unique_name}/message`
- Read reactions: `GET /api/v2/chats/{chat_id}/messages/{message_id}/reactions`
- Add reaction: `POST /api/v2/chats/{chat_id}/messages/{message_id}/reactions`
- Remove reaction: `DELETE /api/v2/chats/{chat_id}/messages/{message_id}/reactions`
- Download attachment content: `GET /api/v2/files/{file_id}`

Zoho documentation:

- https://www.zoho.com/cliq/help/restapi/v2/
- https://accounts.zoho.com/developerconsole

## Required OAuth Scopes

Request these scopes during consent:

- `ZohoCliq.Chats.READ`
- `ZohoCliq.Channels.READ`
- `ZohoCliq.Messages.READ`
- `ZohoCliq.Attachments.READ`
- `ZohoCliq.messageactions.READ`
- `ZohoCliq.messageactions.CREATE`
- `ZohoCliq.messageactions.DELETE`
- `ZohoCliq.Webhooks.CREATE`

`ZohoCliq.Webhooks.CREATE` is currently included because Zoho documents message-post APIs under that scope. Reaction APIs use the separate `ZohoCliq.messageactions.*` scopes.

## Setup

1. Install Python 3.12.
2. Create a Zoho OAuth client in the correct regional Zoho accounts console.
3. Add a redirect URI such as `http://localhost:8765/callback`.
4. Create a virtual environment and install the project:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e .[dev]
```

You do not need to create or edit `.env` by hand for the normal first-run flow anymore.

If you prefer to preconfigure values outside the UI, the app still reads environment variables and an optional repo-root `.env` file.

## First Run

Start the app:

```powershell
.\.venv\Scripts\cliq-terminal.exe
```

If the project is installed into your active environment, this also works:

```powershell
cliq-terminal
```

On first run:

1. Enter your Zoho client ID and client secret in the setup screen.
2. Choose `Save Credentials`.
3. Choose `Start OAuth`.
4. Approve the Zoho consent flow in your browser.
5. Return to the terminal app after the local callback is captured.

The app will create or update `.env` for saved credentials and the refresh token automatically, and it also stores refreshed access-token metadata under `.cliq-terminal/tokens.json`.

If you want the auth bootstrap flow without launching the TUI, there is also a helper command:

```powershell
cliq-terminal-auth
```

## Runtime Behavior

- The app resumes from cached conversations and messages stored in SQLite.
- Sync is polling-based, with a default interval of 30 seconds.
- Message inserts are idempotent and notification events are deduplicated locally.
- Reaction change detection is derived by diffing cached message reaction snapshots.
- Channel refreshes use a conservative backoff when the channels API appears throttled.
- Conversations detected as muted are skipped during message-history polling.
- Chats can also be muted locally inside the app even when upstream mute metadata is unavailable.

## Keyboard Shortcuts

- `a`: start OAuth from the setup screen
- `y`: copy the consent URL from the setup screen
- `l`: log out of the current account and return to setup
- `r`: refresh and poll immediately
- `c`: focus the conversation list
- `v`: focus the message list
- `m`: focus the composer
- `R`: reply to the selected message
- `+`: add a reaction to the selected message
- `-`: remove your reaction from the selected message
- `o`: open the selected attachment in your browser
- `M`: locally mute and hide the selected conversation
- `u`: open the locally muted list and unhide a conversation
- `q`: quit

The footer shows the active bindings in context, and the auth screen exposes its primary actions on-screen.

## Configuration

The app reads these values from the environment or an optional repo-root `.env` file:

- `ZOHO_CLIQ_CLIENT_ID`
- `ZOHO_CLIQ_CLIENT_SECRET`
- `ZOHO_CLIQ_REDIRECT_URI`
- `ZOHO_CLIQ_REFRESH_TOKEN`
- `ZOHO_CLIQ_ACCOUNTS_BASE`
- `ZOHO_CLIQ_API_BASE`
- `ZOHO_CLIQ_POLL_INTERVAL_SECONDS`
- `ZOHO_CLIQ_FOCUS_POLICY`
- `ZOHO_CLIQ_FORCE_FOCUS_STATE`
- `ZOHO_CLIQ_DB_PATH`
- `ZOHO_CLIQ_TOKEN_PATH`
- `ZOHO_CLIQ_TERMINAL_TITLE`

Current defaults:

- `ZOHO_CLIQ_REDIRECT_URI=http://localhost:8765/callback`
- `ZOHO_CLIQ_ACCOUNTS_BASE=https://accounts.zoho.com`
- `ZOHO_CLIQ_API_BASE=https://cliq.zoho.com`
- `ZOHO_CLIQ_POLL_INTERVAL_SECONDS=30`
- `ZOHO_CLIQ_FOCUS_POLICY=notify_on_unknown`
- `ZOHO_CLIQ_DB_PATH=.cliq-terminal/cliq.sqlite3`
- `ZOHO_CLIQ_TOKEN_PATH=.cliq-terminal/tokens.json`
- `ZOHO_CLIQ_TERMINAL_TITLE=Cliq in Terminal`

## Focus and Notification Behavior

Focus suppression is best effort.

- When Textual reports the app has focus, notifications are suppressed.
- When the app is clearly unfocused, notifications are sent.
- When focus is uncertain, behavior falls back to `ZOHO_CLIQ_FOCUS_POLICY`.
- Default policy: `notify_on_unknown`

Supported `ZOHO_CLIQ_FOCUS_POLICY` values:

- `notify_on_unknown`: fail safe and notify if focus cannot be proven
- `suppress_on_unknown`: suppress notifications when focus is uncertain

You can also force the detector state:

- `ZOHO_CLIQ_FORCE_FOCUS_STATE=focused`
- `ZOHO_CLIQ_FORCE_FOCUS_STATE=unfocused`
- `ZOHO_CLIQ_FORCE_FOCUS_STATE=unknown`

Platform delivery is best effort:

- Windows: PowerShell `System.Windows.Forms.NotifyIcon`
- macOS: `osascript`
- Linux: `notify-send`

## Local State

By default the app stores local state under `.cliq-terminal/`:

- `cliq.sqlite3`: conversations, messages, reactions, unread counters, sync values, muted conversation state, notification dedupe
- `tokens.json`: refreshed access-token metadata and refresh-token fallback storage

The app also persists the selected Textual theme in SQLite so it can be restored on the next launch.

## Repo Guide

The surrounding repo includes a few project docs worth using alongside the app:

- `AGENTS.md`: implementation guardrails and workflow rules for agent-driven changes
- `DEVLOG.md`: running engineering log and next steps
- `TODO.md`: small fixes and backlog items
- `TESTING.md`: current automated test inventory and recommended commands
- `CONTEXT.md`: extra project context

## Development and Tests

Run the full test suite:

```powershell
.\.venv\Scripts\python.exe -m pytest -q
```

Focused test groupings and parallel PowerShell job examples are documented in [`TESTING.md`](TESTING.md).

## Known Limitations

- Polling is used instead of a real-time personal-account event stream.
- Reply support depends on Zoho accepting `reply_to` for the target route.
- Reaction-change detection is inferred from snapshot diffs, not from a dedicated reaction-event endpoint.
- Existing refresh tokens authorized before the reaction scopes were added need fresh consent before reaction reads and writes can be validated live.
- Existing refresh tokens authorized before `ZohoCliq.Attachments.READ` was added need fresh consent before attachment opening can work.
- Attachment rendering is intentionally plain text first: file and image messages render as labels plus available text/comment content.
- Channel refresh can temporarily fall back to cached channels when the upstream channels API appears throttled.
- Muted-conversation sync suppression depends on Zoho exposing mute metadata in list payloads. Sampled channel payloads include `muted_interval`, while sampled `/chats` payloads on this tenant currently do not.
- Because sampled `/chats` payloads do not currently expose mute state here, muted DMs and group chats rely on the local mute registry rather than authoritative upstream mute discovery.
- Desktop notification reliability can vary by terminal host, OS policy, and focus-event support.
