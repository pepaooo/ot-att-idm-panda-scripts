# Catalog exporter authentication

## Intent and scope

Let administrators run both catalog exporters manually or from cron without
obtaining a bearer token themselves. The user selected a credentials file and
requested that the vendor default host become app.acme.com.mx while retaining
the existing --url override. Existing report formats and export options stay as
they are.

## Approaches

- JSON credentials file supplied by path: selected by the user; works for manual
  and unattended runs with the same configuration. Administrators manage file
  permissions and credential rotation.
- Environment variables: considered, but requires configuring the environment
  for each execution context; not selected for this change.
- Interactive prompts: considered, but cannot serve cron without another source;
  not selected.

## Proposed command interface

Both scripts accept --credentials-file PATH. The UTF-8 JSON file contains:

```json
{"username": "user", "password": "REPLACE_WITH_REAL_PASSWORD"}
```

Proposed compatibility choice: keep --token as an alternative for existing
commands. Require exactly one of --credentials-file and --token. No prompts,
implicit credential-file discovery, or environment-variable fallback.

Examples:

```bash
python3 /opt/bulk_panda/export_profile_catalogs.py --credentials-file /etc/bulk_panda/credentials.json --output-dir /var/lib/bulk_panda/reports
python3 /opt/bulk_panda/export_vendor_catalog.py --credentials-file /etc/bulk_panda/credentials.json --output-dir /var/lib/bulk_panda/reports
```

Default catalog URLs:

- Profiles: https://app.acme.com.mx/apiQA/v1/catalogs/profiles
- Vendors: https://app.acme.com.mx/apiQA/v1/catalogs/vendors

Keep --url to override each catalog endpoint. Add --auth-url to override the
default https://app.acme.com.mx/apiQA/auth-server/login independently.

## Authentication and failure behavior

Use a shared standard-library helper so both exporters apply the same rules.
Validate CLI configuration and read the file before making requests. Require a
JSON object with nonblank string username/password fields; preserve credential
values exactly, including password whitespace. Ignore additional fields.

POST a UTF-8 JSON body with username/password and Content-Type application/json
to the authentication endpoint. Require HTTPS, reject redirects, and use the
existing 30-second timeout convention. Accept a successful HTTP response only
when its Authorization header contains a Bearer scheme and a nonempty raw ASCII
token without whitespace or controls. Extract the token from the header, without
requiring or interpreting a JSON response body.

Authenticate once per invocation and keep the token only in memory. Reuse it for
all catalog requests. No token caching, automatic retries, or refresh after an
expired token. Authentication, credential-file, or catalog-request failures stop
the run before reports are opened. Report safe errors without credentials,
tokens, headers, response bodies, or tracebacks. Retain exit codes 0 for success,
1 for operational failures, and 2 for invalid CLI arguments.

## Operations and verification

Document a placeholder credentials template, recommend keeping real credentials
outside the checkout with owner-only access (chmod 600), and provide manual and
cron examples using absolute script, credential, output, and log paths. Do not
create or commit real credentials or install a cron entry.

Test using simulated responses: the login POST and JSON payload, header token
extraction, credential validation, authentication failures, no secret disclosure,
no report changes on login failure, both exporters' login-to-export flow, existing
--token compatibility, --url/--auth-url overrides, and the vendor default host.
Run the existing test suite to check report behavior. No live login is required.

This is a small change. Exact helper organization, safe error text, and test
fixtures are implementation choices; additional credential sources, scheduling,
and report changes are outside scope.
