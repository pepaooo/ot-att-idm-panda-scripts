# Vendor shortName and trimmed name outputs

## Intent

Extend `export_vendor_catalog.py` with a shortName output column and remove
leading/trailing whitespace from vendor names. Support an explicit temporary
workaround while the vendors API does not yet provide shortName.

## Approaches

- Explicit `--short-name-from-cve` flag: proposed and approved by the user. Makes
  the workaround visible and lets normal mode require the actual API value.
- Automatic fallback for missing/null/blank shortName: considered but not selected,
  because it could conceal missing API data once the field should be available.

## Interface and modes

Keep existing token, URL, and output-directory arguments. Add the boolean flag
`--short-name-from-cve`.

- Normal mode (flag absent): require a nonblank string shortName in every API
  record and use that actual value. Missing, null, empty, whitespace-only, or
  non-string values fail validation before either report is written.
- Temporary mode (flag present): set the output shortName to the record's exact
  cve value for every record, even if a shortName field is present. Ignore any API
  shortName value in this explicit mode. There is no automatic fallback.
- While the API lacks shortName, invoke with the flag. After the API update,
  omit the flag to use and validate actual shortName values.

## Outputs and normalization

- CSV `vendors.csv`: columns `cve,name,shortName,businessName`, placing shortName
  immediately after name.
- XML `MT-Catalogo-vendors.xml`: three col-def elements, all type nocase, in order:
  id, name, shortName. Each row contains cve, trimmed name, resolved shortName.
- Apply `str.strip()` to name in both reports. Preserve interior whitespace;
  do not collapse repeated internal spaces or remove internal newlines.
- Preserve cve, businessName, and actual shortName strings exactly. Null
  businessName still becomes an empty CSV cell. Keep record order and duplicates.
- Validate original name text for XML validity before trimming; do not hide
  invalid characters through normalization. Validate effective shortName as
  XML 1.0 text and as a UTF-8-encodable string.
- Normalize copies of vendor records rather than mutating the parsed API data;
  CSV and XML must consume the same effective values.
- Empty responses produce the new four-column CSV header and the three XML
  definitions with no data rows in either mode.

## Constraints and non-goals

Keep one API request, HTTPS/redirect rules, timeout, progress messages, output
paths, alias checks, token-safe errors, overwrite behavior, exit codes, and
pre-write validation. No changes to other scripts or extra dependencies. This
request supersedes the earlier requirement to preserve boundary whitespace in
name, but leaves preservation of the other fields unchanged. No live token is
provided and no API call is required for local verification.

## Verification

Update existing vendor tests for the new CSV/XML layouts and trimmed name.
Test both modes: real shortName is used exactly in normal mode; old API records
fail without the flag and succeed with cve-derived shortName with the flag.
Exercise missing/null/blank/wrong-type/invalid-XML shortName, explicit override of
a present API value, input immutability, empty catalogs, preserved interior name
whitespace and unmodified cve/businessName. Confirm failures preserve both
existing reports. Run the full suite, CLI help, and independent final review.
