# Vendor Short Name Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox syntax for tracking.

**Goal:** Add real or explicitly cve-derived shortName values to vendor CSV/XML outputs and trim name boundaries in both reports.

**Architecture:** Normalize copied vendor records during complete response
validation, resolving shortName according to an explicit boolean mode. Both
serializers consume those same normalized records. Keep HTTP handling and output
validation unchanged; extend the CLI with one opt-in switch.

**Tech Stack:** Existing Python 3.9+ standard-library script and unittest suite.

**Spec:** `docs/superpowers/specs/2026-12-07-vendor-short-name-design.md`

## Global Constraints

- Modify `export_vendor_catalog.py`, its tests, and vendor documentation only.
- Add `--short-name-from-cve`; without it require the API's real nonblank string shortName.
- With the flag, use exact cve for output shortName for every record, ignoring any supplied API shortName.
- CSV order: cve,name,shortName,businessName; XML order: id,name,shortName, all nocase.
- Apply str.strip() to name only; preserve interior whitespace and exact cve/businessName/real shortName values.
- Validate original names and effective shortName for XML/UTF-8 validity; do not mutate original response records.
- Retain single request, HTTP behavior, output filenames, ordering/duplicates, null businessName handling, progress, errors, and pre-write validation.
- Empty arrays yield the updated header/definitions without rows. No automatic fallback, new dependencies, or live API calls.

## Review Focus

- A missing/null/blank shortName must fail normal mode instead of silently using cve.
- Temporary mode must override a present API shortName as well as work with absent fields.
- Name trimming must apply identically to CSV and XML without collapsing interior whitespace.
- Invalid characters in original names must fail before trimming can remove them.
- Normalization must not mutate input records or replace existing reports when later validation fails.

### Task 1: Update vendor normalization, outputs, and CLI

**Files:** Modify `export_vendor_catalog.py`, `tests/test_export_vendor_catalog.py`, `README.md`.

**Interfaces:**
- `validate_vendors(payload, short_name_from_cve: bool = False) -> list`: validate original fields and return copied records with trimmed name and resolved shortName.
- `fetch_vendors(url: str, token: str, short_name_from_cve: bool = False) -> list`: pass mode to validation after the existing single request.
- `build_mapping_table(vendors: list) -> bytes`: serialize id/name/shortName using normalized records.
- `write_reports(vendors: list, output_dir: Path) -> None`: write the four-column CSV and three-column XML from the same normalized records.
- `main(argv=None) -> int`: parse the new store_true flag and pass its value to fetch_vendors.

- [x] Update baseline vendor fixtures to supply a real shortName in normal mode;
  adjust expected CSV/XML layouts and trimmed-name assertions. Preserve existing
  network, error, alias, null-cell, ordering, and progress coverage.
- [x] Add focused tests for real shortName preservation, missing/null/empty/blank/
  wrong-type/invalid-XML shortName failures, successful old-response handling with
  the flag, overriding present/malformed API shortName in temporary mode, copied
  records/input immutability, and unchanged cve/businessName/interior name text.
  Test both empty modes and preservation of sentinel reports for late failures.
- [x] Run `python3 -B -m unittest discover -s tests -v`; confirm new expectations
  fail for missing behavior while unaffected tests continue to pass.
- [x] Implement normalization on copies and separate the required API fields
  from output column names so old API responses work with the explicit flag.
  Validate original name text before stripping and effective shortName before
  serialization. Add the flag and both output columns; retain sanitized errors.
- [x] Run the full test suite; expect all passing. Rewrite the README vendor
  section to describe new column orders, name trimming, temporary-mode invocation,
  strict normal mode, and removal of the flag once API shortName is available.
- [x] Run `python3 -B export_vendor_catalog.py --help`, full tests, and scoped
  `git diff --check`; expect success. Obtain an independent read-only final review
  under executing-plans; fix material findings with regression tests.

## Execution context

Continue direct execution in the current approved workspace without commits or
branch changes. Preserve unrelated user edits and existing report files. No token
has been supplied, so verification uses simulated HTTP responses only.
