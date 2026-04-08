# CONTEXT.md

## Product Goal
I want a command-line Zoho Cliq client for my own account.

## Must-Have Features
- See DMs
- See group chats
- See channels
- Open a conversation and read recent history
- Reply from terminal
- Send new messages
- View reactions
- Add and remove reactions
- Receive a system notification for new messages or reaction changes when the terminal window is not focused
- No call handling

## UX Expectations
- Fast keyboard-driven workflow
- Conversation list on one side, messages on the other, input box/composer
- Command shortcuts for:
  - refresh/sync
  - switch conversation
  - reply to selected message
  - react to selected message
  - mark/read state refresh
- Clean status area for sync state, auth errors, and rate-limit/backoff info

## Data / State Expectations
- Persist:
  - tokens
  - known conversations
  - cached messages
  - last-seen timestamps / cursors
  - notification dedupe state
  - reaction snapshots or hashes for change detection
- On startup, resume from local cache and then sync

## Sync Requirements
- Support polling-based updates
- New message detection should not duplicate existing messages
- Reaction change detection should compare against local state and notify only on actual change
- Keep the polling interval configurable
- Add backoff on repeated failures

## Notification Requirements
- Notify on:
  - new inbound message
  - new reaction affecting a visible cached message
- Suppress notifications when the terminal app is focused
- If focus state is unknown, use a documented fallback strategy instead of silently doing nothing

## Auth Requirements
- Use OAuth only
- Support refresh-token-based renewal
- Make scopes and setup steps explicit in README
- Store secrets locally in a sane developer-friendly way

## Quality Bar
- Clean architecture
- Typed code where practical
- Tests for normalization, dedupe, sync logic, and reaction diffing
- README with setup, scopes, env vars, and known limitations

## Constraints
- No browser automation
- No reverse engineering
- No password login
- No calls
- No giant refactor if a repo already exists
- No hidden magic; make configuration explicit
