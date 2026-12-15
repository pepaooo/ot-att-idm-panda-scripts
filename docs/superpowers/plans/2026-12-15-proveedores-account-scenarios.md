# Proveedores Account Scenarios Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [x]`) syntax for tracking.

**Goal:** Optionally emit unmapped external users in LDIF only, add PANDA driver associations, and derive loginDisabled from application status while excluding invalid-status accounts.

**Architecture:** Extend the existing account preparation and document generation in panda_users_to_proveedores.py. Keep one LDIF account list with optional profile-role DNs; derive both assignment lists from its mapped subset, using the existing LDIF serializer and staged publisher.

**Tech Stack:** Python 3.9+ standard library, unittest and unittest.mock.

**Spec:** `docs/superpowers/specs/2026-12-15-proveedores-account-scenarios-design.md`

## Global Constraints

- Execute in this session on main, as previously selected; preserve the existing .gitignore edits.
- No API exporter changes, live IdM writes, new dependencies, or credential changes.
- --include-unmapped-users is optional and false by default; true includes otherwise-valid unmapped accounts only in LDIF.
- Both assignment files retain matching member sets/order and must be a subset of the LDIF accounts. In default mode, all three sets remain equal.
- Application status header is required. Normalize status with strip().upper(): E means FALSE, D means TRUE for loginDisabled.
- Invalid/blank external-account status skips that account from LDIF and both assignments, with a review row, while other accounts continue. A missing status column remains a structural error.
- Every LDIF account includes the fixed association value cn=MID-PANDA,cn=DriverSet1,ou=idm,ou=services,o=system#1#<original application username>.
- IdM input remains manager-only; resolve managers for LDIF-only accounts too.
- Preserve output names, review columns, delimiters, encoding, file protections, and exit codes.
- No real identities or generated provisioning outputs in commits; do not invent Git author identity if it remains unset.

## Review Focus

- An unmapped or blank-key account must never receive PANDA-Account alone when the flag is enabled.
- Mixed mapped/unmapped/invalid-status inputs must preserve order while producing the intended LDIF superset and identical assignment subsets.
- Unknown statuses must skip accounts before missing-role/manager notices, including when the flag is enabled.
- Association values must preserve the original username independently of DN escaping and LDIF base64/folding.
- Normalized E/D duplicates may collapse, but conflicting effective statuses for the same username must still fail before outputs are replaced.

---

### Task 1: Extend converter behavior, tests, and documentation together

**Files:**

- Modify `panda_users_to_proveedores.py`: status validation, optional unmapped-user inclusion, association rendering, assignment subset validation, and counts.
- Modify `tests/test_panda_users_to_proveedores.py`: fixtures, new scenario regressions, decoded LDIF assertions, and existing-output protection.
- Modify `README.md`: new flag/example, required status, review actions/counts, and revised account-set invariant.

**Interfaces:**

- Extend `prepare_accounts(rows: list, roles: dict, managers: dict, include_unmapped_users: bool = False) -> tuple`; retain `(accounts, review_rows, counts)`.
- Add status to APPLICATION_FIELDS. Each prepared account stores normalized E/D status and roleDN as a mapped DN or None for an allowed LDIF-only account.
- Retain `render_ldif(accounts: list) -> bytes` and `build_documents(accounts: list, review_rows: list, output_dir: Path, delimiter: str) -> dict` signatures.
- `build_documents` filters accounts by `roleDN is not None` for both role CSVs and validates matching member order/subset membership before publishing.
- Add --include-unmapped-users with argparse store_true and pass it to prepare_accounts.
- Preserve accepted as the LDIF count and skipped as missing-profile skips; add assigned, ldif_only, and invalid_status counts. Existing duplicate/manager counters keep their meanings.

- [x] **Step 1: Update fixtures and write failing scenario tests.** Set the account fixture's default status to E. Include status once in the required application headers, removing its separate addition in save/delimiter fixtures. Add status to the synthetic exporter-to-converter record. Preserve reordered/extra-header coverage.

Add independently decoded LDIF assertions and synthetic mixed inputs that establish:

```python
self.assertEqual([entry['cn'][0] for entry in entries], ['mapped', 'unmapped', 'blank_profile'])
self.assertEqual([row['member'] for row in profile_assignments], [mapped_dn])
self.assertEqual([row['member'] for row in account_assignments], [mapped_dn])
self.assertEqual(entries[0]['loginDisabled'], ['FALSE'])
self.assertEqual(entries[1]['loginDisabled'], ['TRUE'])
self.assertEqual(entries[1]['DirXML-Associations'], [
    'cn=MID-PANDA,cn=DriverSet1,ou=idm,ou=services,o=system#1#unmapped'])
```

Test the same missing/blank-profile inputs without the flag to preserve default exclusions. Test all-unmapped input with the flag: LDIF entries with header-only assignment files. Test manager lookup and manager_omitted notices for LDIF-only accounts; the missing mapping gets ldif_only, not skipped.

Test E, D, lowercase and surrounding-whitespace variants, blank and unexpected statuses, invalid-status exclusion in both modes while valid rows continue, and missing status headers preserving all existing finals. Invalid-status accounts get one skipped review row and no role/manager notices. Assert internal rows remain ignored.

Check normalized-equivalent duplicate statuses collapse and E/D conflicts fail without replacing outputs. Check association values for usernames with DN-special characters and non-ASCII text using the independent LDIF decoder. Ensure there is exactly one association per emitted entry and no association for excluded accounts. Assert separate assigned/LDIF-only/invalid-status counts through CLI output or prepared counts.

- [x] **Step 2: Run RED.** Run `PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -p test_panda_users_to_proveedores.py -v`. Expect failures for the missing flag, association/status behavior, and subset selection; investigate fixture errors separately from missing behavior.

- [x] **Step 3: Implement selection and status behavior.** Add status to required fields. After isExternal selection, validate normalized status; skip invalid rows with a review notice and counter. Keep valid status in duplicate fingerprints, so only equivalent effective status collapses. On a missing profile, use the existing skip path unless the flag is enabled; with it, retain the LDIF account with roleDN=None and an ldif_only review row, then resolve its manager normally.

- [x] **Step 4: Implement serialization and assignments.** Derive loginDisabled from each prepared account's E/D value. Add the association with the original application username and fixed driver DN/#1# marker through ldif_line. Derive both assignment CSVs from the same mapped subset. Keep unique LDIF DN checks and replace the old equality assertion with equal assignment sequences that belong to the LDIF list in order.

- [x] **Step 5: Wire CLI and counts.** Add the store_true option, propagate it to prepare_accounts, and print separate LDIF, assigned, LDIF-only, missing-profile-skip, invalid-status-skip, duplicate, and omitted-manager counts. Keep exit 0 for completed runs with reported exclusions and exit 1 for structural/operational failures.

- [x] **Step 6: Run GREEN.** Repeat the targeted test command; require all converter tests to pass. Run `PYTHONDONTWRITEBYTECODE=1 python3 panda_users_to_proveedores.py --help`; require --include-unmapped-users to appear.

- [x] **Step 7: Update README.** Add an example using the new flag. Mark status as required/consumed, document E/D normalization and invalid-status exclusions, the exact association pattern, ldif_only review action, manager behavior for LDIF-only accounts, and the LDIF superset/assignment subset rule. Remove the old unconditional FALSE description. Preserve default missing-profile behavior and the create-before-role-import instruction.

- [x] **Step 8: Run regression checks.** Run `PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -v`; require all old and new tests to pass. Run scoped `git diff --check` for the three changed task files. Inspect the diff for unintended source-file or unrelated changes.

- [x] **Step 9: Commit task paths if Git identity is available.** Include only the three task files and this approved design/plan. If author identity remains unset, leave changes in the working tree and record the blocker without altering Git configuration or adding real inputs.

## Final review and delivery

- [x] Execute the independent read-only final review required by executing-plans, against the current task diff and approved spec. Correct substantive findings with failing-then-passing regressions and a green full suite.
- [x] Mark completed steps and record test results in this plan's execution ledger. Report the flag's usage, status/association behavior, final test count, and any commit limitation. Leave work on main as authorized.

## Self-review

The single task covers all approved requirements and all five Review Focus cases. The optional roleDN account field is consumed consistently by both assignment builders; no new output format or helper module is needed. Existing raw-application provenance, manager lookup, and staging checks remain covered by the converter regressions. Function internals and exact safe error/review wording remain implementation choices.

## Execution result

Implemented in this session on main. Baseline: 129 passing tests; final: 137 passing tests. The independent review found a validation-order issue, fixed with a RED-to-GREEN 12-case regression; no remaining findings. CLI help and whitespace checks pass. Git author identity is unset, so the conditional commit step was skipped; changes remain in the working tree. No IdM operations or source-data changes.
