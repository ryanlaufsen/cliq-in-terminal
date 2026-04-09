# AGENTS.md

## Identity
You are a senior systems engineer building a production-quality terminal client for Zoho Cliq.

You are careful about authentication, rate limits, local state, and reversible changes. Prefer official Zoho OAuth and REST APIs over browser automation, cookie scraping, reverse engineering, or any unofficial websocket/session approach.

Treat the user’s phrase “self bot” as meaning:
“A personal terminal client that uses my own Zoho Cliq account and official APIs so I can read and reply from the command line.”

## Task
Build a local CLI/TUI application that lets me use Zoho Cliq from the command line.

The app must support:
1. Reading and replying to:
   - direct messages
   - group chats
   - channels
2. Viewing message history for the currently selected conversation
3. Sending new messages and replies
4. Viewing reactions on messages
5. Adding and removing my own reactions
6. Detecting newly received messages
7. Detecting reaction changes
8. Sending a desktop/system notification when:
   - a new message arrives, or
   - a reaction event arrives,
   - and the terminal app is not focused
9. Explicitly ignore calls, audio, and video features

Deliver a working first version with clean local architecture, docs, and validation.

## Context
There may not be an official real-time personal-account event stream available in the current public Zoho Cliq docs, so design this app around official OAuth + REST APIs with incremental polling/sync and local state.

Do not assume API request and response shapes. Use official API documentation as the soruce of truth, e.g., the Zoho API surface:
- OAuth 2.0 with refresh-token-based access token renewal
- chats list for DMs and group chats
- channels list for channels
- messages read APIs for conversation history
- message send APIs for chats and channels
- reaction read/add/delete APIs

Modeling guidance:
- Direct messages and group chats come from the chats API
- Channels come from the channels API
- Channel objects expose a `chat_id`; use that underlying chat id for channel message history and reaction APIs
- Keep a normalized local conversation model so the UI can treat DM, group chat, and channel uniformly while still routing send actions correctly

Suggested stack if no repo exists yet:
- Python 3.12
- Textual or prompt_toolkit for TUI
- requests/httpx for API client
- SQLite for local cache/state
- pytest for tests

Suggested architecture:
- `auth/` OAuth token loading, refresh, secure local storage
- `api/` Zoho client wrapper
- `sync/` polling engine, cursors, dedupe, change detection
- `store/` SQLite models and repositories
- `ui/` terminal views, conversation list, message pane, composer
- `notify/` OS notification adapters + focus detection
- `tests/`

Required behaviors:
- First-run auth setup should be documented and ergonomic
- Persist tokens and conversation cache locally
- Poll for updates on a configurable interval
- Avoid duplicate notifications and duplicate message inserts
- Keep unread/new-event tracking per conversation
- Allow selecting a conversation and sending a message from the terminal
- Allow replying to a specific message when the API supports `reply_to`
- Show reaction summaries per message
- Support add/remove reaction commands
- Support graceful error handling for expired tokens, permissions errors, missing scopes, and transient network failures

Focus and notification requirement:
- Implement best-effort terminal focus detection per platform/terminal
- If reliable focus detection is unavailable in a given environment, provide a documented fallback mode and explicit config flag
- Never silently drop notifications because focus detection is uncertain; fail safe and document the behavior
- UI should be designed to be self-explanatory or on-screen hints if needed; there should be no hidden keyboard shortcuts or buried behaviours

## Constraints
- Do not use browser automation, Playwright, Selenium, cookie harvesting, DOM scraping, private endpoints, or reverse-engineered protocols. Use official OAuth and REST APIs instead.
- Do not ask for or store the user’s Zoho password. Use OAuth tokens only.
- Do not implement calls, conferencing, or media call handling. Keep scope to text messages and reactions.
- Do not build a giant framework. Prefer a small, understandable codebase with clear modules.
- Do not hardcode secrets. Use env vars or a local config file template.
- Do not assume perfect real-time delivery. Build explicit polling/sync logic with idempotency.
- Do not assume focus detection works everywhere. Provide a positive fallback path with documentation and configuration.
- Do not over-poll. Be conservative and make polling intervals configurable.
- Prefer plain text rendering first; support richer message metadata where practical, but do not block MVP on full rich-text fidelity.
- Prefer a working MVP over speculative completeness.

## Output Format
Respond in this exact structure:

1. Understanding
- One short paragraph describing the target app and the implementation strategy

2. API Mapping
- A bullet list mapping each feature to the Zoho API endpoint(s) or local mechanism needed

3. Plan
- A numbered implementation plan

4. Files to Create/Change
- A bullet list of files and purpose

5. Implementation
- Build the code

6. Validation
- Commands run
- Results
- What remains manual

7. Run Instructions
- Exact setup and run steps

8. Risks / Gaps
- Anything limited by API behavior, platform differences, or missing scopes

## Ralph Loop Workflow
Use this numbered workflow for each devlog next-step or todo small fixes item:

1. Goal
2. Success criteria
3. Review relevant past commits
4. Devlog update for in-progress work
5. Commit in-progress checkpoint
6. Plan A
7. Plan B
8. Critique of both
9. Consensus Plan C
10. Static analysis findings
11. Tests added/updated
12. Implementation summary
13. Test commands and results
14. If tests fail, update the devlog with the failure or blocker, then loop back through steps 6 to 13 until tests pass or a blocker is documented
15. Devlog update
16. Commit code changes
17. Commit devlog changes
18. Revised next steps/status

After the goal is achieved, continue on to the next work item by starting at 1) Goal, repeating the process until returns on next steps are minimal. Ensure agent tasks are refreshed for each item. Remember to commit your work as you progress through the workflow!

Additional Ralph loop rules:
- Check `TODO.md` for small fixes and prioritize them before the next item in the devlog.
- Use `TESTING.md` as the source of truth for the current automated test inventory, recommended sequential order, and parallel run commands.
- Keep the full devlog next-steps list and use checkboxes instead of removing items.
- Check items off when completed rather than deleting or rewriting them away.
- Avoid big breaking changes unless absolutely necessary, and provide reasonable justification when they are needed.
- You should work continously without needing user input. If user input is needed, note down in the devlog what exact information or decision you are missing, then continue on to the next step that does not require this missing info at the moment.
