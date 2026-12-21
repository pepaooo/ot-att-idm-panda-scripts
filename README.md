# Profile JSON and catalog CSV exporter

Requires Python 3. No packages need to be installed.

For application accounts, see [Users export and Proveedores provisioning](#users-export-and-proveedores-provisioning).

Copy `credentials.example.json` to a location outside the checkout, such as
`/etc/bulk_panda/credentials.json`, and replace its placeholders:

```json
{
  "username": "user",
  "password": "REPLACE_WITH_REAL_PASSWORD"
}
```

Keep this file readable only by the account running the exporters:

```bash
chmod 600 /etc/bulk_panda/credentials.json
```

Run with your real server hostname and the credentials file:

```bash
python3 export_profile_catalogs.py --domain YOUR_REAL_DOMAIN --credentials-file /etc/bulk_panda/credentials.json --output-dir reports
```

Replace `YOUR_REAL_DOMAIN` with the real hostname, without `https://` or a path
(for example, `server.example.org` or `server.example.org:8443`). `--domain` uses
HTTPS and sets the host for both login and catalog requests, preserving the
`/apiQA` paths. The built-in `app.acme.com.mx` host is a fictitious placeholder;
pass `--domain` for actual server runs. Omitting it retains the old defaults.
Explicit `--auth-url` and `--url` take precedence over `--domain` for their
respective endpoints; use these when the service paths also differ.

Each invocation logs in once by POSTing the username/password as JSON to
`https://YOUR_REAL_DOMAIN/apiQA/auth-server/login`. It reads the bearer token from
the response's `Authorization` header and keeps it in memory for the catalog
requests. It does not save or print credentials or tokens. Use `--auth-url` to
override the login endpoint independently of the catalog `--url`. Both endpoints
require HTTPS; redirects are rejected, and each request has a 30-second timeout.
Login failures stop the export before report files are opened.

Alternatively, supply an existing token to skip login:

```bash
python3 export_profile_catalogs.py --domain YOUR_REAL_DOMAIN --token 'YOUR_VALID_TOKEN' --output-dir reports
```

Supply the token itself, without `Bearer `. The script adds the Authorization
header; this mode does not log in or refresh tokens. Command-line arguments
can be visible in shell history and process listings. For interactive Bash use,
you can avoid putting the literal token in shell history:

```bash
read -rsp 'Bearer token: ' profile_token
echo
python3 export_profile_catalogs.py --domain YOUR_REAL_DOMAIN --token "$profile_token" --output-dir reports
unset profile_token
```

With `--domain`, the profiles endpoint is
`https://YOUR_REAL_DOMAIN/apiQA/v1/catalogs/profiles`. To override the full URL or
the requested page size:

```bash
python3 export_profile_catalogs.py --domain YOUR_REAL_DOMAIN --credentials-file /etc/bulk_panda/credentials.json \
  --url 'https://YOUR_REAL_DOMAIN/apiQA/v1/catalogs/profiles' \
  --page-size 100 --output-dir reports
```

The script starts at page zero and follows `number`, `totalPages`, and `last`
metadata through all pages. Each request has a 30-second timeout. HTTPS is required;
redirects are rejected. If the service redirects, pass its final HTTPS endpoint
explicitly. An expired token stops the export; rerun to log in again (or supply
a fresh token when using `--token`). There are no automatic retries or refreshes.

For server use, deploy `catalog_auth.py` alongside both exporter scripts.
Manual runs and cron use the same options. For example, with the project installed
in `/opt/bulk_panda` and a writable report directory:

```bash
/usr/bin/python3 /opt/bulk_panda/export_profile_catalogs.py --domain YOUR_REAL_DOMAIN --credentials-file /etc/bulk_panda/credentials.json --output-dir /var/lib/bulk_panda/reports
/usr/bin/python3 /opt/bulk_panda/export_vendor_catalog.py --domain YOUR_REAL_DOMAIN --credentials-file /etc/bulk_panda/credentials.json --output-dir /var/lib/bulk_panda/reports
```

Example crontab entries (daily at 02:00 and 02:15 in the server's timezone):

```cron
0 2 * * * /usr/bin/python3 /opt/bulk_panda/export_profile_catalogs.py --domain YOUR_REAL_DOMAIN --credentials-file /etc/bulk_panda/credentials.json --output-dir /var/lib/bulk_panda/reports >> /var/log/bulk_panda/profiles.log 2>&1
15 2 * * * /usr/bin/python3 /opt/bulk_panda/export_vendor_catalog.py --domain YOUR_REAL_DOMAIN --credentials-file /etc/bulk_panda/credentials.json --output-dir /var/lib/bulk_panda/reports >> /var/log/bulk_panda/vendors.log 2>&1
```

Adjust these absolute paths for your server and create the log directory with
write access for the cron account. The account must also be able to read the
credentials and write the reports. No interactive input is needed. Progress goes
to stderr and completion details to stdout. Exit codes are 0 for success, 1 for
credential-file/login/export failures, and 2 for invalid command-line arguments.
Use exactly one of `--credentials-file` and `--token`. Real credentials belong
outside the checkout; the example file contains placeholders only.

The output directory contains:

- `profiles.json`
- `templates.csv`
- `areas.csv`
- `levels.csv`

`profiles.json` is a single document shaped as `{"content": [...]}` containing
every profile from every page. All record fields, nested values, duplicates, and
retrieval order are preserved. Page-level pagination metadata is omitted. JSON is
indented UTF-8 with Unicode characters preserved; an empty result is
`{"content": []}`. This file can serve as input to a future processing script.

The three CSVs are generated from the same combined content in memory; the JSON
file is not reread during this run. Each CSV has exactly the columns `name,key`.
Unique `(name, key)` pairs are
collected independently across all profiles and sorted by name, then key. Different
names sharing a key and different keys sharing a name are retained. String keys
such as `023` are preserved; spreadsheet software may require importing the key
column as text. Files use UTF-8 and standard CSV quoting for commas, quotes, and
newlines. Empty catalogs produce headers only. The default output directory is
the current directory.

Existing JSON and CSV reports are overwritten after all pages have been fetched
and every catalog record validated. API, network, or data-validation errors leave
all existing reports untouched. A disk
or permissions failure during writing can leave partially written reports; the
four files are not replaced as a single transaction. Results also depend on the
API remaining consistent while pages are fetched.

Progress is shown automatically while running: each requested page (starting at
zero), each received page with valid pagination, its profile count, and the running total.
These messages go to standard error and are flushed immediately, so they remain
visible while the next request is in progress. A request can wait up to 30 seconds
before reporting a timeout. Tokens, headers, and response bodies are not printed.

The script prints the JSON path and full profile count, then each CSV path and
its unique pair count, followed by `Export completed successfully.` only after all
four files are written. Exit status is 0
for success, 1 for request/data/write failures, and 2 for invalid arguments.

Run local tests (simulated API responses, no token or network required):

```bash
python3 -m unittest discover -s tests -v
```

## Convert PANDA profiles into IdM CSVs

`panda_profiles_to_resource_csv.py` reads the combined `profiles.json` locally.
It does not call the API or need a token. Use the same four output flags as the
Salesforce converter, individually or together:

```bash
python3 panda_profiles_to_resource_csv.py reports/profiles.json \
  --generaRecursos reports/panda_resources.csv \
  --genereRoles reports/panda_roles.csv \
  --generaAsociaciones reports/panda_associations.csv \
  --generaMapeoRol10 reports/panda_role10_mapping.csv
```

Output directories must already exist. The resource, role, and association CSVs
have 13, 12, and 12 columns respectively, without headers. The mapping has three
columns with the header `"Name","Id","DN"`. All fields are quoted and files use
UTF-8. Each selected file's path and data-row count are printed after it is written.

Only combinations present in `content` are processed. For template key `6`, area
key `HORUS`, and level key `ULAVP`, the converter uses:

- Role and resource CN: `PANDA-6-HORUS-ULAVP`.
- Metadata `ID`: `6-HORUS-ULAVP`.
- Metadata `ID2`: the three names joined by hyphens, such as `Horus User-Horus Access-AVP`.
- Category for resources and roles: `panda-perfil`.
- Resource permission DN: `cn=Permission,cn=MID-PANDA,cn=DriverSet1,ou=idm,ou=services,o=system`.
- Association target: `cn=PANDA-Permission-DRS,cn=ResourceDefs,cn=RoleConfig,cn=AppConfig,cn=User Application Driver,cn=DriverSet1,ou=idm,ou=services,o=system`.

Roles use the existing `cn=Level10,cn=RoleDefs,...` base, and resources use the
existing `cn=ResourceDefs,...` base from the Salesforce reference. Associations
link each role to the shared `PANDA-Permission-DRS` resource with its combination's
metadata. They do not link to the individually generated resource DN.

Resource and association metadata fields retain the reference's legacy format:

```text
"{\"ID\":\"6-HORUS-ULAVP\",\"ID2\":\"Horus User-Horus Access-AVP\"}"
```

This field uses backslash escaping; other fields use standard CSV doubled quotes.
Generic CSV parsers configured for ordinary CSV quoting may not decode this mixed
format correctly. Quotes, backslashes, and newlines inside metadata names are
JSON-escaped before the outer escaping is applied. Original names remain in
metadata, descriptions, and mapping rows. Resource and role display names remove
the same punctuation as the Salesforce reference (`* + ~ = / \\ # " , ;`).

Exact duplicate key/name combinations are skipped in first-occurrence order.
Different names for the same key triple or different triples yielding the same
joined ID cause an error. Keys retain leading zeroes. CNs longer than 64 characters
or containing unsafe DN characters are rejected rather than truncated.

The entire input and every selected output path are checked before files are
opened for writing. Missing or empty fields, malformed input, conflicting data,
and output paths aliasing the input or another output cause an error without
replacing existing outputs. Empty `content` produces empty resource/role/association
files and a header-only mapping. Valid runs overwrite selected outputs; disk-write
failures may leave partial files because writes are not a multi-file transaction.

Exit status is 0 for success, 1 for input/path/write errors, 2 for invalid CLI
arguments, and 3 if no output flag is supplied. The test command above checks both
the API exporter and this converter.

## Convert PANDA catalogs into XML mapping tables

`panda_catalogs_to_xml.py` requires Python 3.9 or newer and no additional packages.
It accepts any subset of the three catalog CSVs. To convert all three:

```bash
python3 panda_catalogs_to_xml.py \
  --templates reports/templates.csv \
  --areas reports/areas.csv \
  --levels reports/levels.csv
```

This creates the following files in the **current directory**:

- `MT-Catalogo-templates.xml`
- `MT-Catalogo-area.xml`
- `MT-Catalogo-level.xml`

To convert only templates and choose an output path:

```bash
python3 panda_catalogs_to_xml.py \
  --templates reports/templates.csv \
  --templates-output reports/custom-templates.xml
```

Use `--areas-output` and `--levels-output` for the other overrides. An output
override requires its corresponding input. Output directories must already exist.

Each file is a UTF-8 XML 1.0 document with tab indentation and this structure:

```xml
<?xml version="1.0" encoding="UTF-8"?>
<mapping-table>
	<col-def name="id" type="nocase" />
	<col-def name="name" type="nocase" />
	<row>
		<col>14</col>
		<col>Admin User</col>
	</row>
</mapping-table>
```

CSV `key` maps to the first (`id`) column and CSV `name` to the second (`name`)
column, regardless of CSV header order. Values, row order, duplicates, and leading
zeroes are preserved. XML special characters are escaped automatically. UTF-8 CSV
with or without a BOM, quoted commas, and quoted newlines are supported. A
header-only catalog produces both column definitions and no rows.

Headers must be unique and include `name` and `key`; extra named columns are
ignored. Malformed CSV, inconsistent field counts, blank required values, and
characters forbidden by XML 1.0 cause an error. Every selected input and output
path is validated before writing; outputs cannot alias any selected input or
another output. Input/validation/path failures leave existing XMLs untouched.
Successful conversions overwrite selected outputs and print their paths and row
counts. Disk-write failures can leave partial files; writes are not a multi-file
transaction.

Exit status is 0 for success, 1 for conversion/write failures, and 2 for invalid
CLI arguments. The test command above also checks this converter.

## Build the PANDA Level 10 approvers mapping

`panda_roles10_to_mapping_xml.py` joins the second-approver file to the generated
Level 10 role lookup by **Id** and writes the IdM workflow mapping table:

```bash
python3 panda_roles10_to_mapping_xml.py \
  reports/panda_role10_approvers_mapping.csv \
  reports/MT-PANDA-Role10-Approvers.xml \
  --perfilMapeo reports/panda_role10_mapping.csv
```

The approvers input has `Name`, `Id`, `Grupo IDM` headers and is **tab-separated**
by default. The role lookup has `Name`, `Id`, `DN` headers and is always
comma-separated. For another approvers delimiter, add `--delimiter comma`,
`--delimiter tab`, or a single character such as `--delimiter ';'`.

The output is UTF-8 XML 1.0 with a `mapping-table` root, tab indentation, and four
`nocase` columns:

| Column | Value |
| --- | --- |
| `DN de perfil` | Role lookup `DN` for the approver row's `Id` |
| `Primer aprobador` | `Gerente o nivel superior` |
| `Segundo aprobador` | Approver row's `Grupo IDM` |
| `Tercer aprobador` | `#NOT_REQUIRED#` |

IDs are matched exactly after trimming surrounding whitespace; leading zeroes
are retained. Names are descriptive, so different names across the two files do
not prevent a matching ID from joining. The supplied DN is used directly.
Approver input order is preserved; unused lookup roles are allowed. Identical
repeated IDs within an input are consolidated; different required values for the
same ID cause an error. A header-only approvers file produces four column
definitions and no rows.

The converter accepts UTF-8 with optional BOM, reordered headers, and additional
named columns. Required fields must be nonblank. Malformed CSV, conflicting
duplicates, missing referenced IDs, invalid XML text, and output paths aliasing
either input are rejected before opening the XML for writing. Existing output
is preserved on validation failure. The output directory must already exist;
successful runs overwrite the selected file. A filesystem write failure can
leave a partial XML. Role and group DNs are not checked against a live directory.

The script prints unique input mapping counts and the written XML path/row count.
It requires Python 3.9+ without extra packages. Exit codes: 0 success, 1
conversion/write error, 2 invalid CLI arguments. The full test command above also
checks this converter.

## Export the PANDA vendors catalog

`export_vendor_catalog.py` fetches the vendors catalog once and generates CSV and
XML from the same response. Python 3.9+ is required; no extra packages are needed.

```bash
python3 export_vendor_catalog.py --domain YOUR_REAL_DOMAIN --credentials-file /etc/bulk_panda/credentials.json \
  --short-name-from-cve --output-dir reports
```

With `--domain`, the vendors URL is
`https://YOUR_REAL_DOMAIN/apiQA/v1/catalogs/vendors`. To specify a full endpoint
explicitly:

```bash
python3 export_vendor_catalog.py --domain YOUR_REAL_DOMAIN --credentials-file /etc/bulk_panda/credentials.json \
  --url 'https://YOUR_REAL_DOMAIN/apiQA/v1/catalogs/vendors' \
  --short-name-from-cve --output-dir reports
```

`--short-name-from-cve` is the explicit temporary workaround while the API does
not supply `shortName`. It fills every output `shortName` with that vendor's exact
`cve`, overriding any API `shortName` value. There is no automatic fallback.

Once the API supplies real short names, **remove the flag**:

```bash
python3 export_vendor_catalog.py --domain YOUR_REAL_DOMAIN --credentials-file /etc/bulk_panda/credentials.json --output-dir reports
```

Without the flag, a nonblank API `shortName` string is used without trimming it.
An explicit `shortName: null` produces an empty CSV cell and an empty XML column
(`<col />`). Missing, empty-string, whitespace-only, or invalid values stop the
export before either report is replaced. There is no automatic fallback to cve;
`--short-name-from-cve` still overrides shortName with cve for every vendor.

Authentication uses the same credentials-file login as the profile exporter
above, including `--auth-url` and the optional `--token` alternative. This API is not
paginated: the script makes one GET request without adding page/size parameters.
HTTPS is required, redirects are rejected, and the request timeout is 30 seconds.
An expired token stops the export; rerun to log in again, or supply a fresh token
when using `--token`.

The requested output directory is created if necessary and contains:

- `vendors.csv`: UTF-8 CSV with exactly `cve,name,shortName,businessName` columns. JSON null
  business names become empty cells; an empty string also produces an empty cell.
- `MT-Catalogo-vendors.xml`: UTF-8 XML with the `mapping-table` root, three `nocase`
  columns (`id`, `name`, `shortName`), and one row per vendor: `cve`, trimmed `name`,
  then the resolved `shortName`.

Both reports trim leading and trailing whitespace from `name`, so
`" UPI SOLUCIONES SA DE CV"` becomes `"UPI SOLUCIONES SA DE CV"`. Interior whitespace
is preserved, including repeated spaces and interior newlines. The `cve`, actual
`shortName`, and `businessName` strings retain their original values, including
boundary spaces, Unicode, leading zeroes, quotes, and multiline values. The input
records are not mutated. Record order and duplicates are preserved; no sorting or
business-name substitution is performed. CSV quoting and XML escaping handle
punctuation automatically. Other object fields are ignored. An empty response
array produces the four-column CSV header and three XML column definitions with
no rows in either mode.

The default output directory is the current directory. Progress appears
immediately on standard error: request start, followed by the validated vendor
count. Written paths and row counts appear on standard output, followed by
`Export completed successfully.` only after both reports are written. The token,
headers, and response body are not printed.

The entire response is validated before reports are opened. Invalid JSON, missing
fields, wrong types, invalid Unicode/XML characters, and aliased output files
cause an error. `cve` and `name` must be nonblank strings; `shortName` must be a
nonblank string or explicit null (represented as an empty cell unless the cve
override is selected). `businessName` must be a string or null. Original names are validated before
trimming; invalid XML characters are rejected rather than silently removed.
HTTP/network/response-validation failures preserve existing
reports. Successful exports overwrite both files. Disk-write failures can leave
partial outputs because the two writes are not a single transaction.

Exit codes are 0 for success, 1 for request/validation/write errors, and 2 for
invalid arguments. The full unittest command above also checks vendor export
using simulated API responses; no live token is required for tests.

## Users export and Proveedores provisioning

These two scripts require Python 3.9+ and the standard library only. Deploy
`catalog_auth.py` and `panda_user_io.py` alongside them. The exporter calls the
application API; the converter reads local files and never connects to IdM.

First export **all application users**, including internal users:

```bash
python3 export_users.py \
  --domain YOUR_REAL_DOMAIN \
  --credentials-file /etc/bulk_panda/credentials.json \
  --page-size 100 --output reports/users.csv
```

Replace `YOUR_REAL_DOMAIN` with a hostname, optionally including `:port`, without
a scheme or path. Authentication is the same as the catalog exporters above:
one login per invocation, response-header bearer token, HTTPS, no redirects,
30-second timeout, and no credential/token logging. `--token` is an alternative
to `--credentials-file`; `--auth-url` and `--url` override the full login and
users endpoint URLs independently of `--domain`. The users endpoint path defaults
to `/apiQA/v1/users`; the built-in `app.acme.com.mx` host is a placeholder.

To export a subset, specify `--status E` or `--status D`,
`--is-external true` or `--is-external false`, or both:

```bash
python3 export_users.py \
  --domain YOUR_REAL_DOMAIN \
  --credentials-file /etc/bulk_panda/credentials.json \
  --status E \
  --is-external false \
  --output reports/users-internal.csv
```

This requests `/apiQA/v1/users?status=E&isExternal=false&page=0&size=100`
on the first page, then retains the same filters for subsequent pages. Use only
`--status E` to filter by status alone, or only `--is-external false` to filter by
internal users alone. With neither flag, no extra filters are added. Values
accept surrounding whitespace and mixed case and are normalized to `E`/`D` and
`true`/`false`. Invalid values stop before login or output operations. Explicit
`false` is a filter value, distinct from leaving `--is-external` unspecified.

Explicit filter flags override all matching occurrences of `status` or
`isExternal` in a custom `--url`. Unspecified filters and all other query values,
including repeated or blank values, are preserved. Filtering happens in the API;
the exporter writes all returned records without further local filtering.

The exporter always starts at page zero. `--page-size` defaults to 100 and accepts
1–100. Existing page/size query parameters are replaced. Duplicate JSON keys and
nonfinite JSON constants are rejected.
The script collects and validates all pages in memory, discovers
all user fields, then stages and replaces the output. Request, pagination, or
serialization failures leave the previous CSV intact. It does not retry or resume.
The default output is `users.csv`; missing parent directories are created.

The CSV is UTF-8 with a header row and tabs by default. Set `--delimiter comma`
or `--delimiter ';'` to change it. Standard CSV quoting preserves delimiters,
quotes, and embedded line breaks. Headers begin with:

```text
id, username, firstname, lastname, email, status, isExternal, managerUsername,
expirationDate, lastAccess, createdOn, template.name, template.key, area.name,
area.key, level.name, level.key
```

The list above shows header names, not the file's actual delimiter. Profile
fields use those six flattened names without the `profile.` prefix. Other nested
objects use dotted paths; extra fields discovered on any page follow the known
columns in sorted order. Arrays and empty objects become compact JSON cells.
Ambiguous or blank flattened names fail the export. Booleans become `true`/`false`,
numbers use JSON notation, and null/missing values become empty cells. Empty
strings, nulls, and missing values cannot be distinguished in this CSV. Envelope
pagination metadata is not exported as account data. User order and duplicates
are preserved; no filtering happens in this step.

Next prepare the profile role mapping using the existing profiles converter
(or provide an equivalent UTF-8 CSV with `Id` and `DN` headers):

```bash
python3 panda_profiles_to_resource_csv.py reports/profiles.json \
  --generaMapeoRol10 reports/panda_role10_mapping.csv
```

Generate the provisioning files:

```bash
python3 panda_users_to_proveedores.py reports/users.csv \
  --role-mapping reports/panda_role10_mapping.csv \
  --idm-users idm_allusers_12Dic26.csv \
  --output-dir reports/proveedores
```

To include external accounts without a mapped profile in the LDIF, add
`--include-unmapped-users`:

```bash
python3 panda_users_to_proveedores.py reports/users.csv \
  --role-mapping reports/panda_role10_mapping.csv \
  --idm-users idm_allusers_12Dic26.csv \
  --output-dir reports/proveedores --include-unmapped-users
```

These unmapped accounts are excluded from **both** role-assignment files and
recorded in the review CSV. Without the flag, they are excluded from the LDIF
as well.

The input may come from another application export: the converter uses **header
names**, and allows reordered or extra columns. Required application headers are
`username`, `firstname`, `lastname`, `email`, `isExternal`, `managerUsername`,
`template.key`, `area.key`, `level.key`, and `status`. Profile display names,
dates, and other columns are unused by this converter. External candidates
need nonblank username, first name, last name, and email. Unrecognized/blank
`isExternal`, malformed required account data, or conflicting usernames stop the
run before replacing outputs. Duplicate identical account data is collapsed and
reported, ignoring differences in unused columns. Usernames are compared without
case sensitivity to detect conflicts, but their original spelling is preserved.
An optional `cve_vendor` column populates LDIF `CustPndVendor` for each included
account. Missing, empty, or whitespace-only values omit the attribute. Nonblank
values are preserved exactly as text, including leading zeroes and Unicode;
they come only from the application users CSV. Conflicting vendor values for a
duplicate username stop conversion under the existing duplicate-account rule.
Application status is normalized by stripping surrounding whitespace and
converting to uppercase: `E` enables login (`loginDisabled: FALSE`), while `D`
disables it (`loginDisabled: TRUE`). Blank or other status values skip only the
affected external account from the LDIF and both assignment files and produce a
review row; other accounts continue. A missing `status` header stops conversion
before replacing outputs. Equivalent normalized statuses can be deduplicated;
conflicting E/D values for the same username stop conversion.

Input controls:

| Option | Default | Purpose |
| --- | --- | --- |
| `--delimiter` | `tab` | Application users CSV delimiter |
| `--role-delimiter` | `comma` | Profile role mapping delimiter |
| `--idm-delimiter` | `tab` | IdM identities delimiter |
| `--output-delimiter` | `tab` | Both assignment CSVs and review CSV delimiter |
| `--idm-encoding` | `utf-8-sig` | Explicit IdM input encoding |
| `--include-unmapped-users` | off | Include unmapped users in LDIF only |
| `--omit-panda-attributes` | off | Omit both `CustApplications` and `DirXML-Associations` from LDIF |
| `--email-prefix TEXT` | empty | Literal text before the complete LDIF email address |
| `--email-suffix TEXT` | empty | Literal text after the complete LDIF email address |

Delimiter options accept `tab`, `comma`, or one character other than newline,
NUL, or double quote (reserved for CSV quoting). Large CSV cells are supported,
including unused extra fields. All inputs
default to UTF-8 and accept a UTF-8 BOM. If the IdM export is a known legacy
encoding, use an explicit option such as `--idm-encoding cp1252`; there is no
automatic fallback or replacement of undecodable characters. File names and
extensions do not determine delimiters or encodings.

Use either email option independently, or both together:

```bash
python3 panda_users_to_proveedores.py reports/users.csv \
  --role-mapping reports/panda_role10_mapping.csv \
  --idm-users reports/idm_allusers_12Dic26.csv \
  --output-dir reports/proveedores \
  --email-prefix 'test_' \
  --email-suffix '.disabled'
```

For an application email of `vendor@example.test`, this generates
`mail: test_vendor@example.test.disabled`. The suffix follows the entire address,
including its domain. These options concatenate literal text and retain the
original address text; they do not fully replace or anonymize it. Neither option
parses or normalizes the address. Unicode, punctuation, and spaces are preserved;
control characters and invalid Unicode are rejected before input files are read.
Both defaults are empty, preserving the original email. Only LDIF `mail` is
transformed; source CSVs, account selection, duplicate validation, assignment
files, and review CSVs are unaffected. The application email still needs to pass
its existing validation. Both options also work with `--include-unmapped-users`
and `--omit-panda-attributes`, and transformed values use normal LDIF encoding.

`--role-mapping` requires `Id` and `DN`; the existing `Name` column is ignored.
Join the exact key triple as `template.key-area.key-level.key`, preserving leading
zeroes, then use the mapped DN. No profile DN is fabricated. `--idm-users`
requires `cn` and `dn` and is used **only for manager lookup**. Match application
`managerUsername` to `cn` without case sensitivity and use the matched actual
`dn`. IdM names, surname, status, and every other attribute are ignored. This file
does not filter out application usernames that already exist in IdM. Ambiguous
mapping/manager duplicates, duplicate headers, malformed rows, decoding errors,
or profile-key concatenation collisions stop the run.

The converter selects `isExternal=true` or `1` (case-insensitive, ignoring
surrounding whitespace); `false` or `0` is ignored. A blank profile key or absent
profile mapping **skips the account from the LDIF and both assignment files by
default**. With `--include-unmapped-users`, otherwise-valid accounts with blank
or unmapped keys enter the LDIF only, without either role assignment. No profile
DN is invented, and these accounts do not receive `PANDA-Account` alone.
A missing or unmatched manager **keeps the account**, omits `manager`, and adds
a review row, including for LDIF-only accounts. All outputs retain application
input order after exclusions and deduplication:

| File | Content |
| --- | --- |
| `proveedores.ldif` | One account entry per accepted Proveedores user |
| `asignacionesRolesPerfil.csv` | One profile-role assignment per included account with a mapped profile |
| `asignacionesRolesCuenta.csv` | One `PANDA-Account` role assignment for the same mapped accounts |
| `revisionProveedores.csv` | Skips, omitted managers, and ignored duplicate records |

Both assignment files have the exact headers `cn-role-10` and `member`. Their
member columns match each other in count and order and form an ordered subset
of the LDIF account DNs. Without `--include-unmapped-users`, they match all LDIF
accounts. Account
DNs use `cn=<username>,ou=proveedores,ou=accounts,ou=att,o=data`. Account-role DNs
use `cn=PANDA-Account,cn=Level10,cn=RoleDefs,cn=RoleConfig,cn=AppConfig,cn=User Application Driver,cn=DriverSet1,ou=idm,ou=services,o=system`.

The LDIF uses application values for `cn`, `givenName`, `sn` (lastname), `mail`
(with optional email prefix/suffix), and `fullName` (firstname + a space + lastname). `loginDisabled` comes from the
application status as described above; IdM status is ignored. Fixed values
include the eight specified object classes. By default, enabled accounts
(application status `E`, `loginDisabled: FALSE`) also receive
`CustApplications: PANDA` and exactly one association, including LDIF-only accounts:

```text
DirXML-Associations: cn=MID-PANDA,cn=DriverSet1,ou=idm,ou=services,o=system#1#<username>
```

The association uses the original application username, independently of the
escaping used in its account DN. Disabled accounts (application status `D`,
`loginDisabled: TRUE`) omit both `CustApplications` and `DirXML-Associations`.
They remain in the LDIF and eligible role-assignment files.
`CustPndVendor` is included when the optional
application `cve_vendor` value is nonblank; passwords are omitted.
Add `--omit-panda-attributes` to omit both `CustApplications` and
`DirXML-Associations` from every generated LDIF entry. This option can be combined
with `--include-unmapped-users`; role assignments and review CSVs are unaffected.
It does not suppress `CustPndVendor` when a vendor value is supplied.
The file has `version: 1`, blank-separated entry records, and no `changetype`
directives. DN escaping preserves special characters in usernames. LDIF base64
encoding (`attribute:: ...`) preserves Unicode, line breaks, and other values
requiring encoding; long lines use space-prefixed continuations. Decode/unfold
these values when reviewing rather than interpreting the encoded text literally.

The review CSV headers are `sourceRow`, `username`, `profileId`, `managerUsername`,
`action`, `reason`. Source rows count logical data records starting at 1, even
when fields span several lines. Actions are `skipped`, `ldif_only`,
`manager_omitted`, and `duplicate_ignored`. A skipped profile does not also produce
a missing-manager notice. An invalid status produces a single status-related
skip notice before role/manager resolution. An LDIF-only account with an
unresolved manager gets both `ldif_only` and `manager_omitted` review rows.
No accepted accounts produces assignment headers, an LDIF version header
without entries, and any relevant review rows; no review issues produces a
header-only review file.
The summary distinguishes LDIF accounts, accounts with both role assignments,
LDIF-only accounts, skipped profiles, invalid-status skips, duplicate rows, and
omitted managers. If all included accounts are LDIF-only, both assignment files
contain headers without data rows.

Review these files, then **create the accounts in IdM before importing either
role-assignment file**. The scripts generate files only; success does not mean
IdM accepted the objects or assigned roles. Rerunning the converter overwrites
all four reports after validation and staging. Output/input and output/output
aliases are rejected, including symlinks and hardlinks. Final replacements are
not a multi-file transaction: if replacement fails, reports may contain mixed
versions; rerun successfully before importing any of them.

Both scripts return 0 on completion (including reported skips), 1 on input or
operational failure, and 2 on invalid command-line arguments. The exporter prints
page progress to stderr; both print final counts and paths to stdout. Keep real
users, identity exports, credentials, and generated provisioning files outside
version control. Tests use synthetic data and never call the live API or IdM:

```bash
PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -v
```

## Generate modify LDIF from account LDIF

Use `ldif_to_modify.py` to generate one `changetype: modify` record for every
input entry, selecting which attributes to copy and whether to add or replace
their values. It requires Python 3.9+ and `panda_user_io.py` alongside it.

```bash
python3 ldif_to_modify.py \
  reports/proveedores/proveedores.ldif \
  reports/proveedores/proveedores-modify.ldif \
  --replace mail
```

For an entry with `mail: test_vendor@example.test.idm`, the generated record is:

```ldif
dn: cn=vendor01,ou=proveedores,ou=accounts,ou=att,o=data
changetype: modify
replace: mail
mail: test_vendor@example.test.idm
-
```

The output begins with `version: 1`. Repeat or combine `--replace ATTRIBUTE` and
`--add ATTRIBUTE` to select multiple changes in command-line order:

```bash
python3 ldif_to_modify.py input.ldif modify.ldif \
  --replace mail \
  --add CustPndVendor
```

Every selected attribute must exist in every entry. All its source values are
copied, including multiple values and empty values; no replacement values are
invented. Attribute names match without case sensitivity and may include options
or numeric OIDs. Use `mail` for the email attribute in the generated account
LDIF: `email` is a different name and is not automatically mapped to `mail`.
Select each attribute once. `--replace` replaces its existing directory values;
`--add` requests adding the copied values, so the server may reject values that
already exist. The script only generates a file and never connects to IdM.

The reader accepts optional `version: 1`, comments, CRLF or LF, a UTF-8 BOM,
folded lines, and inline plain/Base64 values. DNs are preserved, and text/binary
attribute bytes are preserved through Base64 encoding and line folding. Input
must contain entry records, not existing change records. External URL values,
malformed LDIF, unsupported versions, or duplicate DNs are rejected. A
version-only empty export generates a version-only output.

Output uses [RFC 2849 modify records](https://www.rfc-editor.org/rfc/rfc2849.txt),
with a `-` terminator after each attribute operation and blank lines between
entries. A missing selected attribute or invalid input stops before replacing
the previous output. The output cannot alias the input, including through links;
publication uses the existing staged-file helper. Missing output directories are
created. Exit codes are 0 for success, 1 for input/output errors, and 2 for invalid
CLI options. Keep the account LDIF and review the generated changes separately.
