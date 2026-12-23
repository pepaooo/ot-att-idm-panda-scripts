#!/usr/bin/env python3
"""Enable or disable application accounts with sequential PATCH requests and a CSV report."""

import argparse
import csv
import json
import re
import sys
import unicodedata
from http.client import HTTPException
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlsplit
from urllib.request import Request, build_opener

from catalog_auth import (AuthenticationError, NoRedirect, add_auth_arguments, authenticate,
                          endpoint_for_domain, validate_auth_arguments, validate_https_url)
from panda_user_io import UserFileError, parse_delimiter, read_csv_rows, validate_output_paths


DEFAULT_URL = 'https://app.acme.com.mx/apiQA/v1/users/{username}/status'
RESULT_FIELDS = ('username', 'status', 'result', 'httpStatus', 'message')


class StatusNoRedirect(NoRedirect):
    """Reject redirects before urllib attempts to parse a Location header."""

    def http_error_302(self, request, response, code, message, headers):
        raise HTTPError(request.full_url, code, message, headers, response)

    http_error_301 = http_error_303 = http_error_307 = http_error_308 = http_error_302


def load_usernames(usernames, input_file, delimiter) -> list:
    """Validate all names without changing spelling, spaces, order, or duplicates."""
    if (usernames is None) == (input_file is None):
        raise ValueError('Specify usernames or an input CSV, not both.')
    names = (list(usernames) if input_file is None else
             [row['username'] for row in read_csv_rows(input_file, ('username',), delimiter)])
    for number, name in enumerate(names, start=1):
        if not name or any(unicodedata.category(char) == 'Cc' for char in name):
            raise ValueError(f'Input record {number}: username must be nonempty and contain no controls.')
        try:
            name.encode('utf-8')
        except UnicodeError:
            raise ValueError(f'Input record {number}: username must contain valid Unicode.') from None
    return names


def validate_url_template(template: str) -> str:
    """Accept one username placeholder in an otherwise valid HTTPS URL path."""
    try:
        parts = urlsplit(template)
        remainder = template.replace('{username}', '')
        valid = (template.count('{username}') == 1 and parts.path.count('{username}') == 1
                 and '{' not in remainder and '}' not in remainder
                 and re.search(r'%(?![0-9a-fA-F]{2})', parts.path) is None
                 and validate_https_url(template.replace('{username}', 'username')))
        template.encode('ascii')
    except (ValueError, UnicodeError):
        valid = False
    if not valid:
        raise ValueError('--url must be an HTTPS URL with exactly one {username} in its path, '
                         'no other placeholders, malformed path escapes, credentials, whitespace, or fragment; '
                         'encode any non-ASCII URL text.')
    return template


def status_url(template: str, username: str) -> str:
    encoded = quote(username, safe='')
    # quote always leaves dots unescaped, even when safe is empty.
    if encoded in ('.', '..'):
        encoded = encoded.replace('.', '%2E')
    return template.replace('{username}', encoded)


def patch_status(opener, url: str, token: str, status: str) -> dict:
    """Return an HTTP outcome without reading or printing response bodies."""
    try:
        request = Request(url, method='PATCH', data=json.dumps({'status': status}).encode('utf-8'),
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


def print_summary(counts: dict, output: Path, incomplete: bool = False) -> None:
    print(f"{counts['attempted']} attempted; {counts['success']} success; "
          f"{counts['failure']} failure; {counts['unknown']} unknown.", flush=True)
    print(f'Report: {output}' + (' (incomplete)' if incomplete else ''), flush=True)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    add_auth_arguments(parser)
    parser.add_argument('--status', required=True, type=lambda value: value.strip().upper(),
                        choices=('E', 'D'), help='E to enable, D to disable; applies to all inputs')
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument('--username', action='append', help='Exact username; repeat for multiple accounts')
    source.add_argument('--input-file', type=Path, help='UTF-8 CSV with a username header')
    parser.add_argument('--delimiter', type=parse_delimiter, default='tab',
                        help='Input CSV delimiter: tab (default), comma, or one character')
    parser.add_argument('--url', help='Full HTTPS status URL template with {username} in its path')
    parser.add_argument('--output', type=Path, default=Path('status-update-results.csv'),
                        help='Incremental comma-separated results (default: status-update-results.csv)')
    args = parser.parse_args(argv)
    validate_auth_arguments(parser, args)
    try:
        args.url = validate_url_template(args.url if args.url is not None else
                                         endpoint_for_domain(DEFAULT_URL, args.domain))
    except ValueError as exc:
        parser.error(str(exc))
    try:
        names = load_usernames(args.username, args.input_file, args.delimiter)
        inputs = [path for path in (args.input_file, args.credentials_file) if path is not None]
        args.output.parent.mkdir(parents=True, exist_ok=True)
        validate_output_paths([args.output], inputs)
    except (UserFileError, ValueError) as exc:
        print(f'Error: {exc}', file=sys.stderr)
        return 1
    except (OSError, RuntimeError):
        print('Error: could not prepare the report path. Check its directory and permissions.', file=sys.stderr)
        return 1
    try:
        token = (args.token if args.token is not None else
                 authenticate(args.credentials_file, args.auth_url)) if names else None
    except AuthenticationError as exc:
        print(f'Error: {exc}', file=sys.stderr)
        return 1

    counts = dict.fromkeys(('attempted', 'success', 'failure', 'unknown'), 0)
    opener = build_opener(StatusNoRedirect()) if names else None
    try:
        with args.output.open('w', encoding='utf-8', newline='') as report:
            writer = csv.DictWriter(report, fieldnames=RESULT_FIELDS, lineterminator='\n')
            writer.writeheader()
            report.flush()
            for number, name in enumerate(names, start=1):
                print(f'[{number}/{len(names)}] Updating {name!r} to {args.status} (timeout: 30s)...',
                      file=sys.stderr, flush=True)
                counts['attempted'] += 1
                result = patch_status(opener, status_url(args.url, name), token, args.status)
                counts[result['result']] += 1
                writer.writerow({'username': name, 'status': args.status, **result})
                report.flush()
                print(f"[{number}/{len(names)}] {result['result']}: {result['message']}",
                      file=sys.stderr, flush=True)
    except (OSError, UnicodeError, csv.Error, ValueError):
        print('Error: could not write or close the results report; processing stopped. '
              'The report may be incomplete and the latest operation may have no saved result. '
              'Already submitted changes cannot be rolled back.', file=sys.stderr, flush=True)
        print_summary(counts, args.output, incomplete=True)
        return 1
    print_summary(counts, args.output)
    return 1 if counts['failure'] or counts['unknown'] else 0


if __name__ == '__main__':
    sys.exit(main())
