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
10. Add the ability to enter select mode (i.e., moving around, highlighting with shift, jumping whole words when control is held -- just the standard behaviour in a conventional text editor like Notepad). When in select mode, ctrl+c and ctrl+v should work for copy and pasting.
1.  Shift + arrow keys should select multiple messages. Add the option to forward messages when selected.

## Breaking changes

These are major features that may need re-design and major refactoring. Proceed with the utmost caution and make sure to plan thoroughly and test frequently.

### List of breaking changes
(list currently empty)
