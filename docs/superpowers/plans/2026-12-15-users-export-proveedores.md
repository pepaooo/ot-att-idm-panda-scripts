# Users Export and Proveedores Provisioning Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [x]`) syntax for tracking.

**Goal:** Export every PANDA user and generate aligned Proveedores account LDIF and role-assignment files using application data, profile mappings, and a manager-only IdM lookup.

**Architecture:** Keep the API exporter and offline converter independent. Reuse catalog_auth.py for authentication and domain options. Share only CSV parsing, delimiter handling, output-path validation, and staged publishing in panda_user_io.py; the converter prepares all provisioning documents from one accepted-account list.

**Tech Stack:** Python 3.9+ standard library; unittest, unittest.mock, urllib, csv, json, base64, tempfile, os.replace.

**Spec:** `docs/superpowers/specs/2026-12-15-users-export-proveedores-design.md`

## Global Constraints

- Work in the existing checkout on main, as explicitly requested by the user; preserve existing domain changes and .gitignore edits.
- No new dependencies, live API calls in tests, LDAP writes, or scheduled jobs.
- Account attributes come only from application CSV values; IdM is used only for manager resolution.
- Skip accounts without a mapped profile from LDIF and both assignment files, with a review row.
- Missing managers keep the account, omit manager, and produce a review row.
- Exactly one LDIF entry and one row in each assignment file per accepted account, in the same order.
- Preserve exact strings and leading zeroes; default delimiters are tabs, except comma-separated role mappings.
- HTTPS only, no redirects, 30-second timeout; reuse existing credentials-file, token, domain, and URL behavior.
- UTF-8 outputs and BOM-tolerant UTF-8 inputs; explicit --idm-encoding for legacy IdM input only.
- Exit codes: 0 complete run including documented skips, 1 input/operational failure, 2 invalid CLI options.
- Validate and stage before publishing; multiple final replacements are not an atomic transaction.
- Do not commit real identity files, credentials, tokens, or generated provisioning outputs. Git author identity is currently unset; do not invent one.

## Review Focus

- Unknown application fields on later pages and ambiguous dotted field names must not silently disappear or overwrite one another (Task 2).
- Multiline CSV records, UTF-8 BOMs, duplicate headers, and malformed row widths must be handled by headers and logical row numbers (Tasks 1 and 3).
- Different key triples can concatenate to the same profileId; reject ambiguity rather than assigning a wrong role (Task 3).
- Case variants and duplicate identities must never generate multiple LDIF entries for one account or resolve an ambiguous manager (Task 3).
- Filesystem aliases and a failure staging/replacing outputs must not produce a misleading success result (Tasks 1–3).

## Files and interfaces

- Create `panda_user_io.py`: shared strict CSV reads, delimiter parsing, path checks, and staged publishing.
- Create `export_users.py`: API pagination, field flattening, dynamic headers, and exporter CLI.
- Create `panda_users_to_proveedores.py`: candidate validation, manager/profile joins, LDIF/assignment/review generation, converter CLI.
- Create `tests/test_panda_user_io.py`, `tests/test_export_users.py`, and `tests/test_panda_users_to_proveedores.py`: synthetic fixtures only.
- Modify `README.md`: commands, file contracts, skips, encoding, publishing limits, and export-then-convert example.
- Existing exporters, role generators, and catalog_auth.py remain unchanged unless a demonstrated integration issue requires a minimal fix.

### Task 1: CSV inputs and safe output publishing

**Files:** `panda_user_io.py`, `tests/test_panda_user_io.py`.

**Interfaces produced:**

- `UserFileError(Exception)` for safe input/output configuration errors.
- `parse_delimiter(value: str) -> str`: tab/comma aliases or one non-newline, non-NUL character, raising argparse.ArgumentTypeError otherwise.
- `read_csv_rows(path: Path, required: tuple, delimiter: str, encoding: str = 'utf-8-sig') -> list`: returns dictionaries in input order, validates unique exact nonblank header names and widths, ignores empty physical rows, retains values unchanged.
- `validate_output_paths(outputs: list, inputs: list) -> None`: reject resolved-path and inode aliases, directory targets, and unwritable existing targets; parents are created by CLI callers.
- `publish_documents(documents: dict, inputs: list) -> None`: takes ordered Path-to-bytes documents, validates targets, stages every file in its destination directory, then replaces finals. Remove this invocation's temporary files on success/failure, never input files. Replace symlink aliases only after checks; a failed replacement raises without a success message.

- [x] **Write failing tests:** delimiter aliases/rejections, BOM/reordered/extra headers, unchanged strings, quoted tabs/commas/newlines, duplicate/missing/blank headers, bad widths, invalid UTF-8, and an explicit Windows-1252 read. Assert returned records by header name, not index.
- [x] **Write publishing failure tests:** existing outputs remain byte-identical when serialization inputs/paths are invalid or the second temporary write fails; no replacement happens before all staged writes finish; input/output and output/output symlink/hardlink aliases are rejected. A second replacement failure raises and never claims atomic rollback.
- [x] **Run RED:** `PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -p test_panda_user_io.py -v`. Expected: failure because panda_user_io does not exist.
- [x] **Implement** the listed interfaces with csv.reader(strict=True), encoding-aware opens, tempfile files alongside targets, and os.replace. Use logical CSV parsing and detect extra/missing columns before converting to dictionaries. Keep path/file errors free of source record contents.
- [x] **Run GREEN:** repeat the targeted command; require all tests to pass.
- [x] **Record completion** and commit only this task's paths if Git identity is configured; otherwise record the known commit blocker and continue.

### Task 2: Paginated application users CSV

**Files:** `export_users.py`, `tests/test_export_users.py`.

**Consumes:** Task 1 parse_delimiter, publish_documents, UserFileError; existing catalog_auth authentication/domain/validation functions.

**Interfaces produced:**

- `ExportError(Exception)` for unusable API responses.
- `fetch_users(url: str, token: str, page_size: int) -> list`: collect ordered user dictionaries from all pages.
- `flatten_users(users: list) -> tuple`: return `(headers, rows)` where headers begin with the 17 specified columns and rows are dictionaries of CSV cell strings; append sorted extra column names.
- `render_users_csv(headers: list, rows: list, delimiter: str) -> bytes`: standard quoted UTF-8 CSV with LF record terminators.
- `main(argv=None) -> int`: --output (users.csv), --delimiter (tab), --page-size (100, valid 1–100), --url, and existing authentication/domain options.

- [x] **Write API tests** using independent JSON fixtures: pages start at zero despite page/size in supplied URL; retain other query parameters; sizes 1 and 100; correct Bearer header and 30-second timeout; one login for multiple pages; --token skips login; --domain selects both hosts; explicit --url and --auth-url win independently. Assert default endpoint path `/apiQA/v1/users`.
- [x] **Write CSV tests** with the supplied user shape and an additional second-page field. Assert these exact initial headers:

```python
expected = ['id', 'username', 'firstname', 'lastname', 'email', 'status',
            'isExternal', 'managerUsername', 'expirationDate', 'lastAccess',
            'createdOn', 'template.name', 'template.key', 'area.name',
            'area.key', 'level.name', 'level.key']
self.assertEqual(headers[:17], expected)
self.assertEqual(rows[0]['template.key'], '005')
self.assertEqual(rows[0]['isExternal'], 'true')
self.assertEqual(rows[0]['managerUsername'], '')
```

- [x] **Write failure and edge tests:** invalid page sizes make no request; malformed JSON, non-object users, wrong/repeated/changing pagination, empty non-final pages, and HTTP/network/incomplete-read failures preserve old outputs and hide token/body contents. Empty results retain headers. Test punctuation, Unicode, whitespace, Booleans, numeric values, arrays/empty objects, null/missing profile, and flattening collisions within and across records.
- [x] **Run RED:** `PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -p test_export_users.py -v`. Expected: missing export_users module/new behavior.
- [x] **Implement** the interfaces using a redirect-rejecting urllib opener and pagination checks consistent with the existing profile exporter. Track source field paths during flattening to reject ambiguous names, including collisions with the six profile aliases. Preserve known profile fields without their profile prefix, other nested objects with dotted paths, and compact JSON for arrays/empty objects. Encode null/missing as empty and Boolean values in lowercase.
- [x] **Implement CLI publishing:** validate options, reject credentials-output aliasing before login, authenticate/fetch/flatten/render in memory, create output parent if needed, and use publish_documents for final publication. Print flushed page progress and final counts without user data.
- [x] **Run GREEN:** repeat the targeted command, then `PYTHONDONTWRITEBYTECODE=1 python3 export_users.py --help`. Expected: passing tests and all specified options shown.
- [x] **Record completion** and commit task paths if possible; leave the user's other changes untouched.

### Task 3: Proveedores LDIF and aligned role assignments

**Files:** `panda_users_to_proveedores.py`, `tests/test_panda_users_to_proveedores.py`, `README.md`.

**Consumes:** Task 1 CSV/path/publishing functions. Application input is compatible with Task 2 but may come from an unrelated header-based export; do not import export_users or depend on its column positions.

**Interfaces produced:**

- `ConversionError(Exception)` for unusable mappings/accounts.
- `load_role_mapping(path: Path, delimiter: str) -> dict`: exact Id-to-DN lookup, collapse identical duplicates and reject conflicting DNs.
- `load_manager_lookup(path: Path, delimiter: str, encoding: str) -> dict`: casefolded cn-to-actual-DN lookup, rejecting ambiguous or blank/control-containing records.
- `prepare_accounts(rows: list, roles: dict, managers: dict) -> tuple`: return `(accounts, review_rows, counts)` from one validation pass; each accepted account contains application attribute values, constructed DN, profileId, profile role DN, and optional manager DN. Review dictionaries use the exact six spec headers.
- `escape_rdn(value: str) -> str` and `render_ldif(accounts: list) -> bytes`: RFC 4514 RDN escaping and RFC 2849 serialization/folding, independent of CSV quoting.
- `build_documents(accounts: list, review_rows: list, output_dir: Path, delimiter: str) -> dict`: the four named Path-to-bytes documents, derived from the same ordered account list.
- `main(argv=None) -> int`: positional users CSV; required --role-mapping and --idm-users; --output-dir; --delimiter, --role-delimiter, --idm-delimiter, --output-delimiter; --idm-encoding.

- [x] **Write a happy-path fixture** with a synthetic external user and a manager whose IdM names/status deliberately differ from application values. Put columns in different orders and include extra fields. Independently parse/unfold/base64-decode the LDIF in tests without using converter serialization helpers. Assert:

```python
self.assertEqual(entry['cn'], ['vendor01'])
self.assertEqual(entry['givenName'], ['Jane'])
self.assertEqual(entry['sn'], ['Angilo Cab'])
self.assertEqual(entry['fullName'], ['Jane Angilo Cab'])
self.assertEqual(entry['loginDisabled'], ['FALSE'])
self.assertEqual(entry['manager'], [actual_manager_dn])
self.assertNotIn('CustPndVendor', entry)
self.assertEqual(profile_members, ldif_dns)
self.assertEqual(account_members, ldif_dns)
```

- [x] **Write skip/manager tests:** mixed internal/external users, true/false/1/0 and invalid selector values, absent/blank keys, missing role mapping, null/blank manager, manager not found, and case-insensitive manager match. Assert missing mappings yield zero entries/assignments for that account; missing managers keep all three entries; skipped profiles do not produce extra manager notices. Check exact role DNs and headers `cn-role-10`, `member`.
- [x] **Write validation tests:** nonblank required application values, conflicting/repeated usernames ignoring case, unused-column changes, repeated/conflicting role IDs, leading-zero/exact profile keys, joined-ID collisions, ambiguous IdM cn, reordered/missing/duplicate headers, bad widths, quoted multiline records, decoding failures and explicit legacy encoding. Assert sourceRow counts logical records and duplicate notices have stable actions.
- [x] **Write serialization tests:** all eight object classes and fixed attributes, zero accepted accounts, LDIF header/blank record separators, DN escaping for commas/plus/backslash/leading #/boundary spaces, Unicode and embedded newlines in names, base64, long-line folding, original decoded attribute values, tab and custom assignment/review delimiters. Check literal controls in usernames/email/existing DN values are rejected. Assert changing unused IdM fields never changes account attributes.
- [x] **Write operational tests:** invalid inputs/aliases/staging failures preserve old finals; replacement failures return 1 without a success message and explain rerunning before import. Both assignment counts and member sequences match independently parsed LDIF entries. An exporter-produced CSV can be fed directly to the converter in a synthetic end-to-end fixture.
- [x] **Run RED:** `PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -p test_panda_users_to_proveedores.py -v`. Expected: missing converter/new behavior.
- [x] **Implement** lookup loaders, strict external-candidate validation/deduplication, exact profileId joins, and optional manager resolution. Read only cn/dn from IdM; never consult its other fields. Derive all three provisioning documents from the accepted-account list; generate the fourth review document with sourceRow, username, profileId, managerUsername, action, reason.
- [x] **Implement serialization/CLI** with the spec's fixed provider base DN, `PANDA-Account` role DN and eight object classes. Add application lastname as sn; leave loginDisabled FALSE; omit CustPndVendor. Preserve original attribute strings and use the two separate DN/LDIF encoding layers. Validate/stage all four documents through Task 1; print generation counts and defined exit codes.
- [x] **Run GREEN:** repeat targeted tests and `PYTHONDONTWRITEBYTECODE=1 python3 panda_users_to_proveedores.py --help`. Expected: passing tests and the documented converter options.
- [x] **Update README** with both commands, a complete synthetic workflow, domain/credential reuse, page-size limit, exact headers/delimiters/encoding controls, application-only provenance, skip/review behavior, null convention, output names, LDIF decoding/folding notes, and creation-before-role-import order. Explain that success generates files only, and multi-file replacement is not transactional. Do not publish real personal data in examples.
- [x] **Run full regression:** `PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -v`. Require all old and new tests to pass. Run CLI help for the two new scripts and scoped `git diff --check` for task files; do not repair unrelated existing edits.
- [x] **Record completion** and commit only task paths if possible; otherwise preserve work and report the missing Git identity.

## Final review and delivery

- [x] Review the working-tree changes against the approved spec, accounting for preexisting domain edits separately. Run the executing-plans skill's required independent read-only final review; fix critical/important findings with failing-then-passing regression tests and a green full suite.
- [x] Confirm no real input identities or generated provisioning files are staged. Preserve the IdM source file as supplied; do not rewrite its encoding. Its current UTF-8 failure is a known input limitation, not permission to silently decode it differently.
- [x] Mark plan steps complete with test evidence in the execution ledger. Report the two commands, output locations, final test count, any input/commit blockers, and remaining review limitations. Leave work on main as requested; do not push or import anything.

## Self-review

The three tasks cover the approved export/conversion design without refactoring existing exporters. Each Review Focus case has an owning task and test assertions. Exporter headers, converter-required headers, lookup signatures, and publication interfaces agree; all sources for account attributes remain application-only. Implementation function bodies, temporary names, and exact diagnostic wording remain builder choices.

## Execution result

Implemented in this session on main. Final suite: 129 passing tests. Independent review findings were fixed with regression coverage; no live API calls or IdM writes. Commits are blocked by unset Git author identity. The supplied identity CSV remains unchanged and does not currently pass UTF-8 decoding. Double quote is reserved for CSV quoting and rejected as a delimiter.
