#!/usr/bin/env python3
"""PUT selected firstname, lastname, and email CSV values and report every account outcome."""

import argparse
import csv
import json
import sys
import unicodedata
from http.client import HTTPException
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, build_opener

from catalog_auth import (AuthenticationError, add_auth_arguments, authenticate,
                          endpoint_for_domain, validate_auth_arguments)
from panda_user_io import UserFileError, parse_delimiter, read_csv_rows, validate_output_paths
from update_user_status import StatusNoRedirect, load_usernames, status_url, validate_url_template


DEFAULT_URL = 'https://app.acme.com.mx/apiQA/v1/users/{username}'
ALLOWED_FIELDS = ('firstname', 'lastname', 'email')
RESULT_FIELDS = ('username', 'fields', 'result', 'httpStatus', 'message')


def load_updates(path: Path, fields: list, delimiter: str) -> list:
    """Validate the whole source and retain original strings for selected fields."""
    rows = read_csv_rows(path, ('username', *fields), delimiter, allow_nul=True)
    load_usernames([row['username'] for row in rows], None, delimiter)
    updates = []
    for number, row in enumerate(rows, start=1):
        values = {field: row[field] for field in fields}
        empty_fields = []
        for field, value in values.items():
            try:
                value.encode('utf-8')
            except UnicodeError:
                raise ValueError(f'Input record {number}: selected {field} must contain valid Unicode.') from None
            if not value.strip():
                empty_fields.append(field)
            elif any(unicodedata.category(char) == 'Cc' for char in value):
                raise ValueError(f'Input record {number}: nonblank selected {field} must contain no controls.')
        updates.append({'username': row['username'], 'values': values, 'empty_fields': empty_fields})
    return updates


def print_summary(counts: dict, output: Path, incomplete: bool = False) -> None:
    print(f"{counts['input']} input; {counts['skipped']} skipped; {counts['attempted']} attempted; "
          f"{counts['success']} success; {counts['failure']} failure; {counts['unknown']} unknown.", flush=True)
    print(f'Report: {output}' + (' (incomplete)' if incomplete else ''), flush=True)


def put_user_data(opener, url: str, token: str, values: dict) -> dict:
    """Send only selected input values and classify HTTP or uncertain outcomes."""
    try:
        request = Request(url, method='PUT', data=json.dumps(values, ensure_ascii=False).encode('utf-8'),
                          headers={'Authorization': 'Bearer ' + token,
                                   'Content-Type': 'application/json', 'Accept': 'application/json'})
        with opener.open(request, timeout=30) as response:
            code = response.status
    except HTTPError as exc:
        code = exc.code
        try:
            exc.close()
        except (OSError, HTTPException):
            pass
    except (URLError, OSError, HTTPException, ValueError) as exc:
        return {'result': 'unknown', 'httpStatus': '',
                'message': f'{type(exc).__name__}: no reliable response; outcome unknown; not retried.'}
    return {'result': 'success' if 200 <= code < 300 else 'failure', 'httpStatus': code,
            'message': f'HTTP {code}: request accepted.' if 200 <= code < 300 else f'HTTP {code}: request failed.'}


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    add_auth_arguments(parser)
    parser.add_argument('--input-file', type=Path, required=True, help='UTF-8 CSV with username and selected field headers')
    parser.add_argument('--field', action='append', required=True, choices=ALLOWED_FIELDS,
                        help='Column to update; repeat to select multiple fields')
    parser.add_argument('--delimiter', type=parse_delimiter, default='tab',
                        help='Input delimiter: tab (default), comma, or one character')
    parser.add_argument('--url', help='Full HTTPS user URL template with {username} in its path')
    parser.add_argument('--output', type=Path, default=Path('user-data-results.csv'),
                        help='Incremental comma-separated results (default: user-data-results.csv)')
    args = parser.parse_args(argv)
    validate_auth_arguments(parser, args)
    fields = list(dict.fromkeys(args.field))
    try:
        args.url = validate_url_template(args.url if args.url is not None else
                                         endpoint_for_domain(DEFAULT_URL, args.domain))
    except ValueError as exc:
        parser.error(str(exc))
    try:
        updates = load_updates(args.input_file, fields, args.delimiter)
        inputs = [args.input_file] + ([args.credentials_file] if args.credentials_file is not None else [])
        args.output.parent.mkdir(parents=True, exist_ok=True)
        validate_output_paths([args.output], inputs)
    except (UserFileError, ValueError) as exc:
        print(f'Error: {exc}', file=sys.stderr)
        return 1
    except (OSError, RuntimeError):
        print('Error: could not prepare the report path. Check its directory and permissions.', file=sys.stderr)
        return 1

    eligible = any(not update['empty_fields'] for update in updates)
    try:
        token = (args.token if args.token is not None else
                 authenticate(args.credentials_file, args.auth_url)) if eligible else None
    except AuthenticationError as exc:
        print(f'Error: {exc}', file=sys.stderr)
        return 1

    counts = dict.fromkeys(('input', 'skipped', 'attempted', 'success', 'failure', 'unknown'), 0)
    counts['input'] = len(updates)
    opener = build_opener(StatusNoRedirect()) if eligible else None
    try:
        with args.output.open('w', encoding='utf-8', newline='') as report:
            writer = csv.DictWriter(report, fieldnames=RESULT_FIELDS, lineterminator='\n')
            writer.writeheader()
            report.flush()
            for number, update in enumerate(updates, start=1):
                if update['empty_fields']:
                    counts['skipped'] += 1
                    result = {'result': 'skipped', 'httpStatus': '',
                              'message': 'Empty selected fields: ' + ', '.join(update['empty_fields']) + '.'}
                else:
                    print(f"[{number}/{len(updates)}] Updating {update['username']!r} "
                          f"fields {','.join(fields)} (timeout: 30s)...", file=sys.stderr, flush=True)
                    counts['attempted'] += 1
                    result = put_user_data(opener, status_url(args.url, update['username']), token, update['values'])
                    counts[result['result']] += 1
                writer.writerow({'username': update['username'], 'fields': ','.join(fields), **result})
                report.flush()
                print(f"[{number}/{len(updates)}] {result['result']}: {result['message']}",
                      file=sys.stderr, flush=True)
    except (OSError, UnicodeError, csv.Error, ValueError):
        print('Error: could not write or close the results report; processing stopped. '
              'The report may be incomplete and the latest operation may have no saved result. '
              'Already submitted changes cannot be rolled back.', file=sys.stderr, flush=True)
        print_summary(counts, args.output, incomplete=True)
        return 1
    print_summary(counts, args.output)
    return 1 if counts['skipped'] or counts['failure'] or counts['unknown'] else 0


if __name__ == '__main__':
    sys.exit(main())
