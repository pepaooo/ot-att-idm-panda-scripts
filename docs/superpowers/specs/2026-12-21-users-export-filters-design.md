# Users export API filters

Status: approved by the user on 2026-12-21 and implemented on main; 168 tests pass.

## Intent and approach

Let administrators request users by application status, internal/external type,
or both through export_users.py, without constructing a full endpoint URL.

- Dedicated --status and --is-external options: proposed and approved by the
  user. Provide clear value validation for the two requested API query fields.
- A full query string in --url: already supported and remains available for
  other filters; less convenient for these common cases.
- A generic repeated filter option: unnecessary for the two requested fields;
  not selected.

## Interface and URL rules

Add optional --status E|D and --is-external true|false. Either may be used alone,
or both together. Normalize surrounding whitespace/case to uppercase status and
lowercase Boolean text. Reject other values as CLI errors before authentication,
API requests, or output-file operations. Both default to None (unspecified), so
false is distinct from an omitted external-type filter.

```bash
python3 export_users.py --domain YOUR_REAL_DOMAIN --credentials-file /path/credentials.json --status E --is-external false --output reports/users.csv
```

Send filters to the API as status and isExternal respectively. Apply identical
filters on every page, starting at page 0 and retaining the existing default size
100 and --page-size behavior. Filtering occurs at the API, not locally in CSV
generation. Export all content the API returns through the existing flow.

An explicit CLI filter replaces all existing query occurrences for that same key
in --url, emitting one canonical value. When a flag is absent, leave any matching
query values from --url unchanged. Preserve all other query keys, repeated values,
and blank values. As today, replace page/size from --url with generated pagination.

## Scope and verification

Use the existing Python standard library, authentication, domain/URL options,
pagination checks, CSV representation, and staged output publication. Keep existing
fetch_users callers compatible by adding optional parameters with None defaults.
Work in this session on main, as previously authorized. No live API requests,
local result filtering, new dependencies, or changes to other scripts.

Test status-only, true-only, false-only, combined filters, no flags, normalization,
invalid arguments before any input/network/output action, multi-page propagation,
explicit overrides of duplicate URL keys, and preservation of unmodified URL
filters/queries. Keep existing CSV and failure-preservation regressions green.
Update README and CLI help. Function names and exact safe diagnostic wording
remain builder choices. This is a small change.
