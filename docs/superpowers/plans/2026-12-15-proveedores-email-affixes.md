# Proveedores Email Affixes Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [x]`) syntax for tracking.

**Goal:** Allow literal prefixes and suffixes around the complete application email in generated LDIF mail values.

**Architecture:** Add two optional CLI arguments and pass their values through build_documents to render_ldif. Concatenate only at the LDIF mail attribute, leaving prepared source records and account selection untouched. Reuse the existing LDIF encoding and staged publication.

**Tech Stack:** Python 3.9+ standard library and unittest.

**Spec:** `docs/superpowers/specs/2026-12-15-proveedores-email-affixes-design.md`

## Global Constraints

- Execute in this session on main, preserving existing unrelated edits.
- Add --email-prefix TEXT and --email-suffix TEXT, both defaulting to the empty string.
- LDIF mail is exactly prefix + original application email + suffix, with no address parsing or normalization.
- Apply to all emitted accounts, including LDIF-only users, and compose with --omit-panda-attributes.
- Preserve original emails in prepared records, duplicate validation, and source CSVs; assignment and review CSVs are unaffected.
- Preserve exact affix Unicode, punctuation, and spaces. Reject control characters or invalid Unicode as CLI errors (exit 2) before input reads/publication.
- Existing application email validation, LDIF encoding/folding, file protection, and exit codes remain in place.
- No new dependencies, API exporter changes, live IdM writes, or real personal data in tests/commits.

## Review Focus

- Suffix must appear after the complete address, including its domain, rather than before @.
- Missing/empty options must preserve byte-identical default LDIF output.
- Transforming mail must not mutate the original account dictionary or influence role/review documents.
- Unicode and leading/trailing spaces must survive LDIF base64 encoding and folding.
- Invalid affixes must fail before reading even nonexistent inputs or replacing any existing outputs.

---

### Task 1: Add affix options, rendering, documentation, and regression tests

**Files:**

- Modify `panda_users_to_proveedores.py`: CLI validation and LDIF-only mail transformation.
- Modify `tests/test_panda_users_to_proveedores.py`: synthetic CLI and independent LDIF-decoding regressions.
- Modify `README.md`: option table and whole-address examples.

**Interfaces:**

- Add `parse_email_affix(value: str) -> str`, preserving exact valid text and raising argparse.ArgumentTypeError for control characters or invalid Unicode.
- Extend `render_ldif(accounts: list, omit_panda_attributes: bool = False, email_prefix: str = '', email_suffix: str = '') -> bytes`.
- Extend `build_documents(accounts: list, review_rows: list, output_dir: Path, delimiter: str, omit_panda_attributes: bool = False, email_prefix: str = '', email_suffix: str = '') -> dict`.
- Add both CLI options with default '' and propagate them by keyword; existing callers remain compatible.

- [x] **Step 1: Write failing behavior tests.** Exercise prefix only, suffix only, and both via the CLI. Independently decode LDIF and assert literal expected values:

```python
self.assertEqual(entry['mail'], ['test_vendor@example.test'])
self.assertEqual(entry['mail'], ['vendor@example.test.disabled'])
self.assertEqual(entry['mail'], ['test_vendor@example.test.disabled'])
```

For each variation compare decoded entries with baseline after replacing only mail, and compare both assignment files and the review CSV byte-for-byte. Check no-option versus explicit empty affixes produces identical LDIF bytes. Reuse the source CSV after each run and verify its bytes are unchanged.

Add a mixed mapped/unmapped fixture combining --include-unmapped-users and --omit-panda-attributes: both emitted accounts get transformed mail and omitted PANDA attributes; mapped-only assignment membership is unchanged. Use a Unicode affix with boundary spaces/long text, independently decode it, and check LDIF folding and exact preserved text. Directly render prepared accounts and assert their original email values are unchanged.

Test newline, carriage return, NUL, tab, and DEL in either CLI option. Supply nonexistent input paths and patch converter read_csv_rows: assert SystemExit 2 and no input reads. Include invalid Unicode in the parser test, without printing the value. Empty strings remain valid.

- [x] **Step 2: Run RED.** Run `PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -p test_panda_users_to_proveedores.py -v`. Expect failures for unrecognized options/new rendering arguments, with existing tests passing.

- [x] **Step 3: Implement the interfaces.** Validate affixes with the existing has_controls helper plus UTF-8 encoding validation, returning the exact original string. Add argparse options and pass them through build_documents to render_ldif by keyword. Change only the mail attribute expression to email_prefix + account['email'] + email_suffix, using ldif_line as before; never mutate accounts or apply affixes during prepare_accounts.

- [x] **Step 4: Run GREEN.** Repeat targeted tests; require all converter tests to pass. Run `PYTHONDONTWRITEBYTECODE=1 python3 panda_users_to_proveedores.py --help`; both options must appear.

- [x] **Step 5: Document the options.** Add both defaults to the README option table and give an example transforming vendor@example.test to test_vendor@example.test.disabled. Explain independent/combined usage, complete-address placement, literal strings, and that this retains original address text rather than fully replacing/anonymizing it. Note LDIF-only scope and compatibility with the existing flags.

- [x] **Step 6: Run regression checks.** Run `PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -v`; require a green full suite. Run scoped git diff --check for the three task files and inspect the diff for unrelated changes.

- [x] **Step 7: Commit task paths if author identity is available.** Include only the three task files and approved design/plan. If Git author identity remains unset, preserve working-tree changes and record the limitation without changing Git configuration or staging real inputs.

## Final review and delivery

- [x] Run the independent read-only review required by executing-plans against the task diff and approved spec. Fix substantive findings with failing-then-passing regression tests and a green suite.
- [x] Record test evidence and completion in this plan's ledger, and report example usage, final test count, and any commit limitation. Preserve the requested main/session execution method.

## Self-review

The single task covers all approved requirements and the five Review Focus cases. CLI/default signatures preserve current callers, and only the final mail rendering is transformed. Existing source validation, duplicate detection, account selection, and output publication are reused without additional changes. No unresolved user decisions remain.

## Execution result

Implemented on main in this session. Baseline: 138 tests; final: 144 passing tests. All 32 converter tests and independent read-only review passed, with no findings. CLI help and scoped whitespace checks passed. Git author identity is unset, so the conditional commit step was skipped; changes remain in the working tree.
