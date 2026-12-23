# Proveedores PANDA Attribute Additions Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Generate modify LDIF adding only the two PANDA attributes to enabled external users, plus a review CSV.

**Architecture:** One local CSV converter reuses Proveedores DN constants/escaping, existing LDIF serialization, and CSV/staged-publication helpers. Prepare all eligible accounts and review rows before generating either file; no network access.

**Tech Stack:** Python 3.9+, standard library, unittest with temporary synthetic files.

**Spec:** `docs/superpowers/specs/2026-12-22-proveedores-panda-attributes-design.md`

## Global Constraints

- Work inline on main; preserve existing commands and unrelated edits, including `.gitignore`.
- No API, LDAP, or real report access; generate files only.
- Require only `username`, `isExternal`, and `status` CSV headers.
- Include only normalized external true/1 and status E; exclude and review D/invalid statuses.
- Preserve original username spelling and spaces in association values; escape only the account DN value and LDIF serialization.
- Both additions occur together: CustApplications=PANDA and DirXML-Associations=<driver DN>#1#<original username>.
- Outputs are `proveedores-panda-attributes.ldif` and `revisionAtributosPanda.csv`; stage both before replacement, without claiming transactional replacement.
- Python 3.9+, standard library only; no changes to other command behavior.

## Review Focus

- No disabled/internal/unmapped-profile filtering mistakes: profiles are irrelevant; enabled external accounts need no mapping.
- Duplicate usernames with conflicting spelling or E/D status must fail before replacing existing files.
- Special-character and Unicode usernames must produce valid DNs, exact association values, and properly folded/Base64 LDIF.
- Unused columns must not impose provisioning requirements or validation on unused values.
- Output aliases and staging failures must preserve existing artifacts; replacement failures must not imply a complete import set.

### Task 1: Implement and document the local attribute-additions converter

**Files:**
- Create: `panda_users_to_panda_attributes.py`
- Create: `tests/test_panda_users_to_panda_attributes.py`
- Modify: `README.md`, `docs/script-reference.md`
- Reuse: `panda_user_io.py`, `panda_users_to_proveedores.py`, `ldif_to_modify.py` without changing their command behavior.

**Interfaces:**
- `prepare_attributes(rows: list) -> tuple`: return eligible account records, review rows, and counters after validation/deduplication.
- `render_attribute_changes(accounts: list) -> bytes`: return versioned modify LDIF containing exactly the two add operations for each account.
- `main(argv=None) -> int`: positional users CSV, `--delimiter` default tab, `--output-dir` default `.`, `--output-delimiter` default tab; write outputs and summary with exit codes 0/1/2.

- [x] **Step 1: Write failing selection and duplicate tests.**

  Use temporary synthetic CSVs with only required headers, optional BOM, reordered/extra columns, and tab/comma/semicolon delimiters.
  Assert true/1 and normalized E produce accounts; false/0 count as internal; D and blank/unknown statuses produce review skips; invalid external selectors stop globally.
  Assert missing/duplicate/blank headers, malformed CSV, row-size mismatches, and invalid external usernames stop before replacing outputs.
  Assert original username spaces/case/Unicode survive; identical consumed rows collapse with duplicate review, normalized statuses deduplicate, and unused-column differences do not conflict. Conflicting case spelling or E/D duplicates fail, including a disabled row preceding enabled.
  Assert review `sourceRow` counts logical records from 1 despite multiline unused cells.

  Run: `PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -p 'test_panda_users_to_panda_attributes.py' -v`
  Expected initially: module import failure before implementation.

- [x] **Step 2: Implement input preparation and review classification.**

  Read CSV by exact headers using the existing helper, including its opt-in legacy NUL compatibility when ignoring unused columns. Validate external username without trimming; normalize only selector/status. Invalid status is reviewed before duplicate tracking. Track valid-status external usernames before excluding D, so E/D conflicts fail.
  Return first eligible occurrences in order; internal rows need no account-field validation and generate no review rows. Review columns are `sourceRow,username,status,action,reason`; preserve original source status in review.
  Counters: application/internal/external/eligible/disabled/invalid_status/duplicates. Duplicate counts describe ignored valid-status rows; disabled count describes unique valid disabled accounts.
  Run targeted tests; expected: preparation assertions pass.

- [x] **Step 3: Write failing LDIF and CLI publication tests.**

  Parse generated LDIF with the existing parser or independent unfolding/Base64 decoding; assert exact DN, changetype modify, exactly one add operation per requested attribute and no unrelated attributes, deletes, replaces, or creation data.
  Pin association suffix to the original username and fixed driver DN; test boundary spaces, special DN characters, Unicode, long lines, and both attributes together.
  Assert review file headers/delimiter, exact summary counts, header-only empty output, all-disabled/internal inputs, and defaults/explicit output directory creation.
  Assert invalid CLI returns 2, conversion errors 1, successful output with reviewed skips 0. Test input/output and output/output symlink/hardlink aliases, failure to stage either output, and input-validation failure preserving both existing files. Simulate final replacement failure and assert the shared mixed-version diagnostic.

  Run targeted tests before implementation; expected: new output/publication assertions fail.

- [x] **Step 4: Implement serialization and staged publication.**

  Reuse Proveedores `ACCOUNT_BASE_DN`, `ASSOCIATION_DRIVER_DN`, `escape_rdn`, and LDIF line serialization or the existing generic modify renderer. Begin with version:1, emit changetype modify and add blocks with dash terminators, preserving exact association usernames. Write no account-create attributes.
  Prepare both documents, create output directory, and call the existing publishing helper with input alias protection. Print counters/paths. No network clients or authentication options.
  Run targeted tests; expected: all pass.

- [x] **Step 5: Document and verify the complete command.**

  Add a README script row and reference guide with CSV example, all options/defaults, required headers, enabled/external selection, review/duplicate rules, output filenames, no profile/manager requirements, and actual LDAP add semantics (existing values may be rejected by the eventual importer).
  Document helper deployment dependencies and staged publication limits. State generation does not connect to IdM or verify account existence.
  Run CLI `--help`, check option documentation, local links, example Bash syntax without executing examples, and scoped whitespace diff.
  Run `PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -v`; expected: all old/new tests pass without real network access.
  Obtain one independent final review and fix substantive findings with RED→GREEN regression tests and a green full suite. Leave work reviewable on main without staging unrelated changes.
