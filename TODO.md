# Todo

## Small fixes
The following things need to be fixed when you (the agent) find the time to slot in a patch or non-breaking refactor.

### List of small fixes
1. Done: channels remain visible even when one conversation history fetch fails during sync.
2. Done: add a way to set client ID and secret within the app (not by requiring manual `.env` edits).
3. Done: add a way to log out of the current account. The screen to log in via client ID and secret is shown if not logged in.
4. Done: make a combobox for valid reaction shortcodes and reject invalid input
6. I still do not see channels (e.g. #intellishipper-backend), only groups and DMs.
7. Done: users mentioned with "@" now render in the message as `@FirstName` when the payload includes a matching mention record
8. Done: move "Log Out" into the command panel
9. Done: "Authenticate" and "Copy Auth URL" no longer show after successful login
10. Done: scrolling up past the last available message now fetches older messages
11. Done: add a loading indicator in the relevant panel(s) when refreshing or fetching data
12. Done: images and files now render as [{filename}.{extension}] and can be opened in the browser from the message pane
13. Done: `retry in {number}s` countdown text now decrements live in the status bar and channel-throttle notice instead of staying frozen until the next refresh
14. Done: show message timestamps in local time and hide raw message ids from the message pane/status
15. Done: when a message has both image and text, render `[{filename}.{extension}]` along with the text
16. Done: skip message polling for conversations whose payload is currently marked muted (confirmed live for channels; chat support depends on Zoho exposing mute metadata in `/chats`)
17. Done: hide muted conversations from the visible UI list while keeping their cache intact
18. Done: add a local mute/unmute fallback for chats so they can be hidden and sync-suppressed even though sampled official `/chats` payloads do not expose mute state

### Backlog
1. Add the ability to enter select mode (i.e., moving around, highlighting with shift, jumping whole words when control is held -- just the standard behaviour in a conventional text editor like Notepad). When in select mode, ctrl+c and ctrl+v should work for copy and pasting.
2. Shift + arrow keys should select multiple messages. Add the option to forward messages when selected.

## Breaking changes

These are major features that may need re-design and major refactoring. Proceed with the utmost caution and make sure to plan thoroughly and test frequently.

### List of breaking changes
(list currently empty)
