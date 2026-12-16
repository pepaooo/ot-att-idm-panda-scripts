#!/usr/bin/env python3
"""Generate Proveedores account LDIF, two role-assignment CSVs, and a review CSV."""

import argparse
import base64
import csv
import io
import sys
import unicodedata
from pathlib import Path

from panda_user_io import UserFileError, parse_delimiter, publish_documents, read_csv_rows


APPLICATION_FIELDS = ('username', 'firstname', 'lastname', 'email', 'isExternal',
                      'managerUsername', 'template.key', 'area.key', 'level.key', 'status')
PROFILE_FIELDS = ('template.key', 'area.key', 'level.key')
ACCOUNT_BASE_DN = 'ou=proveedores,ou=accounts,ou=att,o=data'
ASSOCIATION_DRIVER_DN = 'cn=MID-PANDA,cn=DriverSet1,ou=idm,ou=services,o=system'
ACCOUNT_ROLE_DN = ('cn=PANDA-Account,cn=Level10,cn=RoleDefs,cn=RoleConfig,cn=AppConfig,'
                   'cn=User Application Driver,cn=DriverSet1,ou=idm,ou=services,o=system')
OBJECT_CLASSES = ('CustomUser', 'DirXML-EntitlementRecipient', 'inetOrgPerson',
                  'ndsLoginProperties', 'nrfIdentity', 'organizationalPerson', 'Person', 'Top')
ASSIGNMENT_FIELDS = ('cn-role-10', 'member')
REVIEW_FIELDS = ('sourceRow', 'username', 'profileId', 'managerUsername', 'action', 'reason')


class ConversionError(Exception):
    """Application data or lookups cannot produce unambiguous provisioning files."""


def has_controls(value: str) -> bool:
    return any(unicodedata.category(char) == 'Cc' for char in value)


def parse_email_affix(value: str) -> str:
    if has_controls(value):
        raise argparse.ArgumentTypeError('email prefix/suffix must not contain control characters')
    try:
        value.encode('utf-8')
    except UnicodeError:
        raise argparse.ArgumentTypeError('email prefix/suffix must contain valid Unicode') from None
    return value


def load_role_mapping(path: Path, delimiter: str) -> dict:
    roles = {}
    for number, row in enumerate(read_csv_rows(path, ('Id', 'DN'), delimiter), start=1):
        identifier, dn = row['Id'], row['DN']
        if not identifier.strip() or not dn.strip() or has_controls(identifier) or has_controls(dn):
            raise ConversionError(f'Role mapping record {number}: Id and DN must be nonblank and contain no controls.')
        if identifier in roles and roles[identifier] != dn:
            raise ConversionError(f'Role mapping record {number}: conflicting DNs for a duplicate Id.')
        roles[identifier] = dn
    return roles


def load_manager_lookup(path: Path, delimiter: str, encoding: str) -> dict:
    managers = {}
    for number, row in enumerate(read_csv_rows(path, ('cn', 'dn'), delimiter, encoding), start=1):
        cn, dn = row['cn'], row['dn']
        if not cn.strip() or not dn.strip() or has_controls(cn) or has_controls(dn):
            raise ConversionError(f'IdM record {number}: cn and dn must be nonblank and contain no controls.')
        key = cn.casefold()
        if key in managers and managers[key] != dn:
            raise ConversionError(f'IdM record {number}: conflicting DNs for a duplicate cn.')
        managers[key] = dn
    return managers


def escape_rdn(value: str) -> str:
    """Escape one CN value, preserving the original attribute value separately."""
    escaped = []
    for index, char in enumerate(value):
        if (char in ',+"\\<>;=' or (char == '#' and index == 0)
                or (char == ' ' and index in (0, len(value) - 1))):
            escaped.append('\\' + char)
        elif char == '\0':
            escaped.append('\\00')
        else:
            escaped.append(char)
    return ''.join(escaped)


def prepare_accounts(rows: list, roles: dict, managers: dict,
                     include_unmapped_users: bool = False) -> tuple:
    accounts, review = [], []
    seen_users, seen_profiles = {}, {}
    counts = {'application': len(rows), 'external': 0, 'accepted': 0,
              'assigned': 0, 'ldif_only': 0, 'skipped': 0, 'invalid_status': 0,
              'duplicates': 0, 'omitted_managers': 0}

    def notice(number, row, profile_id, action, reason):
        review.append({'sourceRow': number, 'username': row['username'], 'profileId': profile_id,
                       'managerUsername': row['managerUsername'], 'action': action, 'reason': reason})

    for number, row in enumerate(rows, start=1):
        selector = row['isExternal'].strip().casefold()
        if selector in ('false', '0'):
            continue
        if selector not in ('true', '1'):
            raise ConversionError(f'Application record {number}: isExternal must be true, false, 1, or 0.')
        counts['external'] += 1
        keys = tuple(row[field] for field in PROFILE_FIELDS)
        profile_id = '-'.join(keys)
        for field in ('username', 'firstname', 'lastname', 'email'):
            if not row[field].strip():
                raise ConversionError(f'Application record {number}: {field} must be nonblank.')
        if has_controls(row['username']) or has_controls(row['email']):
            raise ConversionError(f'Application record {number}: username and email must not contain controls.')
        status = row['status'].strip().upper()
        if status not in ('E', 'D'):
            counts['invalid_status'] += 1
            notice(number, row, profile_id, 'skipped', 'Invalid application status; expected E or D.')
            continue
        vendor_code = row.get('cve_vendor', '')
        if not vendor_code.strip():
            vendor_code = ''
        fingerprint = tuple(status if field == 'status' else row[field]
                            for field in APPLICATION_FIELDS if field != 'isExternal') + (vendor_code,)
        username_key = row['username'].casefold()
        if username_key in seen_users:
            if seen_users[username_key] != fingerprint:
                raise ConversionError(f'Application record {number}: conflicting data for a duplicate username.')
            counts['duplicates'] += 1
            notice(number, row, profile_id, 'duplicate_ignored', 'Identical account data already processed.')
            continue
        seen_users[username_key] = fingerprint
        if all(key.strip() for key in keys):
            if profile_id in seen_profiles and seen_profiles[profile_id] != keys:
                raise ConversionError(f'Application record {number}: different profile keys produce the same profileId.')
            seen_profiles[profile_id] = keys
        role_dn = roles.get(profile_id) if all(key.strip() for key in keys) else None
        if role_dn is None:
            reason = 'Blank profile key.' if not all(key.strip() for key in keys) else 'No matching profile role mapping.'
            if not include_unmapped_users:
                counts['skipped'] += 1
                notice(number, row, profile_id, 'skipped', reason)
                continue
            notice(number, row, profile_id, 'ldif_only', reason)
        manager = row['managerUsername']
        manager_dn = managers.get(manager.casefold()) if manager.strip() else None
        if manager_dn is None:
            counts['omitted_managers'] += 1
            reason = 'Manager not supplied.' if not manager.strip() else 'Manager cn not found in IdM input.'
            notice(number, row, profile_id, 'manager_omitted', reason)
        accounts.append({**{field: row[field] for field in APPLICATION_FIELDS},
                         'dn': f"cn={escape_rdn(row['username'])},{ACCOUNT_BASE_DN}",
                         'status': status, 'cve_vendor': vendor_code,
                         'profileId': profile_id, 'roleDN': role_dn, 'managerDN': manager_dn})
    counts['accepted'] = len(accounts)
    counts['assigned'] = sum(account['roleDN'] is not None for account in accounts)
    counts['ldif_only'] = counts['accepted'] - counts['assigned']
    return accounts, review, counts


def ldif_line(name: str, value: str) -> str:
    """LDIF encoding is independent of escaping an RDN inside a DN value."""
    if (value.startswith((' ', ':', '<')) or value.endswith(' ')
            or any(ord(char) < 0x20 or ord(char) > 0x7e for char in value)):
        encoded = base64.b64encode(value.encode('utf-8')).decode('ascii')
        line = name + ':: ' + encoded
    else:
        line = name + ': ' + value
    physical = [line[:76]]
    remaining = line[76:]
    while remaining:
        physical.append(' ' + remaining[:75])
        remaining = remaining[75:]
    return '\n'.join(physical) + '\n'


def render_ldif(accounts: list, omit_panda_attributes: bool = False,
                email_prefix: str = '', email_suffix: str = '') -> bytes:
    document = ['version: 1\n\n']
    for account in accounts:
        attributes = [('dn', account['dn']), ('cn', account['username'])]
        if not omit_panda_attributes and account['status'] == 'E':
            attributes.extend([('CustApplications', 'PANDA'),
                               ('DirXML-Associations', ASSOCIATION_DRIVER_DN + '#1#' + account['username'])])
        vendor_code = account.get('cve_vendor', '')
        if vendor_code.strip():
            attributes.append(('CustPndVendor', vendor_code))
        attributes.extend([('fullName', account['firstname'] + ' ' + account['lastname']),
                      ('givenName', account['firstname']), ('sn', account['lastname']),
                      ('loginDisabled', {'E': 'FALSE', 'D': 'TRUE'}[account['status']]),
                      ('mail', email_prefix + account['email'] + email_suffix)])
        if account['managerDN'] is not None:
            attributes.append(('manager', account['managerDN']))
        attributes.extend(('objectClass', name) for name in OBJECT_CLASSES)
        document.extend(ldif_line(name, value) for name, value in attributes)
        document.append('\n')
    return ''.join(document).encode('utf-8')


def render_csv(headers: tuple, rows: list, delimiter: str) -> bytes:
    buffer = io.StringIO(newline='')
    writer = csv.DictWriter(buffer, fieldnames=headers, delimiter=delimiter, lineterminator='\n')
    writer.writeheader()
    writer.writerows(rows)
    return buffer.getvalue().encode('utf-8')


def build_documents(accounts: list, review_rows: list, output_dir: Path, delimiter: str,
                    omit_panda_attributes: bool = False, email_prefix: str = '',
                    email_suffix: str = '') -> dict:
    dns = [account['dn'] for account in accounts]
    if len(dns) != len(set(dns)):
        raise ConversionError('Accepted accounts must have distinct DNs.')
    mapped = [account for account in accounts if account['roleDN'] is not None]
    mapped_dns = [account['dn'] for account in mapped]
    profiles = [{'cn-role-10': account['roleDN'], 'member': account['dn']} for account in mapped]
    account_roles = [{'cn-role-10': ACCOUNT_ROLE_DN, 'member': account['dn']} for account in mapped]
    if ([row['member'] for row in profiles] != mapped_dns
            or [row['member'] for row in account_roles] != mapped_dns
            or not set(mapped_dns).issubset(dns)):
        raise ConversionError('Both assignment lists must match the mapped subset of LDIF accounts.')
    return {output_dir / 'proveedores.ldif': render_ldif(accounts, omit_panda_attributes=omit_panda_attributes,
                                                        email_prefix=email_prefix, email_suffix=email_suffix),
            output_dir / 'asignacionesRolesPerfil.csv': render_csv(ASSIGNMENT_FIELDS, profiles, delimiter),
            output_dir / 'asignacionesRolesCuenta.csv': render_csv(ASSIGNMENT_FIELDS, account_roles, delimiter),
            output_dir / 'revisionProveedores.csv': render_csv(REVIEW_FIELDS, review_rows, delimiter)}


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('users_csv', type=Path, help='Application users CSV, selected by header names')
    parser.add_argument('--role-mapping', type=Path, required=True, help='Profile Id-to-DN CSV (comma-separated by default)')
    parser.add_argument('--idm-users', type=Path, required=True, help='Manager lookup CSV with cn and dn headers')
    parser.add_argument('--output-dir', type=Path, default=Path('.'), help='Provisioning directory (default: current directory)')
    parser.add_argument('--include-unmapped-users', action='store_true',
                        help='Include users without a mapped profile in LDIF only; omit them from both role CSVs')
    parser.add_argument('--omit-panda-attributes', action='store_true',
                        help='Omit both CustApplications and DirXML-Associations from every LDIF account')
    parser.add_argument('--email-prefix', type=parse_email_affix, default='', metavar='TEXT',
                        help='Literal text before the complete LDIF email address (default: empty)')
    parser.add_argument('--email-suffix', type=parse_email_affix, default='', metavar='TEXT',
                        help='Literal text after the complete LDIF email address (default: empty)')
    for flag, default in (('--delimiter', 'tab'), ('--role-delimiter', 'comma'),
                          ('--idm-delimiter', 'tab'), ('--output-delimiter', 'tab')):
        parser.add_argument(flag, type=parse_delimiter, default=default,
                            help=f'tab, comma, or one character (default: {default})')
    parser.add_argument('--idm-encoding', default='utf-8-sig', help='IdM input encoding (default: utf-8-sig)')
    args = parser.parse_args(argv)
    try:
        roles = load_role_mapping(args.role_mapping, args.role_delimiter)
        managers = load_manager_lookup(args.idm_users, args.idm_delimiter, args.idm_encoding)
        users = read_csv_rows(args.users_csv, APPLICATION_FIELDS, args.delimiter)
        accounts, review, counts = prepare_accounts(users, roles, managers, args.include_unmapped_users)
        documents = build_documents(accounts, review, args.output_dir, args.output_delimiter,
                                    omit_panda_attributes=args.omit_panda_attributes,
                                    email_prefix=args.email_prefix, email_suffix=args.email_suffix)
        args.output_dir.mkdir(parents=True, exist_ok=True)
        publish_documents(documents, [args.users_csv, args.role_mapping, args.idm_users])
        print(f"{counts['application']} application rows; {counts['external']} external candidates; "
              f"{counts['accepted']} accepted LDIF accounts; {counts['assigned']} assigned accounts; "
              f"{counts['ldif_only']} LDIF-only accounts; {counts['skipped']} skipped profiles; "
              f"{counts['invalid_status']} invalid-status skips; "
              f"{counts['duplicates']} duplicate rows; {counts['omitted_managers']} omitted managers.", flush=True)
        for path in documents:
            print(f'Written: {path}', flush=True)
        print('Provisioning files generated successfully. No changes were made in IdM.', flush=True)
    except (ConversionError, UserFileError) as exc:
        print(f'Error: {exc}', file=sys.stderr)
        return 1
    except (OSError, ValueError, UnicodeError, csv.Error, RuntimeError):
        print('Error: could not prepare or write provisioning files. Check the input and output paths.', file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
