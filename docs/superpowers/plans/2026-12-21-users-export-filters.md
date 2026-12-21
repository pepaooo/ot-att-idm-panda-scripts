# Users Export Filters Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [x]`) syntax for tracking.

**Goal:** Add independently optional status and internal/external API filters to export_users.py.

**Architecture:** Add validated CLI options, pass them to fetch_users, and merge explicit values into its base query before pagination. Reuse the existing fetch, flattening, authentication, and publishing flow.

**Tech Stack:** Python 3.9+ standard library, unittest, unittest.mock, urllib.parse.

**Spec:** `docs/superpowers/specs/2026-12-21-users-export-filters-design.md`

## Global Constraints

- Execute in this session on main; preserve unrelated edits and real data files.
- --status accepts E/D, normalized to uppercase; --is-external accepts true/false, normalized to lowercase; both default to None.
- Explicit false must send isExternal=false, while an absent flag adds no filter.
- Apply the same filters to every API page, beginning at page 0 with the existing size options.
- Explicit flags override all occurrences of their own keys in --url; omitted flags preserve existing URL filters. Preserve other query values, repetitions, and blank values.
- Filter through API query parameters only; do not filter/modify returned records locally.
- Invalid CLI values must fail before authentication, API requests, or output operations.
- Preserve existing authentication, domain handling, CSV formats, staged publication, and fetch_users caller compatibility. No dependencies or live requests in tests.

## Review Focus

- Explicit false must not be lost through a truthiness check.
- One specified flag must not erase the other filter supplied in --url.
- Duplicate query keys for an explicitly overridden filter must not leave conflicting values behind.
- Filters must be retained on later pages and must not leak into the login URL.
- No flags must preserve the existing URL/CSV behavior, and invalid values must fail without touching outputs.

---

### Task 1: Add API filter options and regression coverage

**Files:**

- Modify `export_users.py`: CLI validation, filter propagation, and base-query merging.
- Modify `tests/test_export_users.py`: request-query, validation, and compatibility tests with simulated responses.
- Modify `README.md`: filter examples, defaults, and URL precedence.

**Interfaces:**

- Extend `fetch_users(url: str, token: str, page_size: int, status: str = None, is_external: str = None) -> list` with backward-compatible defaults.
- Add CLI --status and --is-external options, normalizing whitespace/case and validating choices through argparse. Pass normalized string values by keyword to fetch_users.
- In fetch_users, map the supplied parameters to query keys status/isExternal, exclude those keys only when the corresponding parameter is not None, append one explicit value per supplied filter, and then generate each page URL as before.

- [x] **Step 1: Write failing tests.** Use existing synthetic users/pages fixtures and assert emitted query dictionaries for status E/D, isExternal true/false, and combined values. Check lowercase/uppercase and surrounding whitespace normalize correctly. Supply at least two pages to prove every request contains the same filters and generated page/size values.

Independently specify expected request parameters, for example:

```python
self.assertEqual(parse_qs(urlsplit(request.full_url).query),
                 {'status': ['E'], 'isExternal': ['false'],
                  'page': ['0'], 'size': ['100']})
```

Test a custom URL containing repeated status/isExternal keys, page/size, another repeated filter, and a blank query value. Explicit options must replace all matching occurrences, while an unspecified filter remains untouched. Include status-only override retaining URL isExternal, and external-only override retaining URL status. Use parse_qs(..., keep_blank_values=True) to check blank values.

Keep the no-flags request and CSV tests as compatibility checks. Assert returned API content is still exported even when synthetic records differ from requested filters, demonstrating no local filtering. With credentials-file login, verify filter flags change only catalog requests, not the authentication endpoint.

Test --status with invalid/blank values and --is-external with invalid/blank values or no supplied Boolean. Assert SystemExit 2, no opener/login calls, and unchanged existing output bytes. Existing page-size and URL validation tests must still pass.

- [x] **Step 2: Run RED.** Run `PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -p test_export_users.py -v`. Expect failures for unrecognized options/filter propagation, without unrelated fixture errors.

- [x] **Step 3: Implement the filter options.** Add argparse normalization and choices with None defaults. Extend fetch_users as specified; remove existing page/size query parameters as today, and remove a filter key only when its CLI value is explicitly supplied. Use urlencode for the resulting query and keep it constant across pages except page/size. Do not alter the login URL or filter payload records locally.

- [x] **Step 4: Run GREEN.** Repeat the targeted test command and require all exporter tests to pass. Run `PYTHONDONTWRITEBYTECODE=1 python3 export_users.py --help` and check both options are present.

- [x] **Step 5: Update documentation.** Add examples for --status E, --is-external false, and both in one complete command. Explain optional defaults, accepted normalization, API filtering on every page, and explicit-flag precedence over matching --url query keys.

- [x] **Step 6: Verify regressions.** Run `PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -v` and require a green full suite. Run scoped `git diff --check` for the three task files and inspect the diff for unrelated changes.

- [x] **Step 7: Commit only task paths if Git author identity is available.** Include the approved design/plan with the three task files. If identity remains unset, preserve the working tree and report that limitation without altering Git configuration or staging real input files.

## Final review and delivery

- [x] Run the independent read-only review required by executing-plans. Resolve substantive findings with failing-then-passing tests and a green full suite.
- [x] Record completion and test evidence in this plan's execution ledger. Report a complete filtered-export example, final test count, and any commit limitation. Preserve main/session execution as authorized.

## Self-review

The single task covers all approved requirements and Review Focus cases. Filter None defaults preserve direct callers, and normalized strings avoid ambiguity between explicit false and an unspecified filter. Authentication and serialization interfaces remain unchanged. No unresolved user decisions remain.

## Execution result

Implemented on main in this session. Baseline: 163 tests; final: 168 passing tests, including 17 exporter tests. Independent review found no code issues; its example-filename finding was corrected to users-internal.csv to preserve the documented full-export workflow. CLI help and scoped whitespace checks passed. Git author identity is unset, so the conditional commit step was skipped. No live API requests or source-data changes.
