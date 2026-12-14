# Catalog Authentication Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [x]`) syntax for tracking.

**Goal:** Let both exporters authenticate using an explicit JSON credentials file for manual and cron runs.

**Architecture:** Add a shared authentication helper using urllib, keeping existing export functions and report behavior. Both CLIs choose between a credentials file and an existing raw token, then pass the resolved token to their existing fetch functions.

**Tech Stack:** Python 3.9+ standard library, unittest and unittest.mock.

**Spec:** `docs/superpowers/specs/2026-12-14-catalog-authentication-design.md`

## Global Constraints

- No new dependencies, interactive prompts, automatic retries, token persistence, or scheduled jobs.
- HTTPS only, no redirects, 30-second request timeout.
- Default auth URL: https://app.acme.com.mx/apiQA/auth-server/login.
- Default vendor URL: https://app.acme.com.mx/apiQA/v1/catalogs/vendors; retain --url.
- Exactly one of --credentials-file and --token; add --auth-url.
- No credentials, tokens, headers, or response bodies in diagnostics.
- Exit codes: 0 success, 1 operational failure, 2 invalid CLI arguments.
- Existing outputs and export options remain unchanged.

## Review Focus

- Whitespace inside passwords must be preserved while blank credentials are rejected.
- Missing or malformed Authorization headers must fail without reading a response body as JSON.
- Credential-file errors must not expose file contents or trigger catalog requests.
- Redirect and network exception messages must not reveal secrets.
- Invalid authentication arguments must fail before network calls, even with --token.

### Task 1: Shared credential loading and authentication

**Files:** Create `catalog_auth.py` and `tests/test_catalog_auth.py`.

**Interfaces:** Produce `AuthenticationError`, `DEFAULT_AUTH_URL`, `validate_https_url(url: str) -> bool`, `load_credentials(path: Path) -> dict`, `authenticate(path: Path, auth_url: str) -> str`, `add_auth_arguments(parser) -> None`, and `validate_auth_arguments(parser, args) -> None`.

- [x] Write tests for a login POST with exact JSON credential values, Content-Type application/json, timeout 30, and extraction of a raw token from a case-insensitive Bearer scheme in the Authorization response header.
- [x] Test malformed/missing/blank/wrong-type credentials, missing files, invalid UTF-8, invalid headers (missing, wrong scheme, blank, whitespace, non-ASCII, controls), HTTP redirects/errors, network failures, and safe diagnostics. A successful login must work with an empty or non-JSON response body.
- [x] Run `python3 -m unittest discover -s tests -p test_catalog_auth.py -v`; confirm tests fail before implementation.
- [x] Implement the listed interfaces using urllib and a redirect-rejecting handler. Preserve credential strings, reject blank strings, ignore extra fields, suppress sensitive exception text, and normalize the Authorization header to a validated raw token.
- [x] Repeat the targeted test command; require all tests to pass.

### Task 2: Integrate both CLIs and document server usage

**Files:** Modify `export_profile_catalogs.py`, `export_vendor_catalog.py`, `tests/test_export_profile_catalogs.py`, `tests/test_export_vendor_catalog.py`, `README.md`; create `credentials.example.json`.

**Interfaces:** Consume the Task 1 helper; existing fetch/report signatures remain unchanged.

- [x] Add integration tests proving each CLI performs login before catalog GETs and passes the returned token to the existing requests. Assert the vendor default host is app.acme.com.mx, both URL overrides work, and --token skips login.
- [x] Add tests that conflicting/missing authentication arguments and invalid --auth-url fail before any request. Failed login and invalid credential files must preserve all existing reports and never print secrets.
- [x] Run the two exporter test modules with unittest discovery and confirm the new behavior fails before implementation.
- [x] Wire the shared authentication arguments and validation into both main functions, catch AuthenticationError as an operational failure, resolve the token before fetching, and update the vendor DEFAULT_URL.
- [x] Provide a template containing username user and password REPLACE_WITH_REAL_PASSWORD. Update README examples to use --credentials-file, document chmod 600 and keeping real credentials outside the checkout, optional --token and --auth-url, and absolute-path manual/cron examples with stdout/stderr logging. Describe once-per-run login and nonzero failures.
- [x] Run `python3 -m unittest discover -s tests -v` and both scripts with `--help`; require all tests to pass and both help texts to show the new options.
- [x] Review the diff against the spec, including secret-safe errors and unchanged report behavior. Update this plan's checkboxes as steps finish.
- [ ] Commit only task files if Git author identity is configured; otherwise report that limitation without changing Git identity or including the user's existing .gitignore changes.

## Self-review

Both tasks cover the approved design: shared login and validation in Task 1; CLI compatibility, endpoints, report preservation, examples, and full regression checks in Task 2. Each Review Focus input is covered by the corresponding task's tests. No live credentials or network calls are required.

## Execution result

Completed on main at the user's explicit request. All 86 tests pass; both CLI help checks and the independent review passed. Commit step is blocked by missing Git author identity; files remain available in the working tree. Existing .gitignore edits were left untouched.
