# API User Status Update Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add a status-update command that enables/disables accounts from exact usernames or a CSV, continues per-account failures, and records outcomes incrementally.

**Architecture:** One new CLI module reuses shared authentication and CSV/path validation without changing existing commands. Validate the whole input before authentication, encode usernames only when constructing URLs, and flush a CSV result after each sequential PATCH.

**Tech Stack:** Python 3.9+, standard library `argparse`, `csv`, `urllib`, `unittest`, and existing helpers.

**Spec:** `docs/superpowers/specs/2026-12-22-user-status-update-design.md`

## Global Constraints

- Work in this session on main. Preserve the user's `.gitignore` and unrelated files.
- Use Python 3.9+ and the standard library; preserve existing commands' behavior.
- Use simulated HTTP responses only; do not issue live PATCH requests during development or verification.
- Preserve original usernames exactly in input order, including spaces and duplicates. Encode only the request URL path value.
- Reuse shared authentication options; HTTPS only, no redirects, 30-second timeout, no automatic retries or refreshes.
- Require status E or D; report `success`, `failure`, or `unknown` without exposing credentials, tokens, or response bodies.
- Results header: `username,status,result,httpStatus,message`; UTF-8 comma-separated, flushed after each result.

## Review Focus

- URL placeholders must occur exactly once in the path, never in the hostname/query; reserved username characters must not change routing.
- Validate all input rows and report aliases before any PATCH, including credentials aliases and late malformed usernames.
- Preserve duplicate rows, leading/trailing spaces, literal percent signs, and Unicode without double-decoding.
- A transport error may follow a server-side change; label unknown, continue, and do not retry.
- Report failures must stop later mutations and explain that the latest operation may have no saved result.

### Task 1: Implement and document status updates

**Files:**
- Create: `update_user_status.py`
- Create: `tests/test_update_user_status.py`
- Modify: `README.md`
- Modify: `docs/script-reference.md`
- Reuse unchanged: `catalog_auth.py`, `panda_user_io.py`

**Interfaces:**
- `load_usernames(usernames, input_file, delimiter) -> list`: read exactly one CLI/CSV source, validate all names, preserve originals and duplicates.
- `validate_url_template(template: str) -> str`: require one `{username}` in the path and a valid HTTPS endpoint, rejecting other placeholders.
- `status_url(template: str, username: str) -> str`: substitute the UTF-8, percent-encoded username as one path segment.
- `patch_status(opener, url: str, token: str, status: str) -> dict`: perform one PATCH; return `result`, `httpStatus`, and `message`; classify errors without response-body logging.
- `main(argv=None) -> int`: parse options, validate, authenticate once, open and flush the report before PATCH, process sequentially, write progress/summary, and return 0/1/2 as specified.

- [x] **Step 1: Add failing input and URL tests.**

  Use temporary synthetic files and mocks consistent with `tests/test_export_users.py`.
  Tests must pin these assertions:
  - `load_usernames([' vendor name ', 'vendor name', ' vendor name '], None, '\t')` returns the identical list.
  - UTF-8 BOM CSV with reordered `email,username` headers selects only `username`; default tabs and explicit comma/semicolon inputs work.
  - Missing/duplicate/blank headers, inconsistent fields, an empty name, controls, invalid Unicode, or a bad late row raise before login/PATCH.
  - URL `https://real.test/api/users/{username}/status?source=batch` retains its query; username ` a/b%?#é ` becomes one encoded segment with spaces intact after one decode.
  - Missing/repeated/non-path placeholders, other brace placeholders, HTTP URLs, fragments, credentials, and whitespace in endpoint templates fail validation.
  - CLI enforces one input source, E/D normalization, and valid shared authentication arguments.

  Run: `PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -p 'test_update_user_status.py' -v`
  Expected initially: failure because the module/interfaces do not exist.

- [x] **Step 2: Implement input, URL, and CLI validation to satisfy those tests.**

  Default URL is `https://app.acme.com.mx/apiQA/v1/users/{username}/status`.
  Add `--status`, repeatable `--username` mutually exclusive with `--input-file`,
  `--delimiter` default tab, `--url`, and `--output` default `status-update-results.csv`.
  Reuse shared auth arguments. Explicit URL overrides the domain only for PATCH.
  Reject controls using Unicode control categories and reject unencodable text;
  do not strip even whitespace-only usernames. Do not decode literal `%` escapes.
  Run the targeted command above; expected: input/URL tests pass.

- [x] **Step 3: Add failing PATCH, reporting, and integration tests.**

  Pin both `{"status": "D"}` and `{"status": "E"}`, PATCH method, bearer/content-type headers, timeout 30, and redirect rejection.
  Assert a credentials run logs in once through `catalog_auth`; token mode and header-only CSV skip login as appropriate.
  Simulate 200, 202, and 204 with empty/non-JSON bodies; all are HTTP success without body parsing.
  Simulate 404, 401, 403, redirect rejection, timeout/URLError/HTTPException, then a later success; every input occurrence is attempted once, HTTP errors fail, transport errors are unknown, and no retry occurs.
  Inspect the report during the next mocked request to prove each previous row was flushed and usernames remained exact; check both input modes and duplicate ordering.
  Assert input/credentials symlink/hardlink aliases and invalid output paths prevent PATCH; login failure preserves an existing report.
  Force opening, header writing, result writing, and flushing failures; no later PATCH occurs. Mid-batch failures identify incomplete reporting.
  Assert summaries and exit codes: all success/empty 0, any failure/unknown/operational issue 1, invalid arguments 2; no secrets or response bodies printed.

  Run the targeted command above before implementing each behavior; expected: the new assertions fail for missing behavior, then pass after the next step.

- [x] **Step 4: Implement sequential PATCH and incremental CSV reporting.**

  Validate/create report parent and check aliases before login. Authenticate before truncating an existing report; then write/flush its header before mutations. Use the shared nonredirecting opener and a single JSON status body for the batch. Classify any 2xx as HTTP success, non-2xx as failure, transport errors without a reliable response as unknown. Continue per-account failures; stop report I/O failures with an explicit incomplete-results message. Never retry or fetch account state.
  Run the targeted test command; expected: all new tests pass.

- [x] **Step 5: Document and verify the complete feature.**

  Add the command to the README and reference with individual/CSV examples, custom `{username}` URL example, exact username handling, shared auth, E/D operation, delimiter/output defaults, report fields, partial/unknown outcomes, duplicate behavior, and exit codes. State this command changes application accounts; existing converters only generate files.
  Run `PYTHONDONTWRITEBYTECODE=1 python3 update_user_status.py --help` and check documented options.
  Run `PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -v`; expected: full suite passes without live network access.
  Check documentation links, Bash example syntax, and `git diff --check` scoped to changed files; expected: no failures.
  Obtain the executing-plans skill's single final independent review and resolve substantive findings with focused regression tests before reporting completion.
  Keep work reviewable on main; do not stage unrelated files or invent Git author configuration.
