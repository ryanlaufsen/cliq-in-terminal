# Cliq in Terminal

A local CLI/TUI client for Zoho Cliq built around Zoho's official OAuth 2.0 and REST APIs. It supports direct messages, group chats, channels, message history, replies, reactions, polling-based updates, local cache, and best-effort desktop notifications.

## Features

- Browse DMs, group chats, and channels in one normalized conversation list
- Read recent message history for the selected conversation
- Send messages and reply to an explicitly selected message
- View reaction summaries per message
- Add and remove your own reactions
- Poll for new messages and reaction changes with SQLite-backed dedupe
- Skip message-history polling for conversations whose list payload marks them as currently muted
- Hide currently muted conversations from the visible conversation list while retaining their cached local state
- Fall back to a local mute registry for chats if Zoho does not expose chat mute state in official read payloads
- Resume from local cache on startup
- Integrated first-run OAuth flow inside the app when no refresh token is configured
- Send desktop notifications when the app is not focused
- Explicitly ignores calls, audio, and video features

## Official API Mapping

Based on Zoho Cliq REST API v2 and Zoho OAuth docs:

- OAuth authorization and refresh: `{accounts_base}/oauth/v2/auth`, `{accounts_base}/oauth/v2/token`
- Chats list: `GET /api/v2/chats`
- Channels list: `GET /api/v2/channels`
- Messages history: `GET /api/v2/chats/{chat_id}/messages`
- Send chat message or reply: `POST /api/v2/chats/{chat_id}/message`
- Send channel message or reply: `POST /api/v2/channelsbyname/{channel_unique_name}/message`
- Read reactions: `GET /api/v2/chats/{chat_id}/messages/{message_id}/reactions`
- Add reaction: `POST /api/v2/chats/{chat_id}/messages/{message_id}/reactions`
- Remove reaction: `DELETE /api/v2/chats/{chat_id}/messages/{message_id}/reactions`

Zoho docs used:

- https://www.zoho.com/cliq/help/restapi/v2/
- https://accounts.zoho.com/developerconsole

## Required Scopes

Request these OAuth scopes during consent:

- `ZohoCliq.Chats.READ`
- `ZohoCliq.Channels.READ`
- `ZohoCliq.Messages.READ`
- `ZohoCliq.Attachments.READ`
- `ZohoCliq.messageactions.READ`
- `ZohoCliq.messageactions.CREATE`
- `ZohoCliq.messageactions.DELETE`
- `ZohoCliq.Webhooks.CREATE`

`ZohoCliq.Webhooks.CREATE` is used because Zoho documents message-post APIs under that scope. Reaction APIs use the separate `ZohoCliq.messageactions.*` scopes.

## Setup

1. Install Python 3.12.
2. Create a Zoho OAuth client in the correct regional accounts console.
3. Set a redirect URI such as `http://localhost:8765/callback`.
4. Copy `.env.example` to `.env` and fill in:
   - `ZOHO_CLIQ_CLIENT_ID`
   - `ZOHO_CLIQ_CLIENT_SECRET`
   - `ZOHO_CLIQ_REDIRECT_URI`
   - `ZOHO_CLIQ_ACCOUNTS_BASE`
   - `ZOHO_CLIQ_API_BASE`
5. Install the package:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -e .[dev]
```

You can also run tools directly from the virtual environment without activating it:

```powershell
.\.venv\Scripts\python.exe -m pip install -e .[dev]
```

## First Run Auth

Run the app normally:

```powershell
cliq-terminal
```

If `ZOHO_CLIQ_REFRESH_TOKEN` is missing, the app opens an in-app setup screen. Start OAuth from there, approve Zoho consent in your browser, and the app will save the refresh token into `.env` automatically.

If `ZOHO_CLIQ_CLIENT_ID` or `ZOHO_CLIQ_CLIENT_SECRET` is missing, you can now enter them directly on the in-app setup screen and save them without editing `.env` by hand first.

Fallback helper if needed:

```powershell
cliq-terminal-auth
```

## Keyboard Shortcuts

- `a`: start OAuth from the setup screen
- `l`: log out of the current account and return to the setup screen
- `r`: refresh and poll immediately
- `c`: focus conversation list
- `v`: focus message list
- `m`: focus composer
- `R`: reply to the currently selected message
- `+`: add reaction to the selected message
- `-`: remove your reaction from the selected message
- `o`: open the selected attachment in your browser
- `M`: locally mute and hide the selected conversation
- `u`: open the list of locally muted conversations and unhide one
- `q`: quit

## Focus and Notification Behavior

Focus suppression is best effort.

- When Textual reports the app has focus, notifications are suppressed.
- When the app is clearly unfocused, notifications are sent.
- When focus is uncertain, behavior falls back to `ZOHO_CLIQ_FOCUS_POLICY`.
- Default: `notify_on_unknown`

Supported values:

- `notify_on_unknown`: fail safe and notify if focus cannot be proven
- `suppress_on_unknown`: suppress notification if focus cannot be determined

If your terminal host does not report focus transitions reliably, you can override the detector with:

- `ZOHO_CLIQ_FORCE_FOCUS_STATE=focused`
- `ZOHO_CLIQ_FORCE_FOCUS_STATE=unfocused`
- `ZOHO_CLIQ_FORCE_FOCUS_STATE=unknown`

Terminal caveats:

- Textual app focus/blur events are the primary signal and work best when the host terminal forwards focus changes consistently.
- Some Windows terminal hosts or multiplexed sessions may behave more like `unknown` most of the time.
- When reliability is uncertain, prefer `notify_on_unknown` for fail-safe alerts or set `ZOHO_CLIQ_FORCE_FOCUS_STATE` explicitly for your environment.

Platform delivery is best effort:

- Windows: PowerShell `System.Windows.Forms.NotifyIcon`
- macOS: `osascript`
- Linux: `notify-send`

## Local State

Stored under `.cliq-terminal/` by default:

- `cliq.sqlite3`: conversations, messages, reactions, sync state, notification dedupe
- `tokens.json`: refreshed access token metadata

## Tests

```powershell
.\.venv\Scripts\python.exe -m pytest -p no:cacheprovider -q
```

If you already activated the virtual environment, this also works:

```powershell
python -m pytest -p no:cacheprovider -q
```

For the full test inventory, grouped run order, and parallel PowerShell job examples, see [`TESTING.md`](TESTING.md).

## Known Limitations

- Polling is used instead of a real-time stream because public personal-account event streaming may be unavailable.
- Reply support depends on Zoho accepting `reply_to` for the target conversation route.
- Reaction-change detection compares snapshots of cached messages; it does not imply a dedicated reaction event endpoint.
- Existing refresh tokens authorized before the `ZohoCliq.messageactions.*` scopes were added will need fresh user consent before reaction reads/writes can be verified live.
- Existing refresh tokens authorized before the `ZohoCliq.Attachments.READ` scope was added will need fresh user consent before in-app attachment opening can work.
- Windows notifications are best effort and may vary by host terminal and desktop policy.
- Rich attachment rendering is still intentionally minimal: file/image messages render as attachment labels plus any comment text, and opening the file downloads it via the official API before handing it to the browser.
- Muted-conversation sync suppression depends on Zoho including mute metadata in the list payload. Live channel payloads on this tenant include `muted_interval`; sampled `/chats` payloads currently do not.
- Because sampled `/chats` payloads on this tenant do not expose mute state, muted DMs/group chats currently use a local fallback mute registry inside the app rather than true upstream mute-state discovery.
