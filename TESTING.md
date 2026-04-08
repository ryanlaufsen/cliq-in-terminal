# Testing

This project currently uses `pytest` for all automated checks.

Run tests from the repo root:

```powershell
cd d:\Projects\cliq-in-terminal
```

Use the checked-in virtual environment so the commands do not depend on shell activation:

```powershell
.\.venv\Scripts\python.exe -m pytest -q
```

## Test Inventory

### `tests/test_normalization.py`
- Verifies API payload normalization for:
  - DM chat objects
  - channel objects that expose `chat_id`
  - legacy channel id fields
  - message text and embedded reaction parsing

### `tests/test_store.py`
- Verifies SQLite-backed local state behavior for:
  - idempotent message upserts
  - notification dedupe keys
  - conversation updates across repeated upserts

### `tests/test_sync.py`
- Verifies sync-layer logic for:
  - reaction diff formatting
  - partial upstream failure handling while preserving usable results

### `tests/test_api_client.py`
- Verifies API client contract assumptions for:
  - default OAuth scopes
  - reaction add request payload shape
  - reaction delete request payload shape

### `tests/test_live_probe.py`
- Verifies the live probe helper that summarizes payload shapes without storing full raw data.

### `tests/test_ui_theme.py`
- Verifies theme persistence behavior for:
  - saving the selected theme to local state
  - restoring the saved theme on startup

### `tests/test_ui.py`
- Verifies interactive Textual behavior for:
  - repeated conversation list refreshes
  - auth-mode startup
  - auth-screen consent URL copy action
  - cached conversation rendering
  - explicit message selection for reply targeting

### `tests/test_ui_layout.py`
- Verifies a compact headless screenshot still contains key UI text for the split conversation/message layout.

## Recommended Sequential Order

This order starts with the fastest and least stateful tests, then moves into UI coverage:

1. API/data contract tests
2. Store and sync tests
3. Theme and UI behavior tests
4. Layout screenshot test
5. Full suite

### Sequential commands

1. API/data contract tests

```powershell
.\.venv\Scripts\python.exe -m pytest tests\test_normalization.py tests\test_api_client.py tests\test_live_probe.py -q
```

2. Store and sync tests

```powershell
.\.venv\Scripts\python.exe -m pytest tests\test_store.py tests\test_sync.py -q
```

3. Theme and UI behavior tests

```powershell
.\.venv\Scripts\python.exe -m pytest tests\test_ui_theme.py tests\test_ui.py -q
```

4. Layout screenshot test

```powershell
.\.venv\Scripts\python.exe -m pytest tests\test_ui_layout.py -q
```

5. Full suite regression

```powershell
.\.venv\Scripts\python.exe -m pytest -q
```

## Parallel Options

There is no xdist dependency in the repo today, so the safest built-in parallel option is separate PowerShell jobs.

### Parallel option A: three broad jobs

```powershell
$job1 = Start-Job -ScriptBlock { Set-Location 'd:\Projects\cliq-in-terminal'; .\.venv\Scripts\python.exe -m pytest tests\test_normalization.py tests\test_api_client.py tests\test_live_probe.py tests\test_store.py tests\test_sync.py -q }
$job2 = Start-Job -ScriptBlock { Set-Location 'd:\Projects\cliq-in-terminal'; .\.venv\Scripts\python.exe -m pytest tests\test_ui_theme.py tests\test_ui.py -q }
$job3 = Start-Job -ScriptBlock { Set-Location 'd:\Projects\cliq-in-terminal'; .\.venv\Scripts\python.exe -m pytest tests\test_ui_layout.py -q }
Wait-Job $job1, $job2, $job3
Receive-Job $job1, $job2, $job3
```

### Parallel option B: one job per file

```powershell
$files = @(
  'tests\test_normalization.py',
  'tests\test_store.py',
  'tests\test_sync.py',
  'tests\test_api_client.py',
  'tests\test_live_probe.py',
  'tests\test_ui_theme.py',
  'tests\test_ui.py',
  'tests\test_ui_layout.py'
)
$jobs = foreach ($file in $files) {
  Start-Job -ScriptBlock {
    param($path)
    Set-Location 'd:\Projects\cliq-in-terminal'
    .\.venv\Scripts\python.exe -m pytest $path -q
  } -ArgumentList $file
}
Wait-Job $jobs
Receive-Job $jobs
```

## Notes

- `tests/test_ui.py` and `tests/test_ui_layout.py` both exercise Textual UI behavior in separate processes and are fine to run in parallel as separate PowerShell jobs.
- The layout test is intentionally narrow. If it fails after a UI change, inspect whether the layout actually regressed or whether the assertion needs to be updated to match the new intended UI.
- The live probe helper is unit-tested. Actual live API probing is not part of the default test suite because it depends on local Zoho credentials and network access.
- When changing auth, API payload handling, or UI layout, prefer running the relevant focused group first and the full suite last.
