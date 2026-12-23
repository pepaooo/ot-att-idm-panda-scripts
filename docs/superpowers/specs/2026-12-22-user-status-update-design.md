# API user status update design

## Intent and agreed behavior

Add `update_user_status.py` to enable or disable application accounts through
PATCH requests. Reuse the existing authentication mechanism. Accept usernames as
command-line arguments or from a CSV. Preserve usernames exactly, including
leading, trailing, and internal spaces; URL encoding is permitted for transport.
Process sequentially, continue after individual failures, and report outcomes.
Work in this session on main, as previously requested.

## Approaches

1. **Sequential, continue and report (selected).** Attempt each supplied account
   and collect its outcome, so a failed account does not block later accounts.
2. **Stop on first account failure.** Simpler to interrupt a batch, but later
   accounts remain unprocessed. The user selected continuation instead.

CSV with a `username` header was selected over plain text. Reuse the existing
CSV reader so application exports work without rearranging or removing columns.

## Proposed command interface

```bash
python3 update_user_status.py \
  --domain YOUR_REAL_DOMAIN \
  --credentials-file /etc/bulk_panda/credentials.json \
  --status D \
  --input-file reports/users.csv \
  --output reports/status-update-results.csv
```

- Reuse shared `--domain`, `--credentials-file`, `--token`, and `--auth-url` options.
- Require `--status E|D`, accepting the same case/whitespace normalization as the
  users exporter. One requested status applies to the whole invocation.
- Require exactly one input mode: repeatable `--username USER` or
  `--input-file FILE`. Never strip, case-normalize, or otherwise alter usernames.
- CSV inputs require the exact `username` header, allow extra/reordered columns,
  and accept UTF-8 with optional BOM. `--delimiter` defaults to `tab` and accepts
  the same alternatives as the users exporter.
- Default data URL:
  `https://app.acme.com.mx/apiQA/v1/users/{username}/status`.
  `--domain` replaces its fictitious host. Optional `--url` supplies a full HTTPS
  URL template with exactly one `{username}` placeholder in its path. Explicit
  `--url` takes precedence for the data endpoint and does not change login.
- `--output` defaults to `status-update-results.csv`. Results are UTF-8,
  comma-separated regardless of input delimiter.

## Requests and outcomes

Validate arguments, every input username, and the output destination before
logging in or issuing PATCH requests. Reject empty usernames, control characters,
invalid Unicode, malformed CSV, and output paths aliasing input or credentials.
Spaces alone are not stripped. Preserve duplicate input rows and their order;
each occurrence receives a request and report row. An empty CSV with a valid
header produces a header-only report and zero totals without authentication.

Authenticate once, then send one PATCH per input occurrence with JSON
`{"status": "D"}` or `{"status": "E"}`, Content-Type `application/json`, and the
bearer header. Encode the original username as a single URL path segment, so
spaces, slashes, query delimiters, and Unicode cannot alter the URL structure.
Use HTTPS, reject redirects, and retain the existing 30-second request timeout.
Do not retry, refresh tokens, or read back account state automatically.

- Any HTTP 2xx response counts as HTTP success; no response body is required or
  assumed to be JSON. Success means the endpoint accepted the request, not an
  independent verification of directory or application state.
- Non-2xx responses are recorded as failures with the HTTP code. Continue even
  after an individual 401/403; do not silently log in again.
- A network/transport error with no reliable response is recorded as `unknown`,
  since the server may already have applied the change. Continue without retry.
- Login failure or invalid input stops before PATCH operations. A report-write
  failure stops processing; already submitted changes cannot be rolled back.

Print per-account progress to stderr and final attempted/success/failure/unknown
totals and the report path to stdout. Return 0 only when there are no failed or
unknown results; use 1 for unsuccessful/unknown operations or operational errors,
and 2 for invalid CLI arguments. Do not log credentials, tokens, or response
bodies. Error messages identify HTTP codes or transport categories.

## Results publication

Write a report with columns `username,status,result,httpStatus,message`, preserving
the original username. Validate and open the report before PATCH operations,
then write and flush each result as it is obtained, preserving partial progress
if interrupted. Successful reruns overwrite this report, so retain prior reports
when needed. If writing fails mid-batch, stop and clearly report the problem;
the last submitted operation might not have a saved result. This is an incremental
operational log, not the exporters' staged replacement behavior.

## Scope and verification

Use Python 3.9+ and the standard library. Reuse `catalog_auth.py` and appropriate
CSV/path validation helpers; do not change existing commands' behavior. Document
the new command in the README and script reference, separating its live updates
from the existing file-generation tools.

Tests use simulated HTTP responses only. Cover shared authentication integration,
both input modes, exact username preservation and URL encoding, status bodies,
custom URL/domain behavior, sequential continuation, HTTP/no-body success,
network uncertainty, incremental reporting, validation before mutations, and
partial report-write failures. Do not execute changes against the live API as
part of implementation or verification.
