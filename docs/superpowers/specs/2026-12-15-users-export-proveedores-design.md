# PANDA users export and Proveedores provisioning files

Status: approved by the user on 2026-12-15 and implemented on main; 129 tests pass.

## Intent and agreed rules

Build two independent Python scripts: export all application users to a CSV,
then convert that CSV into files for creating Proveedores accounts and assigning
their profile and account roles in IdM. The generated files are reviewed and
imported separately; the scripts never write to IdM.

Application data is the sole source for account attributes. The existing IdM
CSV is used only to resolve managers. It must not supply or override names,
email, account status, or any other account data, and is not an account-existence
filter. Omit CustPndVendor entirely for now.

Only application users identified by isExternal are candidates for provisioning.
If a candidate's profile key has no role mapping, omit the account from the LDIF
and both assignment files and record why. Missing or unmatched managers do not
exclude an otherwise valid account: omit manager and record the unresolved
relationship. Generate all three provisioning files from one accepted-account
list, preserving its order.

## Approaches

1. Collect all API pages before writing the users CSV: recommended and selected
   by the user. Follows the existing exporter pattern, permits discovering all
   user fields, and avoids publishing an incomplete export. Uses memory for all
   user records.
2. Stage API pages on disk and make a second pass for CSV generation: considered
   but not selected; uses less memory at the cost of temporary storage and an
   additional pass to discover all columns.

Keep the API exporter and offline converter separate so an equivalent CSV from
another export can be used without calling the API.

## Users exporter: export_users.py

Proposed interface:

```bash
python3 export_users.py --domain REAL_HOST --credentials-file /etc/bulk_panda/credentials.json --output reports/users.csv
```

- Reuse catalog_auth.py and its --credentials-file/--token, --domain, and
  --auth-url behavior. Log in once per invocation and retain the token only in
  memory. Do not introduce another credentials format.
- Default endpoint path: /apiQA/v1/users. Preserve the current fictitious
  app.acme.com.mx host convention; document supplying --domain for real runs.
  --url overrides the complete users endpoint independently of --auth-url.
- --page-size defaults to 100 and accepts integers 1 through 100.
- Always start at page 0, replacing any page/size parameters in --url while
  preserving other query parameters. Continue through the last page.
- Require a JSON object with content as an array of user objects and consistent
  number, totalPages, and last metadata. Reject repeated/wrong page numbers,
  changing totalPages, impossible pagination, malformed JSON, non-object users,
  and empty non-final pages. A valid empty first/last page produces headers only.
  totalElements and the other envelope fields are not user CSV columns.
- HTTPS only, no redirects, 30-second request timeout, no automatic retry or
  resume. Print flushed progress per page and final total; do not print user
  records, credentials, tokens, or response bodies to the console.
- --output defaults to users.csv. Create its parent directory when needed.
- --delimiter defaults to tab; accept tab, comma, or one non-newline delimiter
  character, following the existing CSV tools.

### CSV representation (proposed details)

Use UTF-8, standard CSV quoting, a header row, and one row per API content record.
Do not filter users or deduplicate records in this exporter. Preserve input
order and string values, including leading zeroes and whitespace.

The known columns are emitted in this order:

```text
id username firstname lastname email status isExternal managerUsername expirationDate lastAccess createdOn template.name template.key area.name area.key level.name level.key
```

The spaces above separate column names for readability; the actual separator is
the requested delimiter. profile.template/area/level are flattened to the six
specified headers without the profile prefix. Missing/null profile components
leave those columns empty. Include extra fields discovered on any page, appending
their column names in sorted order. Flatten other nested objects with dot-separated
paths (additional profile fields retain profile.<path>); serialize arrays and
empty objects as compact JSON cells. Reject ambiguous flattened-name collisions
rather than silently overwriting values.

Render booleans as true/false and numbers as their JSON representation. Proposed
null convention: null and absent values become empty CSV cells, as with existing
CSV tools; they are not distinguished from an empty string. This export preserves
user field values in a practical CSV representation, not a lossless JSON snapshot.

Fetch, flatten, and validate all records before publishing the output. Write a
temporary file alongside the destination and replace it only after serialization
succeeds. Reject a destination aliasing the credentials input.

## Offline converter: panda_users_to_proveedores.py

Proposed interface:

```bash
python3 panda_users_to_proveedores.py reports/users.csv --role-mapping reports/panda_role10_mapping.csv --idm-users idm_allusers_12Dic26.csv --output-dir reports/proveedores
```

- users.csv: UTF-8 with optional BOM; --delimiter defaults to tab.
- --role-mapping: existing UTF-8 comma-separated mapping, with Id and DN columns
  required. Its existing Name column is allowed but unused. Optional
  --role-delimiter defaults to comma.
- --idm-users: UTF-8 with optional BOM; cn and dn columns required. Other columns
  are ignored. --idm-delimiter defaults to tab. An explicit --idm-encoding
  defaults to utf-8-sig and permits a known legacy encoding if needed; never
  silently replace undecodable characters or guess an encoding.
- Every input is read by unique exact header names, never by fixed positions.
  Reject missing required headers, duplicate headers, inconsistent row widths,
  invalid CSV, and decoding errors before replacing outputs. Ignore extra columns.
- Required application headers: username, firstname, lastname, email, isExternal,
  managerUsername, template.key, area.key, level.key. Display-name profile
  columns, id, status, dates, and every other application field are unused here.
- Proposed Boolean handling for alternate exports: accept true/false and 1/0,
  case-insensitively with surrounding whitespace ignored. false/0 rows are
  ignored; an unrecognized or blank isExternal value is an input error.

### Candidate validation and joins

These validation choices are proposals for approval, not additional user rules:

- Require nonblank username, firstname, lastname, and email for external
  candidates. Invalid required account values stop conversion before publishing
  any outputs. Preserve the original attribute strings; do not trim names or
  change account spelling. Reject controls in usernames and email. Do not add
  full email-address validation.
- Deduplicate identical candidate rows using only consumed application values.
  Detect usernames case-insensitively; conflicting account data or case variants
  for the same username stop conversion rather than creating ambiguous objects.
  Ignore differences in unused input columns. Report collapsed duplicates.
- Form profileId by joining template.key, area.key, level.key with hyphens,
  preserving the exact keys and leading zeroes. Match mapping Id exactly. Blank
  profile keys count as an unmapped profile and cause a reported skip.
- Read the profile role DN from the mapping; never fabricate it from profileId.
  Identical duplicate Id/DN mapping rows collapse; conflicting DNs for one Id
  are a fatal mapping error. Detect distinct key triples producing the same
  joined profileId and fail rather than assigning an ambiguous role.
- Match a nonblank managerUsername to IdM cn case-insensitively. Use the matched
  row's actual dn as manager. Blank manager values are treated as missing.
  Require nonblank cn/dn; conflicting IdM rows for one case-insensitive cn fail
  conversion rather than guessing. Identical cn/dn duplicates may collapse.
- Check missing profile mapping first; skipped accounts do not additionally
  produce unresolved-manager notices. Manager resolution never uses givenName,
  surname, or loginDisabled from the IdM CSV.

### Outputs and invariant

Create --output-dir (default current directory) and always generate:

1. proveedores.ldif
2. asignacionesRolesPerfil.csv
3. asignacionesRolesCuenta.csv
4. revisionProveedores.csv

Both assignment files use UTF-8, tab delimiters, standard CSV quoting, and exact
headers cn-role-10 and member. Proposed --output-delimiter allows another CSV
delimiter and applies to both assignments and the review file together.

For every accepted account, emit exactly one LDIF entry, one profile-assignment
row, and one account-assignment row. Both member values equal that LDIF entry's
DN. The profile assignment uses the mapped role DN. The account assignment uses:

```text
cn=PANDA-Account,cn=Level10,cn=RoleDefs,cn=RoleConfig,cn=AppConfig,cn=User Application Driver,cn=DriverSet1,ou=idm,ou=services,o=system
```

Verify identical account sets and counts across the three outputs before writing.
Zero accepted accounts produce assignment headers, an LDIF version header with
no entries, and the applicable review rows. Do not invent placeholder accounts.

### LDIF account mapping

Generate version: 1 followed by entry records suitable for an LDIF add/import;
use entry content, without changetype directives. Separate entries with blank
lines. Map attributes as follows:

| Attribute | Source or fixed value |
| --- | --- |
| dn | cn=<escaped application username>,ou=proveedores,ou=accounts,ou=att,o=data |
| cn | application username |
| CustApplications | PANDA |
| fullName | application firstname + one space + application lastname |
| givenName | application firstname |
| sn | application lastname; proposed addition for the included Person class |
| loginDisabled | FALSE, as requested, independent of application status |
| mail | application email |
| manager | resolved IdM DN; omit if missing or unmatched |
| objectClass | CustomUser, DirXML-EntitlementRecipient, inetOrgPerson, ndsLoginProperties, nrfIdentity, organizationalPerson, Person, Top, each on its own line |

No CustPndVendor attribute or placeholder value. Do not infer passwords,
expiration behavior, enablement rules, or other attributes from unused columns.

Escape RDN characters according to RFC 4514 when constructing an account DN.
Use LDIF base64 encoding for attribute values and DNs that need it, including
non-ASCII text and embedded line breaks; preserve the decoded original values.
Do not confuse DN escaping with LDIF encoding. Follow RFC 2849 line folding.
Treat mapping and IdM DNs as existing DN strings, not as raw CN components;
reject blank values and literal control characters rather than inserting them
as new lines. Full validation against the server's custom schema is outside scope.

### Review file

Proposed review headers: sourceRow, username, profileId, managerUsername, action,
reason. sourceRow is the logical data record number, starting at 1 (not a
physical CSV line number for multiline records). Include one row for each skip,
missing/unmatched manager, or collapsed duplicate. Use stable actions skipped,
manager_omitted, and duplicate_ignored with a concise reason. If every account
has a mapping and manager, the review file contains headers only.

### Publishing and errors

Validate all inputs and prepare all output documents from the same accepted list
before opening final paths. Reject output/input aliases and output/output aliases,
including symlinks and hardlinks. Stage all four documents alongside their targets
before replacing finals, so preparation/staging failures leave old outputs intact.
Replacement of multiple files is not a single atomic transaction: replacement
failure can leave mixed versions; report failure without a success message and
instruct the operator to rerun before importing any files.

Use exit 0 for a complete run, including reported skips/manager omissions;
exit 1 for operational/input/validation errors; exit 2 for invalid CLI arguments.
Print counts for application rows, external candidates, accepted accounts,
skipped profiles, duplicate rows, and omitted managers. Success means files were
generated, not that anything was created or assigned in IdM.

## Scope and verification

Use Python 3.9+ standard library only. Keep existing scripts and their report
formats unchanged apart from any strictly necessary shared-helper reuse. Work
in the existing checkout on main, as the user previously requested. Do not commit
real users, identities, tokens, credentials, or generated provisioning files.

Test pagination from page zero, sizes 1/100 and invalid sizes, one login per run,
domain/URL overrides, later-page failure preserving old output, unknown fields,
flattening collisions, empty results, Unicode, CSV quoting, nulls, and Boolean
conversion. Converter fixtures must cover reordered/extra columns, internal users,
missing roles, missing managers, case-insensitive manager lookup using the actual
DN, exact role mapping, leading-zero keys, duplicates/conflicts, malformed CSV,
invalid encoding, aliases, staging/write failures, and zero accepted accounts.
Parse LDIF in tests independently of its serializer, round-trip escaped and
base64 values, and assert member-account equality across all three outputs.
Explicitly verify changing IdM names/email/status cannot affect account attributes.
Run the full repository test suite and CLI help. Use synthetic fixtures only;
no API calls or IdM import is required for tests.

Document both commands and a complete export-then-convert example. Scheduling,
LDAP connectivity, live schema checks, account updates/deletions, and importing
roles or accounts are outside scope. Function decomposition, internal helper
names, temporary filenames, and precise error wording remain builder choices.

## Source references

- https://www.rfc-editor.org/rfc/rfc2849.txt (LDIF serialization)
- https://www.rfc-editor.org/rfc/rfc4514.txt (DN escaping)
- https://www.rfc-editor.org/rfc/rfc4519.txt (Person requires sn and cn)

Repository context: catalog_auth.py provides login/domain handling;
export_profile_catalogs.py provides the existing paginated export pattern;
panda_profiles_to_resource_csv.py produces the Name,Id,DN role mapping.
The supplied identity file has dn/cn headers and is tab-separated; the most
recent inspected copy still contained invalid UTF-8 despite a requested
conversion. Revalidate it at execution time rather than modifying source data.

## Implementation clarifications

Double quote is reserved for CSV quoting and cannot be selected as a delimiter. Duplicate JSON object keys and nonfinite constants are rejected before publication. Flattened headers must be nonblank. CSV reads accommodate large fields and restore the process field limit afterward, allowing extra large exported cells to pass through the offline converter.
