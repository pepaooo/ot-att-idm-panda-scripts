# Profile JSON and catalog CSV exporter

Requires Python 3. No packages need to be installed.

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

Run with the credentials file:

```bash
python3 export_profile_catalogs.py --credentials-file /etc/bulk_panda/credentials.json --output-dir reports
```

Each invocation logs in once by POSTing the username/password as JSON to
`https://app.acme.com.mx/apiQA/auth-server/login`. It reads the bearer token from
the response's `Authorization` header and keeps it in memory for the catalog
requests. It does not save or print credentials or tokens. Use `--auth-url` to
override the login endpoint independently of the catalog `--url`. Both endpoints
require HTTPS; redirects are rejected, and each request has a 30-second timeout.
Login failures stop the export before report files are opened.

Alternatively, supply an existing token to skip login:

```bash
python3 export_profile_catalogs.py --token 'YOUR_VALID_TOKEN' --output-dir reports
```

Supply the token itself, without `Bearer `. The script adds the Authorization
header; this mode does not log in or refresh tokens. Command-line arguments
can be visible in shell history and process listings. For interactive Bash use,
you can avoid putting the literal token in shell history:

```bash
read -rsp 'Bearer token: ' profile_token
echo
python3 export_profile_catalogs.py --token "$profile_token" --output-dir reports
unset profile_token
```

The default endpoint is
`https://app.acme.com.mx/apiQA/v1/catalogs/profiles`. To override it or the requested
page size:

```bash
python3 export_profile_catalogs.py --credentials-file /etc/bulk_panda/credentials.json \
  --url 'https://app.acme.com.mx/apiQA/v1/catalogs/profiles' \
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
/usr/bin/python3 /opt/bulk_panda/export_profile_catalogs.py --credentials-file /etc/bulk_panda/credentials.json --output-dir /var/lib/bulk_panda/reports
/usr/bin/python3 /opt/bulk_panda/export_vendor_catalog.py --credentials-file /etc/bulk_panda/credentials.json --output-dir /var/lib/bulk_panda/reports
```

Example crontab entries (daily at 02:00 and 02:15 in the server's timezone):

```cron
0 2 * * * /usr/bin/python3 /opt/bulk_panda/export_profile_catalogs.py --credentials-file /etc/bulk_panda/credentials.json --output-dir /var/lib/bulk_panda/reports >> /var/log/bulk_panda/profiles.log 2>&1
15 2 * * * /usr/bin/python3 /opt/bulk_panda/export_vendor_catalog.py --credentials-file /etc/bulk_panda/credentials.json --output-dir /var/lib/bulk_panda/reports >> /var/log/bulk_panda/vendors.log 2>&1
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
python3 export_vendor_catalog.py --credentials-file /etc/bulk_panda/credentials.json \
  --short-name-from-cve --output-dir reports
```

The default URL is `https://app.acme.com.mx/apiQA/v1/catalogs/vendors`. To specify
an endpoint explicitly:

```bash
python3 export_vendor_catalog.py --credentials-file /etc/bulk_panda/credentials.json \
  --url 'https://app.acme.com.mx/apiQA/v1/catalogs/vendors' \
  --short-name-from-cve --output-dir reports
```

`--short-name-from-cve` is the explicit temporary workaround while the API does
not supply `shortName`. It fills every output `shortName` with that vendor's exact
`cve`, overriding any API `shortName` value. There is no automatic fallback.

Once the API supplies real short names, **remove the flag**:

```bash
python3 export_vendor_catalog.py --credentials-file /etc/bulk_panda/credentials.json --output-dir reports
```

Without the flag, every record must contain a real nonblank string `shortName`;
missing, null, empty, whitespace-only, or invalid values stop the export before
either report is replaced. The actual string is used without trimming it.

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
cause an error. `cve`, `name`, and effective `shortName` must be nonblank strings;
`businessName` must be a string or null. Original names are validated before
trimming; invalid XML characters are rejected rather than silently removed.
HTTP/network/response-validation failures preserve existing
reports. Successful exports overwrite both files. Disk-write failures can leave
partial outputs because the two writes are not a single transaction.

Exit codes are 0 for success, 1 for request/validation/write errors, and 2 for
invalid arguments. The full unittest command above also checks vendor export
using simulated API responses; no live token is required for tests.
