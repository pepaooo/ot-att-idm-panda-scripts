# API user data update design

## Intent and agreed behavior

Add a new Python command that updates selected account fields from the same
application users CSV used by the other tools. Send PUT requests to
`https://app.acme.com.mx/apiQA/v1/users/{username}`. Allow only `firstname`,
`lastname`, and `email`; values come from the corresponding CSV columns.

The user agreed that an empty selected value prevents the entire operation for
that account and must be reported. Treat whitespace-only cells as empty as well.
Preserve all nonblank values and usernames exactly, including boundary spaces.
Only usernames in request URL paths are encoded for transport.

## Approaches

1. **A separate CSV-driven command with one PUT per eligible row (selected
   direction).** This follows the requested new-script interface and puts all
   selected fields into a single JSON object, matching the supplied example.
2. **Separate PUT requests per selected field.** This creates partial updates
   within an account and conflicts with skipping its entire operation when any
   selected value is empty; do not use this approach.

Keep the existing status command's interface and behavior unchanged. Shared
internal implementation details may be reused where that preserves its behavior.

## Proposed interface

```bash
python3 update_user_data.py \
  --domain YOUR_REAL_DOMAIN \
  --credentials-file /etc/bulk_panda/credentials.json \
  --input-file reports/users.csv \
  --field firstname \
  --field email \
  --output reports/user-data-results.csv
```

- Required `--input-file FILE`; UTF-8 with optional BOM. Use exact header names;
  allow reordered and extra named columns. Require `username` and every selected
  field's header. No individual-username mode is needed because values come from CSV.
- Required, repeatable `--field firstname|lastname|email`; select at least one.
  Consolidate repeated field selections in first-selection order.
- `--delimiter` defaults to `tab`, accepting the existing CSV delimiter options.
- Reuse `--domain`, `--credentials-file` / `--token`, and `--auth-url`.
- Optional `--url` overrides the full PUT endpoint template. Require exactly one
  `{username}` placeholder in the path and retain the status updater's URL
  protections, including rejection of malformed percent escapes and redirects.
- `--output` defaults to `user-data-results.csv`; UTF-8 comma-separated regardless
  of the input delimiter. Create missing parent directories.

## Input validation and requests

Read and validate the entire CSV before authentication or mutations. Missing
required headers, malformed CSV, invalid Unicode, empty/control-containing
usernames, or control-containing selected values stop the run before any PUT.
Selected whitespace-only values, including tab/newline-only cells, are skips;
otherwise reject controls in selected values. Ignore values in unselected fields.
Output cannot alias input or credentials, including symlinks/hardlinks.

For each row, if any selected value is empty/whitespace-only, produce a `skipped`
result naming the empty fields and send no request for that row. Do not send a
partial subset of its selected fields. Other rows continue. Repeated usernames
are processed in original order without deduplication; later eligible rows can
overwrite values set by earlier rows for the same account.

For each eligible row, send exactly one PUT containing only selected fields and
their original strings, for example `{"firstname": "Alatorre Mod", "email": "..."}`.
Do not include username, unselected fields, status, or values from other columns
in the JSON body. Do not trim, normalize, infer defaults, fetch the current record,
or send a full user object. This uses the partial-field PUT operation specified
by the user; it does not infer generic PUT replacement semantics.

Authenticate once only if at least one eligible row exists. Use HTTPS, JSON
Content-Type, bearer authentication, sequential processing, redirect rejection,
and a 30-second timeout. No retries or token refresh. Continue per-account HTTP
or transport failures, as in the status updater. Non-2xx responses are failures;
2xx responses are HTTP successes, including empty or non-JSON responses. A
transport error with no reliable response is `unknown` because the change may
already have happened. Do not expose response bodies or credentials in logs.

## Results and failure behavior

Report columns: `username,fields,result,httpStatus,message`. `fields` contains
the selected field names joined by commas; normal CSV quoting applies. Preserve
the original username. Do not record the new firstname/lastname/email values in
the report. Skips have no HTTP code and identify the empty selected fields.

Validate the report path before login; login failure preserves the old report.
Open and flush its header before PUT operations, then write and flush every row
as it is processed, including skips. Successful reruns overwrite the report.
A report-write/flush failure stops later mutations and identifies that the latest
operation may lack a saved result; already submitted changes cannot be rolled
back. Prior flushed results remain available after interruption.

Print progress to stderr and final input/skipped/attempted/success/failure/unknown
totals plus report path to stdout. Exit 0 only if there are no skips, failures,
or unknown results (including a valid empty CSV); exit 1 for any such incomplete
row or operational failure; exit 2 for invalid arguments. Skips are visible in
the exit code so an unattended job does not appear fully applied.

Header-only and all-skipped inputs need no API connection and still generate
their report and summary. Final HTTP outcomes describe acceptance, not an
independent verification of resulting account state.

## Scope and verification

Use Python 3.9+ and the standard library. Work in this session on main. Preserve
unrelated edits and existing commands' behavior. Update the README and script
reference with supported fields, empty-value handling, and copyable examples.

Use synthetic files and simulated HTTP only. Cover field selection, missing
headers, empty/whitespace skips with no partial PUT, exact Unicode/space values,
username encoding, ignored extra fields, duplicate order, auth and endpoint
overrides, continued failures/unknowns, report alias protection, incremental
results, and report-write failures. Run the full existing suite. Do not perform
live account updates during development or verification.
