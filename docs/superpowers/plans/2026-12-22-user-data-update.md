# API User Data Update Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Update explicitly selected firstname/lastname/email CSV values through PUT, skipping an entire account when any selected value is blank, and record every outcome.

**Architecture:** Add one CSV-driven command using shared authentication and CSV/path helpers. Import the status command's tested URL validation, username URL construction, and nonredirecting handler without changing that command. Validate all rows before authentication, then process sequentially and flush each result.

**Tech Stack:** Python 3.9+, standard library, existing shared modules, unittest with simulated HTTP.

**Spec:** `docs/superpowers/specs/2026-12-22-user-data-update-design.md`

## Global Constraints

- Work inline on main. Preserve the user's `.gitignore` and unrelated edits.
- Do not change existing commands' behavior or add dependencies outside the standard library.
- Do not call the live API during implementation or verification.
- Allow only `firstname`, `lastname`, and `email`; send only selected fields from each input row.
- Preserve nonblank values and usernames exactly; encode usernames only for URL transport.
- Any empty/whitespace-only selected value skips the entire account without PUT.
- Continue account failures and unknown outcomes. No retries or token refresh; HTTPS only, no redirects, timeout 30 seconds.
- Report `username,fields,result,httpStatus,message` as UTF-8 comma-separated CSV, flushing every result.
- Exit 0 for no incomplete rows, 1 for skips/failures/unknowns/operational errors, 2 for invalid arguments.

## Review Focus

- Multiple selected fields must be sent together; a single blank prevents sending even the other nonblank selected values.
- All selected headers and rows must be validated before any mutation; unused field data must not enter the JSON body.
- Preserve spaces, Unicode, percent signs, duplicates, and order through input, request construction, and reporting.
- Header-only and all-skipped inputs produce reports without login or network calls.
- Report failures stop later mutations and retain prior flushed rows; never misclassify transport parsing errors as report failures.

### Task 1: Implement and document CSV-driven user-data updates

**Files:**
- Create: `update_user_data.py`
- Create: `tests/test_update_user_data.py`
- Modify: `README.md`, `docs/script-reference.md`
- Reuse unchanged: `catalog_auth.py`, `panda_user_io.py`, and `update_user_status.py`.

**Interfaces:**
- `load_updates(path: Path, fields: list, delimiter: str) -> list`: return validated rows containing original username, selected `values` dict, and `empty_fields` list. Whitespace-only values are empty before control validation; otherwise selected controls are invalid. Missing headers and malformed rows fail globally.
- `put_user_data(opener, url: str, token: str, values: dict) -> dict`: issue one PUT with exactly `values`; return result/httpStatus/message using status updater outcome semantics, including transport ValueError as unknown.
- `main(argv=None) -> int`: parse selected fields and source, validate everything, authenticate only if eligible rows exist, then report skips or sequential PUT outcomes and totals.

- [x] **Step 1: Write failing input, field-selection, and skip tests.**

  Add tests with synthetic temporary CSVs and mocked authentication/transport.
  Assert exact required headers `username` plus selected fields, support BOM/reordered/extra columns and tab/comma/semicolon delimiters, reject malformed CSV and invalid usernames before login.
  Assert selected nonblank strings retain whitespace and Unicode and unselected fields are ignored, even when their values are blank or contain controls.
  Assert `--field` is required/repeatable, accepts only the three exact allowed names, and duplicate selections collapse in first-selection order.
  Assert selecting firstname and email with one empty value marks the whole row skipped; empty and whitespace-only selected fields include spaces, tabs, and newlines. Nonblank control-containing values and invalid Unicode fail globally, even in a late row.
  Test header-only/all-skipped inputs generate headers/skips and zero attempts without login; skips return 1 and empty input returns 0.

  Run: `PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -p 'test_update_user_data.py' -v`
  Expected initially: failure because the new module is absent.

- [x] **Step 2: Implement input preparation and report-only skip handling.**

  Add required `--input-file`, repeatable required `--field`, `--delimiter` default tab, `--output` default `user-data-results.csv`, shared auth arguments, and `--url` template default `https://app.acme.com.mx/apiQA/v1/users/{username}`. Reuse the status command's `validate_url_template`, `status_url`, and `StatusNoRedirect` internally; do not modify them.
  Validate all rows and output aliases, including credentials symlinks/hardlinks, before authentication or report overwrite. Prepare selected values without trimming; classify blank selected cells for skipping. Keep the report format and exit status from the spec.
  Run the targeted test command; expected: input/skip tests pass.

- [x] **Step 3: Write failing PUT, continuation, and report tests.**

  Assert exact PUT JSON for firstname alone, email alone, lastname alone, and combinations; username, status, and all unselected CSV columns are absent. Use nonblank Unicode and boundary spaces.
  Assert one PUT per eligible row in original order, including repeated usernames with distinct values; a skipped row gets no PUT and no partial payload. Fields report is comma-joined in selection order and report CSV does not include new personal values.
  Verify shared login once, bearer/JSON headers, 30-second timeout, domain/auth URL/data URL overrides, raw-token mode, exact username URL encoding, and malformed percent-template rejection before requests.
  Simulate empty/non-JSON 200/202/204, 401/403/404/500, malformed redirects with Location parsing, timeout/URLError/HTTPException/ValueError, and a later success; classify and continue without retry or response-body logging.
  Inspect the report during the next mocked request to prove header and prior result flushes, including skips. Test report alias rejection, login failure preserving old report, output parent creation, overwritten reports, and open/header/result write/flush failures stopping subsequent mutations. Interrupted runs retain prior results.
  Assert final input/skipped/attempted/success/failure/unknown counters and exit codes; header-only and all-skipped batches make no login/network call; no credentials, response bodies, or new field values appear in logs/report.

  Run the targeted test command before implementing the new behavior; expected: newly added tests fail.

- [x] **Step 4: Implement sequential PUT and complete outcome reporting.**

  Authenticate once after validation and before truncating the report, only when eligible rows exist. Open/flush the report before mutations. Write/flush skipped and attempted results as input rows are processed. HTTP 2xx is success; other HTTP codes are failure; transport/parsing errors are unknown. Keep HTTP bodies unread. Stop report failures with a clear incomplete-results message; do not retry account operations.
  Run targeted tests; expected: all pass.

- [x] **Step 5: Document and verify the complete command.**

  Document shared authentication, required CSV columns and field whitelist, repeatable field examples, blank-account skips, exact values and username encoding, incremental report fields, summaries, and exit codes. State PUT applies the selected-field API operation and affects live application records. Mention that deployment includes the unchanged status module as a local helper dependency.
  Run `PYTHONDONTWRITEBYTECODE=1 python3 update_user_data.py --help`; compare every option with documentation.
  Run `PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -v`; expected: all existing and new tests pass without live network access.
  Check local documentation links, Bash syntax without executing examples, and whitespace diff scoped to changed files.
  Obtain one independent final review; fix substantive findings with failing regression tests followed by green tests and the full suite. Keep changes reviewable on main without staging unrelated edits.
