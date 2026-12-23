#!/usr/bin/env python3
"""Generate modify LDIF adding PANDA attributes to enabled external accounts."""

import argparse
import sys
from pathlib import Path

from ldif_to_modify import attribute_key, render_changes
from panda_user_io import UserFileError, parse_delimiter, publish_documents, read_csv_rows
from panda_users_to_proveedores import (ACCOUNT_BASE_DN, ASSOCIATION_DRIVER_DN,
                                       escape_rdn, has_controls, render_csv)


REQUIRED_FIELDS = ('username', 'isExternal', 'status')
REVIEW_FIELDS = ('sourceRow', 'username', 'status', 'action', 'reason')
LDIF_NAME = 'proveedores-panda-attributes.ldif'
REVIEW_NAME = 'revisionAtributosPanda.csv'


def prepare_attributes(rows: list) -> tuple:
    """Select unique enabled external accounts and explain other candidates."""
    accounts, review, seen = [], [], {}
    counts = dict.fromkeys(('application', 'internal', 'external', 'eligible',
                            'disabled', 'invalid_status', 'duplicates'), 0)
    counts['application'] = len(rows)

    def notice(number, row, action, reason):
        review.append({'sourceRow': number, 'username': row['username'], 'status': row['status'],
                       'action': action, 'reason': reason})

    for number, row in enumerate(rows, start=1):
        selector = row['isExternal'].strip().casefold()
        if selector in ('false', '0'):
            counts['internal'] += 1
            continue
        if selector not in ('true', '1'):
            raise ValueError(f'Input record {number}: isExternal must be true, false, 1, or 0.')
        counts['external'] += 1
        name = row['username']
        if not name.strip() or has_controls(name):
            raise ValueError(f'Input record {number}: external username must be nonblank and contain no controls.')
        try:
            name.encode('utf-8')
        except UnicodeError:
            raise ValueError(f'Input record {number}: username must contain valid Unicode.') from None
        status = row['status'].strip().upper()
        if status not in ('E', 'D'):
            counts['invalid_status'] += 1
            notice(number, row, 'skipped', 'Invalid application status; expected E or D.')
            continue
        key, fingerprint = name.casefold(), (name, status)
        if key in seen:
            if seen[key] != fingerprint:
                raise ValueError(f'Input record {number}: conflicting spelling or status for a duplicate username.')
            counts['duplicates'] += 1
            notice(number, row, 'duplicate_ignored', 'Identical consumed account data already processed.')
            continue
        seen[key] = fingerprint
        if status == 'D':
            counts['disabled'] += 1
            notice(number, row, 'skipped', 'Disabled account; PANDA attributes apply only to enabled accounts.')
            continue
        accounts.append({'username': name, 'dn': f'cn={escape_rdn(name)},{ACCOUNT_BASE_DN}'})
    counts['eligible'] = len(accounts)
    return accounts, review, counts


def render_attribute_changes(accounts: list) -> bytes:
    """Reuse the generic LDIF renderer for exactly two LDAP add operations."""
    entries = []
    for account in accounts:
        attributes = {
            attribute_key('CustApplications'): [b'PANDA'],
            attribute_key('DirXML-Associations'): [
                (ASSOCIATION_DRIVER_DN + '#1#' + account['username']).encode('utf-8')],
        }
        entries.append((account['dn'].encode('utf-8'), attributes))
    return render_changes(entries, [('add', 'CustApplications'), ('add', 'DirXML-Associations')])


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('users_csv', type=Path, help='CSV with username, isExternal, and status headers')
    parser.add_argument('--delimiter', type=parse_delimiter, default='tab',
                        help='Input delimiter: tab (default), comma, or one character')
    parser.add_argument('--output-dir', type=Path, default=Path('.'),
                        help='Directory for LDIF and review CSV (default: current directory)')
    parser.add_argument('--output-delimiter', type=parse_delimiter, default='tab',
                        help='Review CSV delimiter: tab (default), comma, or one character')
    args = parser.parse_args(argv)
    try:
        rows = read_csv_rows(args.users_csv, REQUIRED_FIELDS, args.delimiter, allow_nul=True)
        accounts, review, counts = prepare_attributes(rows)
        documents = {args.output_dir / LDIF_NAME: render_attribute_changes(accounts),
                     args.output_dir / REVIEW_NAME: render_csv(REVIEW_FIELDS, review, args.output_delimiter)}
        args.output_dir.mkdir(parents=True, exist_ok=True)
        publish_documents(documents, [args.users_csv])
        print(f"{counts['application']} application rows; {counts['internal']} internal rows; "
              f"{counts['external']} external candidates; {counts['eligible']} eligible accounts; "
              f"{counts['disabled']} disabled accounts; {counts['invalid_status']} invalid-status skips; "
              f"{counts['duplicates']} duplicate rows.", flush=True)
        for path in documents:
            print(f'Written: {path}', flush=True)
        print('Attribute addition files generated. No changes were made in IdM.', flush=True)
    except (UserFileError, ValueError) as exc:
        print(f'Error: {exc}', file=sys.stderr)
        return 1
    except (OSError, UnicodeError, RuntimeError):
        print('Error: could not prepare or write attribute addition files. Check input and output paths.',
              file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
