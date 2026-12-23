# Proveedores PANDA attribute additions design

## Intent and agreed behavior

Create a new local Python command that reads application users CSV and generates
modify LDIF for existing Proveedores accounts, adding only `CustApplications`
and `DirXML-Associations`. Select external accounts with normalized status `E`.
No role mapping or IdM manager lookup is needed. Do not connect to the API or IdM.

## Approaches

1. **Dedicated CSV-to-modify-LDIF command (selected).** Requires only username,
   external flag, and status, and emits the two requested attribute additions.
2. **Full provisioning conversion followed by LDIF conversion.** Requires
   unrelated name/email/profile/manager inputs and produces unnecessary account
   and role artifacts. The user approved the dedicated command instead.

## Proposed interface and outputs

```bash
python3 panda_users_to_panda_attributes.py reports/users.csv \
  --output-dir reports/panda-attributes
```

- Positional `users_csv`: UTF-8 CSV with optional BOM and exact required headers
  `username`, `isExternal`, `status`. Allow reordered/extra named columns.
- `--delimiter`: input delimiter, default `tab`; accept the existing CSV options.
- `--output-dir`: default current directory; create missing directories.
- `--output-delimiter`: review CSV delimiter, default `tab`.
- Outputs: `proveedores-panda-attributes.ldif` and `revisionAtributosPanda.csv`.
  Valid reruns overwrite both outputs after validation and staging.

## Selection and validation

- Normalize `isExternal` by stripping whitespace and case-folding. `true`/`1`
  select external candidates; `false`/`0` exclude internal accounts. Other/blank
  values fail the whole run before output replacement.
- External candidates require a nonblank, control-free, valid Unicode username.
  Preserve original username spelling and all spaces; do not trim or normalize
  the value used in DNs or associations. Ignore unused columns completely.
- Normalize status by stripping and uppercasing. `E` is eligible; `D` is excluded
  and recorded for review. Blank/other status skips that account with a review
  reason rather than stopping other accounts.
- Detect duplicate external usernames case-insensitively after valid-status
  validation. Exact consumed data with equivalent normalized statuses is
  consolidated and recorded as `duplicate_ignored`. Conflicting username spelling
  or E/D status for the same case-insensitive username fails before replacing
  outputs. Ignore differences in unused columns.
- Preserve first-occurrence input order for generated records. Do not check role
  mapping, manager, firstname, lastname, email, vendor code, or existing IdM state.
- Reject malformed CSV, missing/duplicate/blank headers, mismatched row sizes, and
  output/input or output/output path aliases, including links.

## LDIF records

Begin with `version: 1`, then one modify record per eligible unique account:

```ldif
dn: cn=<escaped username>,ou=proveedores,ou=accounts,ou=att,o=data
changetype: modify
add: CustApplications
CustApplications: PANDA
-
add: DirXML-Associations
DirXML-Associations: cn=MID-PANDA,cn=DriverSet1,ou=idm,ou=services,o=system#1#<original username>
-
```

Reuse existing Proveedores DN constants/escaping and LDIF serialization helpers.
Serialize Unicode and special values using Base64 where required, fold long
lines, and separate records with blank lines. Do not create accounts or emit
other attributes, deletes, or replaces. Both additions always occur together.
LDAP add semantics apply: the eventual importer may reject values already
present. The script neither reads IdM nor makes the import idempotent.

## Review, summary, and publication

Review headers: `sourceRow,username,status,action,reason`, using the configured
delimiter and UTF-8. Source rows count logical data records starting at 1. Record
disabled accounts, invalid statuses, and ignored duplicates. Internal accounts
are counted but do not produce review rows. No eligible accounts yields a
version-only LDIF and any review records; no issues yields a header-only review.

Print application/internal/external/eligible/disabled/invalid-status/duplicate
counts and output paths. Exit 0 when files are generated (including reported
exclusions), 1 for input/validation/write errors, and 2 for invalid CLI arguments.

Prepare and stage both documents before replacement using the shared publishing
helper. Existing outputs survive input/validation/staging failures. Final
replacement is not a two-file transaction; rerun successfully before importing
if a replacement fails. No live calls or updates are part of generation.

## Constraints and verification

Use Python 3.9+ and the standard library. Work in the current session on main.
Preserve existing commands and unrelated edits. Add README/script-reference
documentation with an example and the distinction between generation and import.

Use synthetic CSVs only. Test enabled/disabled/internal/invalid-status selection,
duplicate behavior, exact username values and DN escaping, Base64/folding,
required-only input, ignored unused columns, delimiter/BOM handling, both LDIF
add operations and no other changes, review counts, alias checks, old-output
preservation, and empty inputs. Run the full existing suite; do not access live
APIs, IdM, or real report contents.
