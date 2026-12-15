# Proveedores account scenarios

Status: approved by the user on 2026-12-15 and implemented on main; 137 tests pass.

## Intent and scope

Extend panda_users_to_proveedores.py so an administrator can optionally generate
unmapped external accounts for later role assignment, link every generated account
to the PANDA driver, and preserve application enablement status. Continue working
in the current session on main, as previously requested. No changes to the API
exporter, live IdM operations, or input credential handling are needed.

## Approaches

- Optional --include-unmapped-users Boolean flag: proposed and accepted in the
  conversation. Keeps existing skip behavior by default and adds the requested
  LDIF-only mode without changing existing command lines.
- A policy option such as --unmapped-users skip|ldif-only: considered but not
  selected; adds no useful choice beyond the accepted Boolean flag.

## Account and assignment selection

Without --include-unmapped-users, blank profile keys or a missing profile Id in
the role mapping continue to exclude the account from all provisioning outputs.

With --include-unmapped-users, an otherwise-valid external account with blank
profile keys or no matching profile role is included in proveedores.ldif but
excluded from both asignacionesRolesPerfil.csv and asignacionesRolesCuenta.csv.
Never fabricate a profile DN or assign PANDA-Account alone to that account.

Both assignment files retain matching member sets and order. Those members must
be a subset of the LDIF account DNs; mapped accounts still receive one row in
each assignment file. Default mode retains equality across all three outputs.

Resolve managers for all accounts included in the LDIF, including LDIF-only
accounts. Continue omitting missing/unmatched managers and reporting them.

## Application status

Require a status header in the application CSV. It is already supplied by the
users exporter. Read it only from the application data, never from IdM.

- E generates loginDisabled: FALSE.
- D generates loginDisabled: TRUE.
- Blank or unrecognized status excludes only that external account from the
  LDIF and both assignment files, records the reason, and continues with other
  accounts. This is the user's clarification of the initial fail-entire-run
  recommendation.

Implementation choice for approval: match E/D after stripping surrounding
whitespace and converting to uppercase. Preserve the raw input status for review
details if needed, but use the normalized status for duplicate-account comparison.
Different effective statuses for the same username remain conflicting data and
stop conversion under the existing duplicate rule. Internal rows remain ignored.
A missing status column is a structural input error and stops conversion before
replacing outputs; a present invalid value is a per-account exclusion.

Validate external-account status before the profile mapping decision. Report an
invalid-status account once as skipped for its status, without additionally
reporting missing roles or managers. Existing fatal validation for malformed
required account values and conflicting input mappings remains in place.

## Driver association

Every emitted LDIF account, including LDIF-only accounts, gets exactly one:

```text
DirXML-Associations: cn=MID-PANDA,cn=DriverSet1,ou=idm,ou=services,o=system#1#<username>
```

Use the original application username in the association value. RDN escaping is
only for the account DN; the association uses the original string and passes
through the existing LDIF encoding/folding helper. Keep the driver DN and #1#
marker fixed as provided by the user. Do not add another CLI option for them.

## Review file, counts, and publishing

Keep the existing review CSV columns and use:

- skipped for invalid status or the default missing-profile exclusion;
- ldif_only for a missing profile included by the new flag;
- manager_omitted and duplicate_ignored as today.

Give invalid statuses and missing mappings distinct reasons. An LDIF-only account
with an unresolved manager has both an ldif_only and a manager_omitted review row.
Keep sourceRow semantics, output names, delimiters, encoding, staged publishing,
alias protection, and exit codes. A completed run with skipped accounts returns
0; invalid CLI arguments return 2 and structural/operational errors return 1.

Report separate counts for LDIF accounts, accounts receiving both role
assignments, LDIF-only accounts, missing-profile skips, invalid-status skips,
duplicates, and omitted managers, so a smaller assignment file is explained.

## Verification and remaining implementation choices

Use synthetic fixtures to check default behavior; optional inclusion for missing
or blank profile keys; no rows in either assignment file for LDIF-only accounts;
assignment-set equality/subset checks; E/D and invalid statuses; a missing status
column; continued processing after status exclusions; normalized status duplicate
handling; manager resolution in LDIF-only mode; exact decoded association values,
including usernames requiring DN escaping or LDIF encoding; review actions/counts;
and existing staged-output protection. Update tests that formerly treated status
as unused or always expected FALSE. Run the full test suite and CLI help. Document
the new flag, required column, behavior, and revised account-set invariant.

This is a small change. Internal record layout, helper signatures, exact safe
diagnostics, and function decomposition remain implementation choices. Retain
standard-library-only Python 3.9+ compatibility. Do not commit real identities or
generated provisioning files, rewrite source CSVs, or modify objects in IdM.
