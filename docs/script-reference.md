# Script reference

[Project overview and credentials setup](../README.md)

All commands run from the project directory with Python 3.9+ and the standard
library. Local converters generate files only; they never connect to IdM.
Every command supports `-h` / `--help`.

- [Shared exporter options](#shared-exporter-options)
- [Export profile catalogs](#export-profile-catalogs)
- [Export vendors](#export-vendors)
- [Export users](#export-users)
- [Update user status](#update-user-status)
- [Update user data](#update-user-data)
- [Generate profile resources and roles](#generate-profile-resources-and-roles)
- [Convert catalogs to XML](#convert-catalogs-to-xml)
- [Build the approvers mapping](#build-the-approvers-mapping)
- [Generate Proveedores accounts](#generate-proveedores-accounts)
- [Add PANDA attributes to Proveedores](#add-panda-attributes-to-proveedores)
- [Generate modify LDIF](#generate-modify-ldif)
- [Operations and troubleshooting](#operations-and-troubleshooting)
- [Shared Python modules](#shared-python-modules)
- [Tests](#tests)

## Shared exporter options

These options apply to `export_profile_catalogs.py`, `export_vendor_catalog.py`,
`export_users.py`, `update_user_status.py`, and `update_user_data.py`.
Configure the [credentials file](../README.md#credentials)
first. Examples use `YOUR_REAL_DOMAIN`: replace it with your actual hostname,
optionally including `:port`, without `https://` or a path.

| Option | Default / requirement | Meaning |
| --- | --- | --- |
| `--credentials-file PATH` | Required unless using `--token` | UTF-8 JSON with nonblank `username` and `password` strings |
| `--token TOKEN` | Alternative to credentials file | Existing raw token, without `Bearer `; skips login |
| `--domain HOST[:PORT]` | Built-in host: `app.acme.com.mx` | Sets the HTTPS host for login and data requests; the built-in host is fictitious |
| `--auth-url URL` | `/apiQA/auth-server/login` on the selected host | Full HTTPS login URL; takes precedence over `--domain` for login |
| `--url URL` | Script-specific endpoint below | Full HTTPS data URL; takes precedence over `--domain` for data |

Both account updaters use URL templates with `{username}` in the path; the
exporters use ordinary endpoint URLs.

Supply exactly one of `--credentials-file` and `--token`. A credentials-based
invocation that needs API access logs in once by POSTing the JSON credentials and reads the token from
the response header `Authorization: Bearer <token>`. The token stays in memory;
scripts do not save or print credentials, tokens, or response bodies. A custom
data `--url` does not change the login URL.
The account updaters skip login when there are no eligible operations.

Raw tokens must contain only visible ASCII characters without spaces. Full
endpoint URLs cannot contain embedded credentials, whitespace, control characters,
or fragments (`#...`).

All requests require HTTPS, reject redirects, and have a 30-second timeout.
There are no automatic retries, token refreshes, or resumable exports. Rerun after
fixing a failure; an expired token requires a new login or fresh `--token` value.
Command-line tokens can appear in shell history and process listings; prefer
credentials files for scheduled jobs. For example, token mode is:

```bash
python3 export_users.py --domain YOUR_REAL_DOMAIN \
  --token 'YOUR_VALID_TOKEN' --output reports/users.csv
```

## Export profile catalogs

[`export_profile_catalogs.py`](../export_profile_catalogs.py) fetches every page
from `/apiQA/v1/catalogs/profiles`, starting at page zero, and exports complete
profiles plus unique catalog pairs.

```bash
python3 export_profile_catalogs.py \
  --domain YOUR_REAL_DOMAIN \
  --credentials-file /etc/bulk_panda/credentials.json \
  --page-size 100 --output-dir reports
```

Use the [shared exporter options](#shared-exporter-options), plus:

| Option | Default | Meaning |
| --- | --- | --- |
| `--page-size N` | `100` | Positive number of profiles requested per page; this script does not enforce a 100 maximum |
| `--output-dir DIR` | Current directory | Directory to create or reuse for all four outputs |

| Output | Format |
| --- | --- |
| `profiles.json` | One UTF-8 object `{"content": [...]}` containing complete profile records in API order, including duplicates |
| `templates.csv` | Comma-separated `name,key` pairs for templates |
| `areas.csv` | Comma-separated `name,key` pairs for areas |
| `levels.csv` | Comma-separated `name,key` pairs for levels |

The CSVs contain unique `(name, key)` pairs sorted by name, then key. Different
names sharing a key and different keys sharing a name are retained. String keys
retain leading zeroes; import them as text in spreadsheets. Empty results produce
empty `content` and header-only CSVs.

Pagination metadata (`number`, `totalPages`, `last`) must be consistent throughout
the export. All pages are collected and validated before report files are opened.
Request or validation failures preserve previous reports. Writes are not a
four-file transaction; disk failures can leave partial reports. API changes during
pagination can also affect the snapshot. Progress includes page and record counts.

## Export vendors

[`export_vendor_catalog.py`](../export_vendor_catalog.py) makes one GET to
`/apiQA/v1/catalogs/vendors`. The response must be a JSON array; this endpoint is
not paginated and the script adds no page/size parameters.

```bash
python3 export_vendor_catalog.py \
  --domain YOUR_REAL_DOMAIN \
  --credentials-file /etc/bulk_panda/credentials.json \
  --output-dir reports
```

Use the [shared exporter options](#shared-exporter-options), plus:

| Option | Default | Meaning |
| --- | --- | --- |
| `--output-dir DIR` | Current directory | Directory to create or reuse for both outputs |
| `--short-name-from-cve` | Off | Temporary workaround: use each vendor's `cve` for **every** output `shortName`, overriding API values |

| Output | Format |
| --- | --- |
| `vendors.csv` | UTF-8, comma-separated, headers `cve,name,shortName,businessName` |
| `MT-Catalogo-vendors.xml` | XML `mapping-table` with `nocase` columns `id`, `name`, `shortName`; values are `cve`, trimmed `name`, resolved `shortName` |

Without the workaround flag, an explicit `"shortName": null` creates an empty CSV
cell and an empty XML column (`<col />`). A missing field, empty string,
whitespace-only string, or invalid type stops the export. There is no automatic
fallback to `cve`. With the flag, `cve` supplies the short name regardless of the
API short name.

Only `name` is trimmed at its boundaries. Nonblank API `shortName`, `cve`, and
string `businessName` values retain their original text. A null business name
becomes an empty CSV cell. `cve` and `name` must be nonblank strings, and
`businessName` must be present as a string or null. Order and duplicates are
preserved; extra fields are ignored. XML special characters are escaped and
invalid XML text is rejected for the mapped fields. Empty arrays produce headers
and column definitions without data rows.

The complete response is validated before either output is opened. Successful
runs overwrite both reports; disk failures can leave partial outputs.

## Export users

[`export_users.py`](../export_users.py) fetches every page of application users
from `/apiQA/v1/users`, starting at zero, and writes one UTF-8 CSV.

```bash
python3 export_users.py \
  --domain YOUR_REAL_DOMAIN \
  --credentials-file /etc/bulk_panda/credentials.json \
  --output reports/users.csv
```

Use the [shared exporter options](#shared-exporter-options), plus:

| Option | Default | Meaning |
| --- | --- | --- |
| `--status E\|D` | Unspecified | Add an API status filter |
| `--is-external true\|false` | Unspecified | Add an API external/internal filter |
| `--page-size N` | `100` | Requested users per page, from 1 to 100 |
| `--output FILE` | `users.csv` | Output file; parent directories are created |
| `--delimiter CHAR` | `tab` | `tab`, `comma`, or one character other than CR, LF, NUL, or double quote |

Filters can be used independently or together. This example requests enabled
internal users and keeps the full provisioning source in a separate file:

```bash
python3 export_users.py \
  --domain YOUR_REAL_DOMAIN \
  --credentials-file /etc/bulk_panda/credentials.json \
  --status E --is-external false \
  --output reports/users-internal.csv
```

The first request includes `status=E&isExternal=false&page=0&size=100`; subsequent
pages keep the filters. Values accept surrounding whitespace and mixed case and
normalize to `E`/`D` and `true`/`false`. Explicit `false` is a filter, distinct from
omitting the option. Invalid values fail before login or output operations.

Explicit flags replace all matching `status` or `isExternal` query parameters in
a custom `--url`. Unspecified filters and other query values, including repeated
and blank values, are preserved. Existing `page` and `size` parameters are always
replaced. Filtering happens in the API; every returned record is exported without
further local selection or deduplication.

The first 17 CSV headers are:

```text
id, username, firstname, lastname, email, status, isExternal, managerUsername,
expirationDate, lastAccess, createdOn, template.name, template.key, area.name,
area.key, level.name, level.key
```

This list shows names, not the actual delimiter. The six standard profile
columns omit the `profile.` prefix. Other nested fields use dotted paths; extra
columns discovered on any page follow the standard columns in sorted order.
Arrays and empty objects become compact JSON cells. Booleans become lowercase
`true`/`false`, numbers use JSON notation, and strings retain their text. Missing,
null, and empty-string values all yield empty cells. CSV quoting preserves quotes,
delimiters, and embedded line breaks. Pagination metadata is not account data.

All pages are collected in memory before discovering columns and staging output.
Inconsistent pagination, duplicate JSON keys, nonfinite constants, ambiguous
flattened names, or invalid data stop the export. Request, validation, and staging
failures preserve the previous CSV. Empty results produce the standard headers.

## Update user status

[`update_user_status.py`](../update_user_status.py) **changes application account
status** through PATCH requests. Each request sends `{"status": "D"}` to disable,
or `{"status": "E"}` to enable. The default endpoint template is
`https://app.acme.com.mx/apiQA/v1/users/{username}/status`.

Disable one or more accounts using repeated username arguments:

```bash
python3 update_user_status.py \
  --domain YOUR_REAL_DOMAIN \
  --credentials-file /etc/bulk_panda/credentials.json \
  --status D \
  --username ' vendor name ' \
  --username 'second user' \
  --output reports/status-update-results.csv
```

Or enable accounts listed in an application CSV:

```bash
python3 update_user_status.py \
  --domain YOUR_REAL_DOMAIN \
  --credentials-file /etc/bulk_panda/credentials.json \
  --status E \
  --input-file reports/users.csv \
  --output reports/status-update-results.csv
```

Use the [shared authentication options](#shared-exporter-options), plus:

| Option | Default / requirement | Meaning |
| --- | --- | --- |
| `--status E\|D` | Required | One target status for every input; surrounding whitespace/case is normalized |
| `--username USER` | Repeatable; exactly one input mode required | Exact username; cannot be combined with `--input-file` |
| `--input-file FILE` | Alternative to `--username` | UTF-8 CSV, optional BOM, with the exact `username` header |
| `--delimiter CHAR` | `tab` | Input delimiter: `tab`, `comma`, or one character other than CR, LF, NUL, or double quote |
| `--url URL` | Default template above | Full HTTPS template with exactly one `{username}` placeholder in its path |
| `--output FILE` | `status-update-results.csv` | UTF-8 **comma-separated** result log, independent of the input delimiter |

Other CSV columns are ignored and may be reordered. CSVs from `export_users.py`
work directly with the default tab delimiter. For another input delimiter, add
`--delimiter comma` or `--delimiter ';'`. Every row is processed; there is no
filtering by `isExternal` or the CSV's current `status` column.

Usernames retain all leading, trailing, and internal spaces, original case,
Unicode, and duplicates. Each input occurrence is attempted once in input order.
Only the URL path value is percent-encoded: ` vendor name ` travels as
`%20vendor%20name%20`, while the report retains the original. Literal percent signs
are encoded rather than interpreted as existing escapes. Empty usernames,
control characters, invalid Unicode, and malformed CSV stop before any login or
PATCH. A header-only CSV produces a header-only report and zero totals without
login. All-whitespace usernames are preserved rather than trimmed away.

For a different service path, supply a quoted URL template:

```bash
python3 update_user_status.py \
  --domain YOUR_REAL_DOMAIN \
  --credentials-file /etc/bulk_panda/credentials.json \
  --url 'https://YOUR_REAL_DOMAIN/custom/users/{username}/status' \
  --status D --username 'vendor name' \
  --output reports/status-update-results.csv
```

The placeholder must occur exactly once in the path, never in the host or query;
other brace placeholders are rejected. Explicit `--url` overrides `--domain`
for PATCH only; login still uses the domain or explicit `--auth-url`.
Path percent escapes must be complete hexadecimal triplets (such as `%20`);
incomplete escapes cannot be combined with the username placeholder.

### Status results and partial runs

The script authenticates once, then processes sequentially with no retries or
token refresh. HTTPS, redirect rejection, and 30-second timeouts match the
exporters. It continues after individual HTTP errors, including 401/403, and
transport errors. It does not fetch the current account state before or after
PATCH. Summary counts describe HTTP outcomes, not independently verified state.

| Result | Meaning |
| --- | --- |
| `success` | HTTP 2xx; the API accepted the request. Empty/non-JSON response bodies are supported; 202 may still mean pending processing |
| `failure` | Non-2xx response, with its HTTP status code |
| `unknown` | No reliable response because of a transport error; the server may already have applied the change |

The results header is `username,status,result,httpStatus,message`. `username`
is the exact original; `status` is the requested E/D value. Unknown outcomes have
an empty HTTP code. Messages identify HTTP codes or transport categories without
logging tokens, credentials, or response bodies. Progress goes to stderr; final
attempted/success/failure/unknown totals and the report path go to stdout.

Input validation and report path/alias checks precede authentication. Login failure
preserves an existing report. The report is opened and its header flushed before
the first PATCH; each subsequent result is written and flushed immediately.
Existing reports are overwritten, so use distinct output paths to retain run
history. Unlike staged exporter outputs, this file intentionally contains partial
progress if interrupted. A write/flush failure stops later requests and reports
that the latest submitted operation may have no saved result. Already submitted
updates cannot be rolled back by the script. Resolve unknown or unrecorded
outcomes before deciding whether to submit them again.

Exit codes: 0 when all attempted operations succeed (or there are no inputs),
1 for any failure/unknown outcome or operational error, and 2 for invalid
arguments. No live account changes are made by the automated tests.

## Update user data

[`update_user_data.py`](../update_user_data.py) **changes application account data**
by PUT to `/apiQA/v1/users/{username}`. Select the CSV columns to send using
repeatable `--field` options. Only `firstname`, `lastname`, and `email` are allowed.

```bash
python3 update_user_data.py \
  --domain YOUR_REAL_DOMAIN \
  --credentials-file /etc/bulk_panda/credentials.json \
  --input-file reports/users.csv \
  --field firstname \
  --field email \
  --output reports/user-data-results.csv
```

For each eligible row, this sends one JSON object containing just its selected
CSV values, for example:

```json
{
  "firstname": "Alatorre Mod",
  "email": "vendor@example.test"
}
```

The command uses the API's specified selected-field PUT operation. It sends no
unselected fields, username, status, inferred defaults, or complete user object,
and does not fetch the existing account. Every input row is considered; the
CSV's status and external/internal columns do not filter accounts.

Use the [shared authentication options](#shared-exporter-options), plus:

| Option | Default / requirement | Meaning |
| --- | --- | --- |
| `--input-file FILE` | Required | UTF-8 CSV with optional BOM; headers must include `username` and all selected fields |
| `--field NAME` | Required and repeatable | Select `firstname`, `lastname`, or `email`; duplicate selections consolidate in first-selection order |
| `--delimiter CHAR` | `tab` | Input delimiter: `tab`, `comma`, or one character other than CR, LF, NUL, or double quote |
| `--url URL` | `https://app.acme.com.mx/apiQA/v1/users/{username}` | Full HTTPS endpoint template with exactly one `{username}` in the path |
| `--output FILE` | `user-data-results.csv` | UTF-8 comma-separated results, independent of the input delimiter |

Select only email with `--field email`; select all three by repeating the flag
three times. Reordered and extra named columns are allowed. The default tab
delimiter works directly with `export_users.py`; use `--delimiter comma` for
comma-separated input. There is no individual-username mode: values come from
the CSV. For a custom endpoint, for example:

```bash
python3 update_user_data.py \
  --domain YOUR_REAL_DOMAIN \
  --credentials-file /etc/bulk_panda/credentials.json \
  --url 'https://YOUR_REAL_DOMAIN/custom/users/{username}' \
  --input-file reports/users.csv \
  --field email \
  --output reports/user-data-results.csv
```

An explicit `--url` overrides the domain for PUT only; login still uses the
domain or explicit `--auth-url`. Templates use the same URL protections as the
status updater, including rejection of malformed percent escapes and redirects.

### Data values and skipped accounts

Usernames retain exact spelling, leading/trailing/internal spaces, and Unicode;
only their URL path value is percent-encoded for transport. Nonblank selected
values are also copied exactly, without trimming or normalizing email/name text.

If **any selected value is empty or whitespace-only**, skip the whole account
and name the empty fields in its report row. Do not send a partial subset. For
example, selecting firstname and email with an empty email produces no PUT,
even if firstname is populated. Whitespace-only includes tab/newline-only cells.
Unselected blank columns do not cause skips.

Missing selected headers, malformed CSV, invalid Unicode, empty or
control-containing usernames, and controls within nonblank selected values stop
the entire run before authentication or PUT. Unselected values are ignored.
All-whitespace usernames are preserved; their values are not trimmed to empty.
Repeated usernames are processed in original order, once per eligible row;
later rows can overwrite values set by earlier rows for the same account.

### Data update results and partial runs

The results CSV headers are `username,fields,result,httpStatus,message`.
`username` is original; `fields` is the comma-joined selection, quoted as a CSV
cell when needed. The report does not include new firstname/lastname/email
values. A `skipped` result identifies empty selected fields and has no HTTP code.
Other outcomes match the [status updater](#status-results-and-partial-runs):
`success` for HTTP 2xx, `failure` for other HTTP codes, and `unknown` for a
transport/parsing error without a reliable response. HTTP 202 can mean pending
processing. The command does not independently verify resulting account data.

Validation and input/credentials alias checks precede login. Authenticate once
only if an eligible row exists. Header-only or all-skipped inputs produce their
report and totals without login or network requests. Login failures preserve an
old report. Reports are overwritten on a valid run, their headers are flushed
before PUT, and every result (including skips) is written and flushed immediately.
Use distinct report paths to retain prior run history.

Requests are sequential with a 30-second timeout, no redirects, retries, or token
refresh. Individual HTTP/transport failures do not block later accounts. If report
writing or flushing fails, stop later requests and warn that the latest operation
may have no saved result. Previously submitted changes cannot be rolled back.
Earlier flushed results remain after interruption; resolve unknown/unrecorded
outcomes before deciding whether to submit them again.

Progress goes to stderr. Final input/skipped/attempted/success/failure/unknown
counts and report path go to stdout. Exit 0 means no skips/failures/unknowns
(including an empty input), 1 means any skipped/failed/unknown account or an
operational error, and 2 means invalid arguments. Credentials, response bodies,
and new field values are not logged.

For deployment, keep `catalog_auth.py`, `panda_user_io.py`, and
[`update_user_status.py`](../update_user_status.py) beside this script: it imports
the existing status command's URL, username, and redirect helpers without changing
that command's behavior. Tests use simulated responses, never live account updates.

## Generate profile resources and roles

[`panda_profiles_to_resource_csv.py`](../panda_profiles_to_resource_csv.py) reads
the combined `profiles.json` locally and generates the selected IdM import files.
It requires no API access or token. Create output directories before running it.

```bash
python3 panda_profiles_to_resource_csv.py reports/profiles.json \
  --generaRecursos reports/panda_resources.csv \
  --genereRoles reports/panda_roles.csv \
  --generaAsociaciones reports/panda_associations.csv \
  --generaMapeoRol10 reports/panda_role10_mapping.csv
```

| Argument / option | Requirement | Output |
| --- | --- | --- |
| `input_json` | Required positional input | UTF-8 JSON object with a `content` array; each profile has `template`, `area`, and `level` with nonblank string `name` and `key` |
| `--generaRecursos FILE` | Optional | Resource CSV, 13 columns without headers |
| `--genereRoles FILE` | Optional; spelling is **genereRoles** | Level 10 role CSV, 12 columns without headers |
| `--generaAsociaciones FILE` | Optional | Resource association CSV, 12 columns without headers |
| `--generaMapeoRol10 FILE` | Optional | Standard comma-separated role lookup with `Name,Id,DN` headers |

Select at least one output; unselected files are not generated. Only combinations
in the input are processed. For keys `6`, `HORUS`, `ULAVP`:

| Value | Result |
| --- | --- |
| Profile ID | `6-HORUS-ULAVP` |
| Role/resource CN | `PANDA-6-HORUS-ULAVP` |
| `ID2` metadata | The three profile names joined by hyphens |
| Category | `panda-perfil` |
| Role base DN | `cn=Level10,cn=RoleDefs,cn=RoleConfig,cn=AppConfig,cn=User Application Driver,cn=DriverSet1,ou=idm,ou=services,o=system` |
| Resource base DN | `cn=ResourceDefs,cn=RoleConfig,cn=AppConfig,cn=User Application Driver,cn=DriverSet1,ou=idm,ou=services,o=system` |
| Resource permission DN | `cn=Permission,cn=MID-PANDA,cn=DriverSet1,ou=idm,ou=services,o=system` |
| Association resource | `cn=PANDA-Permission-DRS` under the resource base above |

Associations connect each role to the shared `PANDA-Permission-DRS` resource,
using that profile's metadata. They do not target the individual generated
resource. Resource and role display names remove `* + ~ = / \ # " , ;`;
descriptions, mapping names, and metadata retain the originals.

All fields are quoted. Resource/association metadata uses the legacy importer
format with backslash-escaped JSON, for example:

```text
"{\"ID\":\"6-HORUS-ULAVP\",\"ID2\":\"Horus User-Horus Access-AVP\"}"
```

Other fields use standard doubled-quote CSV escaping. Generic CSV readers may
not decode this mixed metadata format correctly; the role lookup is standard CSV.

Exact duplicates are consolidated in first-occurrence order. Conflicting names
for a key triple, different triples yielding the same joined ID, unsafe CN
characters, or CNs longer than 64 characters fail before writing. Leading zeroes
are preserved. Empty input produces empty import files and a header-only lookup.
All selected paths are checked before writing: outputs must differ from the
input and each other, including symlink or hardlink aliases. Selected outputs
overwrite existing files after validation; disk failures can leave partial files.

## Convert catalogs to XML

[`panda_catalogs_to_xml.py`](../panda_catalogs_to_xml.py) converts any subset of the
profile catalog CSVs to XML mapping tables. Inputs are UTF-8 (optional BOM),
comma-separated, with unique named headers including `name` and `key`.

```bash
python3 panda_catalogs_to_xml.py \
  --templates reports/templates.csv \
  --templates-output reports/MT-Catalogo-templates.xml \
  --areas reports/areas.csv \
  --areas-output reports/MT-Catalogo-area.xml \
  --levels reports/levels.csv \
  --levels-output reports/MT-Catalogo-level.xml
```

| Option | Meaning / default |
| --- | --- |
| `--templates FILE` | Optional templates input |
| `--areas FILE` | Optional areas input |
| `--levels FILE` | Optional levels input |
| `--templates-output FILE` | Default: `MT-Catalogo-templates.xml` in the current directory |
| `--areas-output FILE` | Default: `MT-Catalogo-area.xml` in the current directory |
| `--levels-output FILE` | Default: `MT-Catalogo-level.xml` in the current directory |

Select at least one input. Each output override requires the corresponding input;
output directories must already exist. CSV `key` becomes the XML `id` column and
`name` becomes `name`, both `nocase`, beneath a `mapping-table` root. XML uses a
UTF-8 declaration, tab indentation, and automatic special-character escaping.

Columns are selected by header name; reordered/extra named columns are allowed.
Values, order, duplicates, and leading zeroes are preserved. Blank required
values, malformed CSV, inconsistent field counts, and invalid XML text fail.
Header-only inputs generate column definitions without rows. All selected inputs
and paths are validated before writing; output/input and output/output aliases
are rejected. Successful runs overwrite outputs; disk failures can leave partial
files.

## Build the approvers mapping

[`panda_roles10_to_mapping_xml.py`](../panda_roles10_to_mapping_xml.py) joins an
approvers CSV to the Level 10 role lookup by `Id`, producing an IdM workflow XML
mapping table. Prepare the approvers file separately; the profile converter
generates the role lookup.

```bash
python3 panda_roles10_to_mapping_xml.py \
  reports/panda_role10_approvers_mapping.csv \
  reports/MT-PANDA-Role10-Approvers.xml \
  --perfilMapeo reports/panda_role10_mapping.csv
```

| Argument / option | Requirement / default |
| --- | --- |
| `input_csv` | Required approvers input; headers `Name`, `Id`, `Grupo IDM` |
| `output_xml` | Required output path; parent directory must exist |
| `--perfilMapeo FILE` | Required comma-separated role lookup; headers `Name`, `Id`, `DN` |
| `--delimiter CHAR` | Approvers delimiter: `tab` (default), `comma`, or one character other than CR, LF, or NUL |

Both inputs accept UTF-8 with optional BOM, reordered headers, and extra named
columns. Required values are trimmed and must be nonblank. IDs match exactly
after trimming, preserving leading zeroes; differing descriptive names do not
prevent a join. Output is UTF-8 XML with four `nocase` columns:

| Column | Value |
| --- | --- |
| `DN de perfil` | Role lookup's `DN` |
| `Primer aprobador` | `Gerente o nivel superior` |
| `Segundo aprobador` | Approvers input's `Grupo IDM` |
| `Tercer aprobador` | `#NOT_REQUIRED#` |

Approver order is preserved, unused lookup roles are allowed, and identical
repeated IDs are consolidated. Conflicting duplicate IDs, missing referenced
roles, malformed CSV, invalid XML text, or output aliases fail before writing.
DNs are not checked against a live directory. Header-only approvers input produces
column definitions without rows. Success overwrites the output; a disk-write
failure can leave a partial XML file.

## Generate Proveedores accounts

[`panda_users_to_proveedores.py`](../panda_users_to_proveedores.py) combines
application users, profile-role mappings, and a manager lookup to prepare one
account LDIF, two assignment CSVs, and a review CSV.

```bash
python3 panda_users_to_proveedores.py reports/users.csv \
  --role-mapping reports/panda_role10_mapping.csv \
  --idm-users reports/idm-users.csv \
  --output-dir reports/proveedores
```

### Inputs and options

CSV fields are selected by exact header names, not positions. Unique named
headers, reordered columns, and extra columns are supported. Required inputs:

| Input | Required headers / use |
| --- | --- |
| Positional `users_csv` | `username`, `firstname`, `lastname`, `email`, `isExternal`, `managerUsername`, `template.key`, `area.key`, `level.key`, `status` |
| `--role-mapping FILE` | `Id`, `DN`; `Name` is unused. Join exact `template.key-area.key-level.key` to `Id`, preserving leading zeroes |
| `--idm-users FILE` | `cn`, `dn`; used **only** to resolve managers by case-insensitive `cn` to the supplied actual DN |

The application CSV supplies every account attribute except the resolved manager
DN and fixed values. The IdM export does not supply account names, emails, status,
or vendor data and is not used to exclude existing accounts. An optional
application column `cve_vendor` supplies `CustPndVendor`; absent, empty, or
whitespace-only values omit it. Nonblank values retain their exact text.

| Option | Default | Meaning |
| --- | --- | --- |
| `--output-dir DIR` | Current directory | Create or reuse the directory for all four outputs |
| `--include-unmapped-users` | Off | Include otherwise valid users with blank/unmapped profile keys in LDIF only |
| `--omit-panda-attributes` | Off | Suppress both `CustApplications` and `DirXML-Associations` for every account |
| `--email-prefix TEXT` | Empty | Literal prefix before the complete email address |
| `--email-suffix TEXT` | Empty | Literal suffix after the complete email address |
| `--delimiter CHAR` | `tab` | Application CSV delimiter |
| `--role-delimiter CHAR` | `comma` | Role lookup delimiter |
| `--idm-delimiter CHAR` | `tab` | IdM manager CSV delimiter |
| `--output-delimiter CHAR` | `tab` | Both assignment CSVs and the review CSV |
| `--idm-encoding NAME` | `utf-8-sig` | Explicit IdM CSV encoding; for example, `cp1252` for a known legacy export |

All inputs default to UTF-8 with optional BOM; no encoding fallback is attempted.
Delimiter options accept `tab`, `comma`, or one character other than CR, LF, NUL,
or double quote. File extensions do not determine delimiters. Large CSV cells,
including unused extra columns, are supported.

For a test import with modified email values and no PANDA attributes:

```bash
python3 panda_users_to_proveedores.py reports/users.csv \
  --role-mapping reports/panda_role10_mapping.csv \
  --idm-users reports/idm-users.csv \
  --output-dir reports/proveedores-test \
  --include-unmapped-users \
  --omit-panda-attributes \
  --email-prefix 'test_' \
  --email-suffix '.idm'
```

An email `vendor@example.test` becomes `test_vendor@example.test.idm`: affixes
apply to the whole address, including the domain. They preserve the original
address text and do not anonymize it. Either affix works independently; defaults
leave `mail` unchanged. Controls and invalid Unicode in affixes fail before input
reads. Only LDIF `mail` changes; selection, duplicate checks, and CSVs are
unaffected. Keep a trailing `\` on each continued shell line except the last.

### Selection and review rules

| Condition | Result |
| --- | --- |
| `isExternal` is `true` or `1` (case/whitespace normalized) | External candidate |
| `isExternal` is `false` or `0` | Ignore internal account |
| Blank/other `isExternal` | Stop the entire run |
| External account lacks nonblank username, firstname, lastname, or email; username/email has controls | Stop the entire run |
| Status `E` | Include if otherwise eligible; `loginDisabled: FALSE` |
| Status `D` | Include if otherwise eligible; `loginDisabled: TRUE` |
| Blank/other status | Skip this external account from all provisioning outputs and record for review |
| Missing/unmapped profile, default behavior | Skip account from LDIF and both assignments; record for review |
| Missing/unmapped profile with `--include-unmapped-users` | Include in LDIF only; record for review |
| Missing/unmatched manager | Keep account, omit `manager`, record unresolved relationship |
| Identical duplicate account | Keep first occurrence and record ignored duplicate |
| Conflicting data for a duplicate username | Stop the entire run |

Statuses are stripped and uppercased before comparison. Usernames are compared
case-insensitively for duplicate detection; differing original username spelling
or other consumed account data is a conflict. Differences in unused columns are
ignored; normalized status and optional vendor values participate in duplicate
checks. Every role and manager lookup row must have nonblank, control-free
`Id`/`DN` or `cn`/`dn` values, including unused rows. Invalid lookup rows stop
the run; they are different from a missing or unmatched application manager.
Malformed CSV, missing required headers, conflicting lookup DNs, and different
profile triples producing the same joined ID also stop conversion.

### Outputs and account attributes

| Output | Content |
| --- | --- |
| `proveedores.ldif` | One entry per accepted account, including any permitted LDIF-only accounts |
| `asignacionesRolesPerfil.csv` | Profile-role assignments; headers `cn-role-10`, `member` |
| `asignacionesRolesCuenta.csv` | `PANDA-Account` assignments for the same accounts; same headers |
| `revisionProveedores.csv` | Headers `sourceRow`, `username`, `profileId`, `managerUsername`, `action`, `reason` |

Both role files contain the same members in the same order. Without the unmapped
flag they cover all LDIF accounts; with it they cover only mapped accounts.
Disabled mapped accounts still receive both assignment rows. Input order is
preserved after exclusions and deduplication. Review rows are issues, not account
counts: one LDIF-only account with an unresolved manager has two review rows.
Actions are `skipped`, `ldif_only`, `manager_omitted`, and `duplicate_ignored`.
`sourceRow` counts logical data records starting at 1. Invalid status is reviewed
before mapping/manager resolution; skipped profiles do not also produce manager
notices.

| LDIF attribute | Source / rule |
| --- | --- |
| `dn` | `cn=<escaped username>,ou=proveedores,ou=accounts,ou=att,o=data` |
| `cn` | Original application `username` |
| `fullName` | `firstname` + space + `lastname` |
| `givenName` / `sn` | Application `firstname` / `lastname` |
| `mail` | Application `email`, optionally prefixed/suffixed |
| `loginDisabled` | `FALSE` for `E`, `TRUE` for `D` |
| `manager` | Resolved IdM DN, omitted if unresolved |
| `CustPndVendor` | Optional nonblank application `cve_vendor`, including for disabled/LDIF-only accounts |
| `CustApplications` | `PANDA`, **enabled accounts only**, unless `--omit-panda-attributes` |
| `DirXML-Associations` | `cn=MID-PANDA,cn=DriverSet1,ou=idm,ou=services,o=system#1#<original username>`, **enabled accounts only**, unless `--omit-panda-attributes` |

`--omit-panda-attributes` does not suppress `CustPndVendor` or change assignments.
Object classes are `CustomUser`, `DirXML-EntitlementRecipient`, `inetOrgPerson`,
`ndsLoginProperties`, `nrfIdentity`, `organizationalPerson`, `Person`, and `Top`.
Passwords are omitted. Profile assignments use the mapping's supplied DN; account
assignments use:

```text
cn=PANDA-Account,cn=Level10,cn=RoleDefs,cn=RoleConfig,cn=AppConfig,cn=User Application Driver,cn=DriverSet1,ou=idm,ou=services,o=system
```

LDIF has `version: 1`, blank-separated entries, and no `changetype` directives.
DN special characters are escaped. Unicode and other values requiring encoding
use Base64 (`attribute:: ...`); long lines have space-prefixed continuations.
Count entries with `grep -c '^dn:' reports/proveedores/proveedores.ldif`, which
also includes `dn::` records. Counting only `dn: ` misses encoded DNs. The summary
separates candidates, accepted LDIF accounts, assigned accounts, LDIF-only
accounts, skipped profiles/statuses, duplicates, and omitted managers.

No accepted accounts yields an LDIF version header and header-only assignments.
No review issues yields a header-only review CSV. Outputs are validated and staged
before replacement; paths cannot alias inputs or each other, including links.
Replacement is not a four-file transaction: if it fails, files may contain mixed
versions. Rerun successfully before importing any of them.

Review all four files, then **create accounts in IdM before importing either
role-assignment file**. Successful file generation does not mean IdM accepted the
accounts or assigned the roles.

## Add PANDA attributes to Proveedores

[`panda_users_to_panda_attributes.py`](../panda_users_to_panda_attributes.py) reads
application users CSV and generates modify LDIF for existing Proveedores accounts,
adding only `CustApplications` and `DirXML-Associations`. It generates files
locally and never connects to the API or IdM.

```bash
python3 panda_users_to_panda_attributes.py reports/users.csv \
  --output-dir reports/panda-attributes
```

Only three exact CSV headers are required: `username`, `isExternal`, and `status`.
Inputs are UTF-8 with optional BOM. Reordered and extra named columns are allowed;
all unused values are ignored. No role mapping, manager lookup, name, email, or
vendor data is needed. Profile mapping does not influence selection.

| Argument / option | Default / meaning |
| --- | --- |
| `users_csv` | Required positional application users CSV |
| `--delimiter CHAR` | Input delimiter: `tab` (default), `comma`, or one character other than CR, LF, NUL, or double quote |
| `--output-dir DIR` | Current directory; missing directories are created |
| `--output-delimiter CHAR` | Review delimiter: `tab` (default), `comma`, or one character with the same restrictions |

### Attribute selection and review

`isExternal` is stripped and case-folded: `true`/`1` are external, `false`/`0`
are internal. Internal accounts are counted but have no LDIF or review rows.
Invalid or blank external selectors stop conversion before replacing outputs.
External usernames must be nonblank, control-free, and valid Unicode. Preserve
their exact spelling and spaces; all-whitespace usernames are invalid.

Status is stripped and uppercased. `E` produces a record; `D` is excluded with a
review reason. Blank/unknown statuses are excluded and reviewed while other rows
continue. Invalid status is handled before duplicate tracking. Valid-status
external usernames are compared case-insensitively for duplicates: identical
consumed data is consolidated in first-occurrence order and reviewed as
`duplicate_ignored`. Differences in unused columns or equivalent normalized
statuses do not conflict. Different username spelling or E/D status for the same
case-insensitive username stops conversion, including when D occurs before E.

| Output | Content |
| --- | --- |
| `proveedores-panda-attributes.ldif` | One modify record per eligible unique account |
| `revisionAtributosPanda.csv` | Headers `sourceRow,username,status,action,reason`; disabled accounts, invalid statuses, and ignored duplicates |

Review `sourceRow` counts logical data records starting at 1, even with multiline
CSV fields. Review status retains the original input text. Actions are `skipped`
and `duplicate_ignored`. Summary counts show application/internal/external rows,
eligible accounts, unique disabled accounts, invalid-status rows, and ignored
duplicate rows. An identical repeated disabled account counts once as disabled
and its subsequent copies count as duplicates.

### Attribute LDIF and import

The LDIF begins with `version: 1`, then emits both additions together:

```ldif
dn: cn=vendor01,ou=proveedores,ou=accounts,ou=att,o=data
changetype: modify
add: CustApplications
CustApplications: PANDA
-
add: DirXML-Associations
DirXML-Associations: cn=MID-PANDA,cn=DriverSet1,ou=idm,ou=services,o=system#1#vendor01
-
```

The actual output folds long lines with space-prefixed continuations. Username
characters are escaped in the DN; the association uses the original username
after the fixed driver DN and `#1#`. Unicode or special values use Base64 LDIF
encoding where required. No other attributes, creation operations, replaces,
deletes, or role assignments are generated.

Accounts must already exist when you import the file; the script does not verify
their existence. LDAP `add` semantics apply: an importer may reject values already
present. The script does not inspect existing attributes or make repeated imports
idempotent. Review the files before importing them through your usual IdM process.

No eligible accounts produces a version-only LDIF and any relevant review rows.
No review issues produces a header-only CSV. Exit 0 means generation completed,
including reviewed exclusions; exit 1 means input/validation/write failure; exit
2 means invalid arguments. Successful reruns overwrite both files.

Both documents are validated and staged before replacement. Input/output and
output/output aliases, including symlinks/hardlinks, are rejected. Validation or
staging failure preserves existing outputs. Replacement is not transactional;
if it fails, rerun successfully before importing potentially mixed versions.

Deploy with `panda_user_io.py`, `panda_users_to_proveedores.py`, and
`ldif_to_modify.py`: the command imports their existing CSV/publication, DN, and
LDIF helpers without changing those commands' behavior.

## Generate modify LDIF

[`ldif_to_modify.py`](../ldif_to_modify.py) reads an entry LDIF and generates one
`changetype: modify` record per entry using selected attributes' existing input
values. It never connects to IdM.

```bash
python3 ldif_to_modify.py \
  reports/proveedores/proveedores.ldif \
  reports/proveedores/proveedores-modify.ldif \
  --replace mail
```

| Argument / option | Requirement / behavior |
| --- | --- |
| `input_ldif` | Required positional entry LDIF; existing change records are rejected |
| `output_ldif` | Required positional output; missing parent directories are created |
| `--replace ATTRIBUTE` | Copy all input values into a replace operation; repeat for different attributes |
| `--add ATTRIBUTE` | Copy all input values into an add operation; repeat or combine with replace |

Choose at least one operation and select each attribute only once. Operations
retain command-line order. Names match case-insensitively, including numeric OIDs
and attribute options. DN and LDIF metadata cannot be selected. Use `mail` for
the generated email attribute; `email` is a different name with no alias.

For a source `mail: test_vendor@example.test.idm`, output includes:

```ldif
dn: cn=vendor01,ou=proveedores,ou=accounts,ou=att,o=data
changetype: modify
replace: mail
mail: test_vendor@example.test.idm
-
```

The output begins with `version: 1`. Each operation ends with `-`, and entries
are separated by blank lines. `--replace` replaces directory values; `--add`
requests adding values and may be rejected by IdM if they already exist.

Every selected attribute must exist in **every input entry**; otherwise the
entire conversion fails before replacing output. This matters for optional
attributes such as `CustPndVendor` or enabled-only PANDA attributes. For example,
combine `--replace mail --add CustPndVendor` only when all entries contain both.
Multiple, empty, text, and binary values are copied without inventing defaults.

Input supports optional `version: 1`, comments, CRLF/LF, UTF-8 BOM, folded lines,
and inline plain/Base64 values. DNs and attribute bytes are preserved through
encoding and folding. External URL values, malformed LDIF, unsupported versions,
and repeated DNs are rejected. A version-only export produces version-only
output; a completely empty file is invalid. Output cannot alias the input,
including through links, and is staged before replacement.

## Operations and troubleshooting

### Manual runs and cron

Use the same arguments for manual and scheduled execution. For cron, use absolute
paths for Python, scripts, credentials, input/output files, and logs. Deploy the
shared modules alongside the scripts; use an account that can read credentials
and inputs and write outputs and logs. Create the log directory beforehand.

Example: export users daily at 02:00 in the server's timezone:

```cron
0 2 * * * /usr/bin/python3 /opt/bulk_panda/export_users.py --domain YOUR_REAL_DOMAIN --credentials-file /etc/bulk_panda/credentials.json --output /var/lib/bulk_panda/reports/users.csv >> /var/log/bulk_panda/users.log 2>&1
```

Adjust every path and the hostname for your server. Exporter progress goes to
stderr; completion counts and paths go to stdout. If scheduling dependent
conversions, run them only after their exports succeed. Avoid overlapping jobs
writing the same reports. Real user data, credentials, and generated provisioning
files should stay outside version control.

### Exit codes and file handling

| Code | Meaning |
| --- | --- |
| `0` | Completed; Proveedores conversion may still have reported skips or unresolved managers |
| `1` | Authentication, request, input, validation, or write failure |
| `2` | Invalid command-line arguments |
| `3` | Profile resources/roles converter only: no output flag selected |

The status updater also returns 1 when any operation is failed or unknown;
its report distinguishes those outcomes from HTTP successes.
The data updater also returns 1 when any account is skipped because of blank
selected values, or when an operation is failed or unknown.

Successful runs overwrite selected outputs. Profile CSV, catalog XML, and
approver XML converters require existing output directories. Exporters, both account
updaters, Proveedores/attribute conversion, and modify-LDIF conversion create their output
directories. Validation failures generally preserve existing reports; filesystem
failures during direct writes can leave partial files. User export and LDIF
tools stage output first, but multiple final replacements are not transactional.
Do not import partial or mixed reports. Both account updaters write and flush
results incrementally, as described in [status partial runs](#status-results-and-partial-runs)
and [data update partial runs](#data-update-results-and-partial-runs).

If a shell reports `--some-option: command not found`, inspect the preceding
line for a missing trailing `\`; the shell may be treating the next option as a
separate command. For API errors, check the real domain, full endpoint overrides,
credentials, and token lifetime. For CSV errors, check the delimiter, exact
headers, encoding, and required values rather than the filename extension.

## Shared Python modules

These are imported helpers, not standalone commands. Keep them with the scripts.

| Module | Used by | Responsibility |
| --- | --- | --- |
| [`catalog_auth.py`](../catalog_auth.py) | All three exporters and both account updaters | Credentials loading, login, HTTPS/hostname validation, and shared authentication options |
| [`panda_user_io.py`](../panda_user_io.py) | User export, both account updaters, Proveedores/attribute conversion, modify-LDIF conversion | CSV/delimiter validation, output alias checks, and staged publication helpers; the account updaters use incremental reporting instead |

## Tests

From the project directory:

```bash
PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -v
```

Tests use synthetic files and simulated API responses; no live API, token, or IdM
connection is required.
