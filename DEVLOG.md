# Devlog

## Current MVP status
- Project scaffold is in place for a Zoho Cliq terminal client.
- Core modules exist for config, OAuth token refresh, REST client, SQLite cache, sync engine, Textual UI, notifications, and tests.
- README documents the OAuth setup, required scopes, local config, and run flow.
- The auth/setup screen now lets users save the Zoho client ID and client secret from inside the app instead of requiring manual `.env` edits first.
- The main app now includes a logout path that clears the saved session and drops back to the setup screen without restarting.
- Local automated tests are passing from the checked-in virtual environment.
- App-level Textual startup and cached-render smoke tests are now passing locally.
- Chats, channels, and message-history payload shapes have now been sampled against a live Zoho tenant from this machine.
- The saved token now includes `ZohoCliq.messageactions.*` scopes, and live chat reaction reads plus shortcode-based add/remove calls have been revalidated against the tenant.
- Channel-side live reaction verification is still pending because the tenant is currently returning repeated `429 request_limit_exceeded` responses on `/channels`.
- Reaction entry now uses a constrained in-app shortcode picker instead of free-form text, which blocks invalid reaction formats before they hit the API.
- Message normalization now resolves known `{@user_id}` mention placeholders into `@Display Name` text when the Zoho payload includes a matching mention entry.
- The footer command surface is now mode-aware: auth-only actions disappear after login, while `Log Out` is shown as a main-mode command instead.

## Next steps
- [x] Install Python 3.12 on this machine and run the local test suite.
- [x] Fix any environment or dependency issues uncovered by the first real execution.
- [x] Launch the TUI locally to catch runtime issues in Textual event handling and widget updates.
- [x] Add better message selection semantics so reply/react targets are explicit instead of defaulting to the last rendered message.
- [ ] Re-consent with `ZohoCliq.messageactions.*` scopes and verify live reaction payload shapes against a real tenant.
- [ ] Harden sync behavior with clearer unread tracking, mark-read refresh, and failure/backoff status in the UI.
- [ ] Improve focus detection per platform and document terminal-specific caveats after live testing.
- [x] Add more tests around sync notifications, channel routing, and outbound message reconciliation.

## Known likely follow-ups
- Confirm whether additional Zoho scopes are required for posting messages or managing reactions.
- Confirm exact reaction payload shape across chats and channels.
- Confirm whether channel reply payloads accept `reply_to` uniformly.
- Replace placeholder outbound sender identity with the authenticated user profile once available from the API.

## Implemented so far

### Project foundation
- Packaged the app as a Python 3.12 project with console entry points for both the main TUI and an auth bootstrap helper.
- Kept the dependency footprint small around `httpx` and `textual`, with `pytest` configured as the dev test dependency.
- Added environment-based configuration loading from `.env` for OAuth, API base URLs, polling, local storage paths, notification behavior, and terminal title.

### Local architecture and state
- Added typed models for conversations, messages, reactions, and sync events.
- Built a SQLite store for normalized conversations, cached messages, reaction snapshots, sync state, and notification dedupe.
- Implemented idempotent message and conversation upserts so repeated polling does not duplicate rows.
- Stored reaction summaries separately per message so the sync engine can detect reaction changes over time.

### Official Zoho auth flow
- Implemented OAuth around Zoho's official auth and token endpoints only.
- Added a first-run in-app authentication screen when no refresh token is available.
- Added a localhost callback server on `127.0.0.1:8765` to capture the authorization code.
- Implemented token exchange, persisted refresh/access token metadata locally, and wrote the refresh token back into `.env`.
- Added `cliq-terminal-auth` as a fallback helper for auth bootstrapping outside the full TUI.

### API client coverage
- Implemented official REST wrappers for chat listing, joined channel listing, message history, message send, channel message send, reaction read, reaction add, and reaction delete.
- Normalized DMs and group chats from the chats API into a shared conversation model.
- Normalized channels from the channels API into the same local conversation model while preserving both `chat_id` and `channel_unique_name`.
- Routed channel history and reaction access through the underlying `chat_id`, while keeping channel sends on the channel-specific route.
- Normalized message payloads into a single message model with text, sender, reply target, and reaction summary fields.

### Sync behavior
- Implemented a polling-based sync engine for the MVP instead of relying on unofficial real-time mechanisms.
- Added conversation refresh across chats and channels, followed by message reconciliation into the local cache.
- Suppressed first-sync notifications so historical messages do not alert on initial load.
- Detect reaction changes by diffing the latest fetched reaction summary against the cached prior version.
- Added partial-failure handling so one failing upstream call does not wipe out otherwise usable data.
- Added failure counting and backoff calculation hooks for repeated sync problems.

### Terminal UI
- Built a Textual shell with:
  - auth/setup mode
  - conversation list
  - message history pane
  - composer
  - footer and status area
- Added keyboard actions for refresh, focus switching, auth start, reply mode, add reaction, remove reaction, cancel, and quit.
- Implemented optimistic local insertion of newly sent outbound messages before the next sync completes.
- Replaced passive message log rendering with an explicitly selectable message list so reply/react targets come from the highlighted message.
- Render reaction summaries inline in the message list.
- Added modal prompts for reaction input.

### Notifications and focus behavior
- Added notification dedupe backed by SQLite so repeated polling does not re-alert on the same event.
- Wired notifications to both new inbound messages and reaction-change events.
- Implemented best-effort focus tracking using Textual focus and blur events.
- Added explicit fallback policy when focus cannot be determined:
  - `notify_on_unknown`
  - `suppress_on_unknown`
- Added platform-specific notification dispatch for Windows, macOS, and Linux.

### Documentation and tests
- Expanded `README.md` with setup, scopes, OAuth flow, keyboard shortcuts, local state paths, notification behavior, and limitations.
- Added `.env.example` so required configuration is explicit.
- Added tests for normalization, store idempotency/dedupe, reaction diffing, and partial sync failure handling.
- Added a UI regression test covering repeated conversation list refreshes.
- Added app-level Textual smoke tests covering auth-mode startup and cached conversation rendering in main mode.
- Added a UI regression test proving reply mode targets the explicitly highlighted message rather than the most recently rendered one.

### Current validation state
- The repository structure and entry points are in place for local execution.
- Confirmed Python 3.12 is available locally via `.venv`.
- Updated test instructions to use `.\.venv\Scripts\python.exe -m pytest -p no:cacheprovider -q`, which works without requiring shell activation.
- Ran the full test suite successfully from the checked-in virtual environment.
- Live validation against a real Zoho Cliq tenant is still needed for exact payload shapes, final scope requirements, reply behavior, and notification behavior in the target terminal environment.

## Latest work log
- Started a small layout follow-up for the muted-conversation modal: after adding the in-dialog shortcut hint, the fixed `height: 10` dialog no longer leaves enough room for the action row in shorter terminals, so the unhide and cancel buttons are getting clipped below the visible box.
- Fixed the muted-conversation modal layout by switching the dialog from a fixed height to content-driven height so the hint, picker, and action row all remain visible together.
- Added a short-terminal UI regression to prove the muted modal still exposes the unhide and cancel buttons when the window height is constrained, then revalidated the focused UI suite with `43` passing tests.
- Followed up on a second muted-list modal bug report after the first keybinding fix: modal-open state still allowed background main-screen callbacks like `MessageSelected` and attachment-action refreshes to reach widgets that don't exist on the modal screen, so the real fix was to harden the shared main-screen interaction guard rather than only blocking a few shortcuts.
- Expanded the modal safety fix by routing focus actions, conversation/message selection handlers, and attachment-action refreshes through a shared `main_interaction_available` guard, then added UI regressions for `c`/`v`/`m` while the muted modal is open and for stray `MessageSelected` events during the modal.
- Revalidated the broader modal-safety fix with the focused UI suite and then the full regression suite, ending at `86` passing tests.
- Started a small UI follow-up on the muted-conversation picker: the direct `u` unhide shortcut exists, but the modal itself does not currently tell the operator that `u` or Enter will unhide the selected conversation.
- Updated the muted-conversation modal to show an explicit in-UI hint that `u` or Enter will unhide the selected conversation, and added a UI regression so that shortcut guidance stays visible.
- Followed up on a modal key-routing bug after the new muted-conversation picker landed: app-level main-mode shortcuts were still firing while the muted-list modal was on top, which let lowercase `m` try to focus the hidden composer and crash with `NoMatches`.
- Fixed the bug by disabling main-mode actions whenever a modal screen is active, and added a direct `u` shortcut inside the muted-conversation modal so the selected hidden conversation can be unmuted without leaving the picker.
- Added UI regression coverage for the exact muted-list `m` crash scenario and for the modal `u` unhide shortcut, then revalidated the focused UI suite with `40` passing tests.
- Started a Ralph-loop investigation on chat mute detection beyond the current channel-only path: the official docs document `POST /chats/{chat_id}/mute` and `/unmute`, but the official chat-list sample shape and the live `/chats`, `/chats/{chat_id}`, and `/chats/{chat_id}/members` reads I probed on this tenant still do not expose any mute-state field, so the next practical step is a persisted local mute override fallback for chats while preserving the existing official channel mute detection.
- Completed the chat mute follow-up by adding a persisted local mute registry for conversations, wiring it into the shared mute helper so locally muted chats are hidden and sync-suppressed just like officially muted channels, and adding an in-app muted-conversation picker so hidden chats can be unmuted and restored.
- Added regression coverage for local mute registry persistence, local chat sync suppression, local mute-driven UI hiding, and unhide flow, then revalidated the focused store/sync/UI suites with `59` passing tests.
- Updated the docs to distinguish the two paths clearly: channels are auto-detected from official `muted_interval` payloads today, while chats use the local fallback until Zoho exposes mute state on an official read surface.
- Started a Ralph-loop follow-up to the mute work: keep muted conversations cached for reversible local state, but hide them from the visible conversation list and fall back selection cleanly if the currently selected row becomes hidden.
- Completed the muted-conversation UI follow-up by filtering currently muted conversations out of the visible list while leaving them cached locally, and by falling back to the first visible conversation if the previously selected row becomes hidden after a refresh.
- Added UI regression coverage proving muted conversations stay out of the visible list and that selection/message rendering fall back cleanly to the first visible conversation, then revalidated the focused UI+sync suites before the full run.
- Started a Ralph-loop pass on the new mute-sync TODO: live payload inspection shows `muted_interval` on channel list items, while the sampled `/chats` payloads on this tenant currently do not expose any mute field, so the next safe change is to skip message-history fetches for any conversation whose cached raw payload marks it as actively muted and document the current chat-payload limitation if it remains absent.
- Completed `TODO.md` small fix 16 by teaching the sync engine to keep muted conversations in the list but skip `get_messages()` for any conversation whose cached list payload marks it as actively muted, including the far-future `muted_interval` values Zoho uses for effectively permanent channel mutes.
- Added sync regression coverage for active-vs-inactive mute intervals, confirmed the focused sync suite passes, and documented the current live API caveat that sampled `/chats` payloads on this tenant do not yet expose mute metadata even though channel list payloads do.
- Started a Ralph-loop follow-up for a live attachment-caption rendering bug: the cache already contains `[image.png]\nyes also to campuship` for Jane's message, so the remaining gap is in how the message list presents attachment-backed multiline rows in the terminal.
- Fixed the attachment-caption visibility gap by compacting attachment-backed multiline message bodies to a single visible list-row string, so entries like Jane's cached `[image.png]\nyes also to campuship` now render as `[image.png] yes also to campuship` in the message pane while keeping the underlying cached payload intact.
- Added a focused UI regression for the exact attachment-plus-caption list-body formatting and revalidated the UI suite plus the full regression suite, ending at `74` passing tests.
- Started a Ralph-loop pass on the new message-rendering small fixes: the message list still shows raw upstream timestamps instead of local display time, and attachment rows that carry both a file/image plus body text still lose the attachment label if they were normalized before the richer attachment rendering landed.
- Completed `TODO.md` small fixes 14 and 15 by moving message-row timestamps to local formatted time, replacing the selected-message status suffix with the formatted timestamp instead of a raw message id, and combining attachment labels with inline text for mixed file/image messages.
- Hardened cached attachment rendering again so attachment-backed rows now prefer payload-derived display text on read, which lets older cached messages regain their `[filename.ext]` label even when the stored `text` column still contains only the caption from a pre-fix normalization pass.
- Added regression coverage for local timestamp formatting, mixed attachment-plus-text normalization, stale cached attachment rows with text-only stored bodies, and the selected-message status text, then revalidated the focused normalization/store/UI suite with `50` passing tests.
- Started a Ralph-loop follow-up for a logout-command regression report: removing the direct logout binding also removed the `Log Out` entry from Textual's command surface, so the next fix is to restore the main-mode command visibility without disturbing the repaired message-focus/navigation flow.
- Restored `Log Out` as an explicit main-mode binding so Textual surfaces it in the footer/command panel again, while still keeping the auth-only actions hidden after login.
- Tightened the UI regression checks so main mode must expose `logout`, auth mode must still hide it, and footer recomposition after auth-mode transitions must show `Log Out` once the app is back in main mode.
- Revalidated the logout-command fix with the focused UI suite and then the full regression suite, ending at `68` passing tests.
- Completed `TODO.md` small fix 13 by centralizing `retry in {number}s` rendering through a lightweight countdown helper, wiring the status bar and channel-throttle notice to refresh once per second, and proving both surfaces now decrement live instead of staying frozen between polls.
- Revalidated the retry-countdown fix with focused UI/sync checks first and then the full suite, ending at `68` passing tests.
- Followed up on a message-pane navigation regression report after the attachment work: the `v` action still existed, but the app was too willing to leave focus in other widgets, which made message navigation feel broken in normal usage even though the binding remained in code.
- Fixed the interaction flow by returning focus to the message list after the initial conversation render, after explicit conversation selection, and after sending a message, so arrow-key navigation works again without requiring the user to recover focus manually.
- Added regression coverage for initial main-mode focus, the explicit `v` focus action, attachment-action coexistence, and conversation-selection focus handoff so future UI changes have to preserve message-list navigation.
- Revalidated the suite after the message-focus repair with `68` passing tests.
- Followed up on the logout command surface after re-checking the earlier footer-mode work: the app action itself was still correct, but the direct `l` binding meant logout was exposed as a keyboard shortcut rather than staying off the visible command strip.
- Removed the direct logout binding while keeping `action_logout()` intact, and updated the UI regression coverage so main-mode bindings and footer recomposition both prove `Log Out` no longer appears in the visible command surface.
- Revalidated the focused UI suite after the logout-shortcut cleanup with `25` passing tests before the final full-suite run.
- Followed up on `TODO.md` small fix 12 after live usage exposed two gaps: older cached file/image messages were still rendering as blank lines because their stored `text` column predated the attachment-label normalization, and attachment opening surfaced a raw 401 instead of telling the operator to re-auth with the new `ZohoCliq.Attachments.READ` scope.
- Fixed cached attachment rendering by deriving display text from the stored raw payload whenever an older message row still has blank text, so historical cached attachments now show `[filename.ext]` plus any saved comment without needing a full resync.
- Hardened the attachment-open failure path so `oauthtoken_scope_invalid` on `GET /files/{file_id}` now produces a direct "log out and authenticate again" status message that explicitly mentions `ZohoCliq.Attachments.READ`.
- Added regression coverage for stale cached attachment rows and the clearer re-auth guidance on attachment scope failures, then revalidated the full suite with `63` passing tests.
- Completed `TODO.md` small fix 12 by rendering file/image messages as attachment labels with optional comment text, adding an `Open Attachment` action in the message pane plus footer command, and downloading the selected file through Zoho's official `GET /files/{file_id}` API before opening it in the browser.
- Added attachment-focused regression coverage for file-message normalization, the `Attachments.READ` scope and file-download API route, and the UI path that reveals the open-attachment control and launches the selected attachment.
- Revalidated the suite after the attachment-rendering pass: focused normalization/API/UI checks passed first, then the remaining focused groups and the full suite passed.
- Completed `TODO.md` small fix 11 by adding panel-level loading indicators for conversation refreshes and message-history paging, so the left panel now shows a refresh banner during sync and the right panel shows a refresh/history-loading banner while data is being fetched.
- Added UI regression coverage for the new loading indicators and tightened message-selection stabilization so the previously selected message survives list rerenders triggered by loading-state updates.
- Revalidated the suite after the loading-indicator pass: focused UI/layout and data/store/sync groups passed before the final full-suite run.
- Completed `TODO.md` small fix 10 by adding top-of-history paging in the message pane: pressing further upward at the oldest loaded row now requests older chat history with the existing `before` cursor, prepends those messages into SQLite, and keeps the previously selected oldest row highlighted while the new page renders.
- Added UI regression coverage for older-history paging, including both the happy path where an older page is prepended and the exhausted-history path that stops re-fetching once Zoho returns no older rows.
- Revalidated the suite after the history-paging pass: focused UI checks passed first, then the remaining focused regression groups passed before the final full-suite run.
- Hardened the focus-detection path by treating `TEXTUAL_APP_FOCUS=0` as explicitly unfocused, adding a `ZOHO_CLIQ_FORCE_FOCUS_STATE` override for unreliable terminal hosts, and documenting the fallback caveats in `README.md`.
- Added regression coverage for explicit unfocused focus-state handling and the new focus-state override behavior.
- Revalidated the suite after the focus-detector pass: focused store/UI checks passed first, then the full suite passed with `45` tests.
- Red-phase tests for the focus item are proving two real gaps: `TEXTUAL_APP_FOCUS=0` is still ignored instead of being treated as explicitly unfocused, and there is no operator override yet for terminals where blur/focus events are unreliable.
- Started the Ralph loop for the focus/notification hardening item: the current detector already writes `TEXTUAL_APP_FOCUS=0` on blur, but it only recognizes the focused case and otherwise falls back to `unknown`, so unfocused notifications are less reliable than intended.
- Completed the automated-coverage expansion item by adding tests around notification dedupe/focus policy, channel outbound routing, and optimistic outbound reconciliation.
- Revalidated the suite after the coverage expansion: focused store/UI checks passed first, then the full suite passed with `43` tests.
- Started the Ralph loop for the remaining automated-coverage item: add more tests around sync notifications, channel routing, and outbound message reconciliation before moving on to the larger text-selection/forwarding features.
- Completed `TODO.md` small fixes 8 and 9 by making the footer command surface mode-aware: `Log Out` is now the main-mode auth command, while `Authenticate` and `Copy Auth URL` are hidden after successful login.
- Extended mention normalization to support the mapping-shaped `mentions` payload stored in real cached Zoho messages, which let the local database refresh rewrite older `{@user_id}` rows into readable `@Name` text as well.
- Added UI regression coverage for auth-vs-main footer commands and updated the compact auth-layout check to assert visible auth controls by DOM region instead of brittle screenshot text.
- Revalidated the suite after the footer/mention-shape pass: focused UI and normalization checks passed first, then the full suite passed with `39` tests.
- The first broader UI regression pass after the footer command-surface cleanup exposed a stale compact-layout assertion: that screenshot fixture boots auth mode, so it should verify auth landmarks rather than the main conversation/messages headers.
- Completed `TODO.md` small fix 7 by resolving known `mentions` payload entries during message normalization, so `{@user_id}` placeholders now render as readable `@Name` text instead of leaking raw IDs into the UI.
- Added normalization regression coverage for both mention replacement and the safe fallback case where unknown placeholders stay unchanged.
- Revalidated the suite after the mention-normalization change: focused data-contract tests passed first, then the full suite passed with `36` tests.
- Red-phase tests for `TODO.md` small fix 7 are now proving the exact normalization gap: message text is still stored verbatim from `content.text`, and the existing `mentions` array is not yet used to rewrite `{@user_id}` placeholders.
- Started the Ralph loop for `TODO.md` small fix 7: mentioned users currently render as raw `{@123456}` placeholders even though the live payloads already include a `mentions` array that can be resolved during message normalization.
- Hardened the channel-list sync path so repeated `/channels` throttles now create a channel-specific retry window, reuse cached channel conversations during backoff, and stop hammering the endpoint on every sync.
- Added sync regression coverage proving cached channels stay visible during channel-list throttling and that the sync engine skips `/channels` while the channel backoff window is still active.
- Revalidated the suite after the channel-backoff pass: focused sync/UI checks passed first, then the full suite passed with `34` tests.
- Red-phase tests for `TODO.md` small fix 6 are now proving the real missing behavior: throttled `/channels` failures still don’t create a retry window, and sync keeps calling the channel list endpoint even when a backoff marker is already present.
- Started the Ralph loop for `TODO.md` small fix 6: channels still are not appearing for this tenant, and live investigation confirms the current blocker is repeated `429 request_limit_exceeded` responses from `/channels`, so the next safe fix is to add channel-list backoff/caching behavior instead of hammering the endpoint every sync.
- Completed `TODO.md` small fix 4 by replacing free-form reaction entry with a curated shortcode picker and validation guard, so invalid reaction formats are rejected in the UI before the Zoho API call.
- Added UI regression coverage for the curated reaction picker options and for rejecting invalid reaction values before any API request is attempted.
- Revalidated the suite after the reaction-picker change: focused UI/layout checks passed first, then the full suite passed with `32` tests.
- Red-phase test run for `TODO.md` small fix 4 failed during collection as expected because the UI module still exposes only the free-form `PromptScreen` path and has no curated reaction-picker surface yet.
- Started the Ralph loop for `TODO.md` small fix 4: replace free-form reaction entry with a constrained shortcode picker so invalid reaction formats are blocked in the UI before they hit the Zoho API.
- Hardened part of the sync/UI flow by tracking local unread counts for newly synced inbound messages after the first sync, clearing unread state when a conversation is opened, and surfacing sync failure/backoff status in the main status line.
- Added regression coverage for local unread tracking, unread clearing on conversation view, and status text that includes retry backoff after sync errors.
- Revalidated the suite after the unread/backoff pass: focused sync and UI checks passed first, then the full suite passed with `30` tests.
- Rechecked the live reaction-verification item with the current saved token bundle and confirmed the tenant now has `ZohoCliq.messageactions.READ|CREATE|DELETE` scopes.
- Verified live chat reaction reads against the tenant and confirmed temporary reaction add/remove succeeds with Zoho shortcode payloads such as `:thumbsup:`; both raw Unicode attempts tried during probing returned `400 operation_failed`.
- Channel-side live reaction verification is still blocked for now because repeated `/channels` requests are returning `429 request_limit_exceeded`, and there are currently no cached channel conversations available locally to probe around that throttle.
- Completed TODO small fix 3: the main app now supports logout, which clears the saved refresh token from both `.env` and `tokens.json`, resets runtime auth state, and returns to the in-app setup screen with the saved client ID and client secret still available.
- Added logout regression coverage proving the app clears persisted session state and switches back to auth mode instead of silently reusing the previous account.
- Revalidated the suite after the logout change: focused UI/layout coverage passed first, then the full suite passed with `27` tests.
- Red-phase test run for TODO small fix 3 failed as expected: there is no `action_logout()` yet, so the new logout test currently proves the missing session-clearing behavior before implementation.
- Started the Ralph loop for `TODO.md` small fix 3: add a proper logout path that clears the current account session and returns the app to the in-app credential/login screen.
- Completed TODO small fix 2: the auth screen now includes client ID and client secret inputs plus a `Save Credentials` action that persists them locally, refreshes the in-memory config, and immediately regenerates the consent URL without restarting the app.
- Added auth-screen regression coverage proving credentials can be saved in-app and that the save/start/copy actions still stay visible in a short terminal window.
- Revalidated the suite after the in-app credential-entry change: focused UI/layout coverage passed first, then the full suite passed with `26` tests.
- Red-phase test run for TODO small fix 2 failed as expected: the auth screen currently has no `client_id_input`, `client_secret_input`, or `save_auth_config` controls yet, so the new in-app credential-entry tests are correctly proving the missing behavior before implementation.
- Started the Ralph loop for `TODO.md` small fix 2: add a way to set the Zoho client ID and client secret from the in-app auth screen instead of requiring manual `.env` edits.
- Fixed TODO small fix 1: channels now remain visible when one conversation history fetch fails, because `SyncEngine.sync_once()` no longer aborts the rest of the conversation loop on the first per-conversation error.
- Channel visibility regression reproduced in tests: a single message-history failure inside `SyncEngine.sync_once()` currently aborts the remaining conversation loop, which keeps later channel conversations from ever being stored or shown.
- Started the Ralph loop for `TODO.md` small fix 1: channels are not showing in the app even though the UI is designed to render mixed conversation kinds.
- Updated the auth screen so `Start OAuth`, `Copy URL`, and `Retry Load` sit inline with `Consent URL`, removed the redundant `Open URL` action, and made the auth panel scrollable for shorter terminal windows.
- Started a layout/accessibility pass on the auth screen to move the consent actions inline with the URL label and keep them reachable in shorter terminal windows.
- Fixed auth-screen consent-link usability by adding explicit `Copy URL` and `Open URL` actions plus a `y` shortcut for clipboard copy.
- Started a focused auth-screen usability fix because the consent URL in the setup view is rendered in a non-selectable `Static`, so users cannot reliably copy or open it manually.
- Added a small `live_probe` helper plus contract tests for the documented reaction scope and payload shape.
- Verified live chat, channel, and message-history payload shapes against the configured tenant and saved the report to `.tmp/live_probe_report.json`.
- Confirmed the currently saved token only has `Chats.READ`, `Channels.READ`, `Messages.READ`, and `Webhooks.CREATE`.
- Confirmed live reaction reads fail with `oauthtoken_scope_invalid`, which matches the official requirement for `ZohoCliq.messageactions.READ`.
- Updated the default scope set and client reaction request payloads to match the official reaction API contract (`emoji_code` body and non-path DELETE route).
- Initial scope-verification test pass failed during collection because the new `cliq_terminal.api.live_probe` helper has not been added yet; implementing the probe utility and verified reaction contract fixes next.
- Chosen Ralph loop Plan C for the scope-verification item: add a small tested live-probe utility, validate against the configured tenant, and update docs/devlog from confirmed results before making any runtime behavior changes.
- Started the Ralph loop for the first unchecked item: verifying OAuth scopes and live Zoho payload shapes against a real tenant.
- Added the Ralph loop workflow to `AGENTS.md` so the repo instructions match the current execution process.
- Fixed a Textual `DuplicateIds` runtime crash caused by reusing deterministic `ListItem` IDs during conversation list refresh.
- Changed conversation list refreshes to coalesce pending updates across a post-refresh boundary so Textual can finish removals before remounting rows.
- Added a regression test to prove repeated conversation refreshes do not duplicate rows or raise DOM ID errors.
- Added app-level startup smoke coverage for auth mode and main-mode cached rendering.
- Replaced the message pane with an explicitly selectable list and added a `v` shortcut to focus it.
- Wired message highlight events into reply targeting so replies and reactions operate on the selected message instead of the last rendered one.
- Revalidated the suite after the latest UI changes: `17` tests passing.
- Started a Ralph-loop follow-up for a live attachment-row rendering regression after a screenshot showed `Open Attachment` still present while the `[filename.ext]` prefix itself disappeared from the message pane.
- Fixed the root cause by disabling Textual markup parsing on message-row `Label` widgets, so literal attachment labels like `[image.png]` now render as text instead of being swallowed as markup tags.
- Added a focused UI regression that asserts attachment-backed message labels render with `markup=False`, then revalidated `tests/test_ui.py`, the normalization/store support checks, and the full suite, ending at `82` passing tests.
- Started a Ralph-loop follow-up for a second muted-list modal crash report after live tracebacks showed background main-screen callbacks still trying to touch `#composer`, `#attachment_actions`, and the loading indicators while a modal screen was active.
- Compared the two main approaches before changing code: Plan A was to block more modal-time actions and events at the app boundary, Plan B was to make shared main-screen widget lookups resilient when the main screen is hidden under a modal, and the adopted Plan C combined both so foreground modal safety does not depend on every individual callback remembering to special-case modals.
- Completed the modal-safety follow-up by routing main-screen widget access through a helper that resolves the underlying main screen only when a modal is on top, then fixing the new helper to use explicit `is not None` checks so empty Textual widgets are not mistaken for missing widgets during normal rendering and focus flow.
- Added UI regression coverage for the exact crash family: modal-time `c`/`v`/`m` shortcuts, stray `MessageSelected` events, loading-indicator updates, and sync-result application while the muted-conversation modal is open.
- Revalidated the fix with the focused UI suite and then the full regression suite, ending at `89` passing tests.
