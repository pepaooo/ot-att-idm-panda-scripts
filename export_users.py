#!/usr/bin/env python3
"""Export all application users into one CSV, flattening profile name/key fields."""

import argparse
import csv
import io
import json
import sys
from http.client import HTTPException
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit
from urllib.request import Request, build_opener

from catalog_auth import (AuthenticationError, NoRedirect, add_auth_arguments, authenticate,
                          endpoint_for_domain, validate_auth_arguments, validate_https_url)
from panda_user_io import UserFileError, parse_delimiter, publish_documents, validate_output_paths


DEFAULT_URL = 'https://app.acme.com.mx/apiQA/v1/users'
FIELDS = ['id', 'username', 'firstname', 'lastname', 'email', 'status', 'isExternal',
          'managerUsername', 'expirationDate', 'lastAccess', 'createdOn',
          'template.name', 'template.key', 'area.name', 'area.key', 'level.name', 'level.key']
PROFILE_ALIASES = {('profile', kind, field): kind + '.' + field
                   for kind in ('template', 'area', 'level') for field in ('name', 'key')}


class ExportError(Exception):
    """An API response cannot produce a complete users export."""


def unique_json_object(pairs: list) -> dict:
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError('Duplicate JSON key')
        result[key] = value
    return result


def reject_json_constant(value: str):
    raise ValueError('Nonfinite JSON constant')


def fetch_users(url: str, token: str, page_size: int,
                status: str = None, is_external: str = None) -> list:
    users = []
    parts = urlsplit(url)
    filters = {key: value for key, value in (('status', status), ('isExternal', is_external))
               if value is not None}
    query = [(key, value) for key, value in parse_qsl(parts.query, keep_blank_values=True)
             if key not in ('page', 'size') and key not in filters]
    query.extend(filters.items())
    opener = build_opener(NoRedirect())
    expected_total = None
    number = 0
    while True:
        page_url = urlunsplit(parts._replace(query=urlencode(query + [('page', number), ('size', page_size)])))
        print(f'Requesting users page {number} (timeout: 30s)...', file=sys.stderr, flush=True)
        try:
            request = Request(page_url, headers={'Authorization': 'Bearer ' + token,
                                                 'Accept': 'application/json'})
            with opener.open(request, timeout=30) as handle:
                payload = json.load(handle, object_pairs_hook=unique_json_object,
                                    parse_constant=reject_json_constant)
        except HTTPError as exc:
            code = exc.code
            exc.close()
            raise ExportError(f'HTTP {code} fetching users page {number}. Check endpoint and authentication.') from None
        except (URLError, OSError, HTTPException):
            raise ExportError(f'Network failure fetching users page {number}.') from None
        except (ValueError, UnicodeError):
            raise ExportError(f'Invalid JSON on users page {number}.') from None
        if not isinstance(payload, dict):
            raise ExportError(f'Expected a JSON object on users page {number}.')
        content, total = payload.get('content'), payload.get('totalPages')
        actual_number, last = payload.get('number'), payload.get('last')
        if (not isinstance(content, list) or any(not isinstance(user, dict) for user in content)
                or type(total) is not int or total < 0 or type(actual_number) is not int
                or actual_number != number or type(last) is not bool):
            raise ExportError(f'Invalid content or pagination metadata on users page {number}.')
        if expected_total is None:
            expected_total = total
        if (total != expected_total or (total == 0 and (number != 0 or content))
                or (total > 0 and number >= total) or last != (number >= total - 1)
                or (not last and not content)):
            raise ExportError(f'Inconsistent pagination metadata on users page {number}.')
        users.extend(content)
        print(f'Users page {number} OK ({number + 1}/{max(total, 1)}): '
              f'{len(content)} users; {len(users)} processed in total.', file=sys.stderr, flush=True)
        if last:
            return users
        number += 1


def flatten_users(users: list) -> tuple:
    """Preserve unknown fields and detect ambiguous flattened column names."""
    origins = {name: (name,) for name in FIELDS[:11]}
    origins.update({name: path for path, name in PROFILE_ALIASES.items()})
    columns = set(FIELDS)
    rows = []

    def visit(value, path, row):
        if isinstance(value, dict) and value:
            for key, child in value.items():
                visit(child, path + (key,), row)
            return
        # Null profile containers represent missing name/key columns, not extra columns.
        if value is None and (path == ('profile',)
                              or path in [('profile', kind) for kind in ('template', 'area', 'level')]):
            return
        name = PROFILE_ALIASES.get(path, '.'.join(path))
        if not name.strip() or (name in origins and origins[name] != path) or name in row:
            raise ExportError('User fields contain ambiguous flattened column names.')
        origins[name] = path
        columns.add(name)
        if value is None:
            cell = ''
        elif isinstance(value, str):
            cell = value
        else:
            cell = json.dumps(value, ensure_ascii=False, separators=(',', ':'), allow_nan=False)
        cell.encode('utf-8')
        row[name] = cell

    try:
        for user in users:
            if not isinstance(user, dict):
                raise ExportError('Expected every user to be a JSON object.')
            row = {}
            for key, value in user.items():
                visit(value, (key,), row)
            rows.append(row)
    except (ValueError, UnicodeError, TypeError, RecursionError):
        raise ExportError('User fields could not be represented as UTF-8 CSV.') from None
    return FIELDS + sorted(columns - set(FIELDS)), rows


def render_users_csv(headers: list, rows: list, delimiter: str) -> bytes:
    buffer = io.StringIO(newline='')
    writer = csv.DictWriter(buffer, fieldnames=headers, delimiter=delimiter, lineterminator='\n')
    writer.writeheader()
    writer.writerows(rows)
    return buffer.getvalue().encode('utf-8')


def page_size_argument(value: str) -> int:
    try:
        number = int(value)
    except ValueError:
        raise argparse.ArgumentTypeError('page size must be an integer from 1 to 100') from None
    if not 1 <= number <= 100:
        raise argparse.ArgumentTypeError('page size must be an integer from 1 to 100')
    return number


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    add_auth_arguments(parser)
    parser.add_argument('--url', help='Full users endpoint URL (HTTPS); overrides --domain for users')
    parser.add_argument('--status', type=lambda value: value.strip().upper(), choices=('E', 'D'),
                        help='Filter API users by status E or D (default: unspecified)')
    parser.add_argument('--is-external', type=lambda value: value.strip().lower(), choices=('true', 'false'),
                        help='Filter API users by isExternal true or false (default: unspecified)')
    parser.add_argument('--page-size', type=page_size_argument, default=100, help='Users per page: 1–100 (default: 100)')
    parser.add_argument('--output', type=Path, default=Path('users.csv'), help='Users CSV path (default: users.csv)')
    parser.add_argument('--delimiter', type=parse_delimiter, default='tab', help='tab (default), comma, or one character')
    args = parser.parse_args(argv)
    validate_auth_arguments(parser, args)
    if args.url is None:
        args.url = endpoint_for_domain(DEFAULT_URL, args.domain)
    if not validate_https_url(args.url):
        parser.error('--url must be an HTTPS URL without credentials, controls, whitespace, or a fragment')
    try:
        inputs = [args.credentials_file] if args.credentials_file is not None else []
        args.output.parent.mkdir(parents=True, exist_ok=True)
        validate_output_paths([args.output], inputs)
        token = args.token if args.token is not None else authenticate(args.credentials_file, args.auth_url)
        users = fetch_users(args.url, token, args.page_size,
                            status=args.status, is_external=args.is_external)
        headers, rows = flatten_users(users)
        document = render_users_csv(headers, rows, args.delimiter)
        publish_documents({args.output: document}, inputs)
        print(f'{args.output}: {len(rows)} users; {len(headers)} columns.', flush=True)
        print('Users export completed successfully.', flush=True)
    except (AuthenticationError, ExportError, UserFileError) as exc:
        print(f'Error: {exc}', file=sys.stderr)
        return 1
    except (OSError, ValueError, UnicodeError, csv.Error, RecursionError):
        print('Error: could not process the users request or write the CSV output.', file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
