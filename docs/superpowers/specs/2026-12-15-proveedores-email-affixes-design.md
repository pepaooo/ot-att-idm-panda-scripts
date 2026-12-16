# Proveedores LDIF email prefix and suffix

Status: approved by the user and implemented on main; 144 tests pass.

## Intent and approaches

Allow administrators to alter the application email when generating IdM account
LDIF, while preserving the application export as the original source data.

- Prefix/suffix around the whole address: selected by the user. Concatenate
  prefix + original application email + suffix without parsing the address.
- Prefix/suffix around only the local part before @: considered but not selected;
  it changes a different part of the value than the user requested.

## Interface and behavior

Add optional --email-prefix TEXT and --email-suffix TEXT to
panda_users_to_proveedores.py. Both default to the empty string. Either option
can be used independently, or both together. Example:

```text
Original email: jane@company.com
--email-prefix test_ --email-suffix .disabled
LDIF mail: test_jane@company.com.disabled
```

Apply the transformation only while rendering the LDIF mail attribute, for every
emitted account, including accounts allowed by --include-unmapped-users. Compose
with --omit-panda-attributes without affecting its behavior. Preserve the original
email in input data, prepared records, duplicate-account validation, role
assignments, and review output. Do not modify source CSVs or perform IdM writes.

## Constraints and validation

Preserve prefix/suffix text exactly, including Unicode, punctuation, and spaces;
do not trim, normalize, split on @, or introduce email syntax validation. These
options are literal text transformations, not full anonymization or replacement.
The application email must still pass its existing nonblank/control checks.

Proposed implementation choice: reject affix values containing control characters
or invalid Unicode as invalid CLI arguments (exit 2), before reading input files
or replacing outputs. Empty strings are valid. Pass the final mail value through
the existing LDIF encoding/folding helper, including base64 when required.

Retain Python 3.9+ standard-library-only support and the existing output names,
staging protections, selection rules, and exit codes. Work in this session on
main, as previously authorized. Internal helper names and signatures are builder
choices. This is a small change, without API-exporter or role-generation changes.

## Verification

Test default behavior, prefix only, suffix only, both together, literal suffix
placement after the full address, Unicode/LDIF round trips, empty affixes,
control-character rejection before input access, and use with the existing
unmapped-user and attribute-omission flags. Compare assignments and review CSVs
before/after and verify source records remain unchanged. Run the full repository
test suite, CLI help, and scoped whitespace checks. Update the README with both
options and a complete-address example.
