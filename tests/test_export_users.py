import contextlib
import csv
import io
import json
import os
import tempfile
import unittest
from http.client import IncompleteRead
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, urlsplit

import export_users as exporter
from test_catalog_auth import login_response


HEADERS = ['id', 'username', 'firstname', 'lastname', 'email', 'status', 'isExternal',
           'managerUsername', 'expirationDate', 'lastAccess', 'createdOn',
           'template.name', 'template.key', 'area.name', 'area.key', 'level.name', 'level.key']


def user(username='vendor01', **changes):
    result = {'id': 48833, 'username': username, 'firstname': 'Jane', 'lastname': 'Angilo Cab',
              'email': 'vendor@example.test', 'status': 'E', 'isExternal': True,
              'managerUsername': None, 'expirationDate': '2027-03-14', 'lastAccess': None,
              'createdOn': '2026-12-14T19:40:38.807Z',
              'profile': {'template': {'name': 'Vendor Administrativo', 'key': '005'},
                          'area': {'name': 'Vendor', 'key': 'VEN'},
                          'level': {'name': 'Other', 'key': 'ULOTH'}}}
    result.update(changes)
    return result


def page(content, number=0, total=1):
    return {'content': content, 'number': number, 'totalPages': total,
            'last': number >= total - 1, 'size': 100, 'numberOfElements': len(content)}


def response(payload):
    return io.BytesIO(json.dumps(payload).encode('utf-8'))


class UsersExportTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.directory = Path(temp.name)
        self.output = self.directory / 'users.csv'
        self.credentials = self.directory / 'credentials.json'
        self.credentials.write_text('{"username":"user","password":"PASSWORD"}')
        patcher = patch('export_users.build_opener')
        self.opener = patcher.start().return_value
        self.addCleanup(patcher.stop)

    def run_cli(self, extra=(), credentials=False):
        source = ['--credentials-file', str(self.credentials)] if credentials else ['--token', 'SECRET']
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = exporter.main([*source, '--output', str(self.output), *extra])
        return code, out.getvalue(), err.getvalue()

    def read_csv(self, delimiter='\t'):
        with self.output.open(encoding='utf-8', newline='') as handle:
            reader = csv.DictReader(handle, delimiter=delimiter)
            rows = list(reader)
            return reader.fieldnames, rows

    def test_all_pages_start_zero_query_and_request_defaults(self):
        self.opener.open.side_effect = [response(page([user()], 0, 2)),
                                        response(page([user('second', later={'flag': False})], 1, 2))]
        code, out, err = self.run_cli(['--url', 'https://real.test/users?active=true&page=90&size=3'])
        self.assertEqual(code, 0, err)
        for n, call in enumerate(self.opener.open.call_args_list):
            request = call.args[0]
            self.assertEqual(parse_qs(urlsplit(request.full_url).query),
                             {'active': ['true'], 'page': [str(n)], 'size': ['100']})
            self.assertEqual(request.get_header('Authorization'), 'Bearer SECRET')
            self.assertEqual(call.kwargs, {'timeout': 30})
        headers, rows = self.read_csv()
        self.assertEqual(headers, HEADERS + ['later.flag'])
        self.assertEqual([row['username'] for row in rows], ['vendor01', 'second'])
        self.assertEqual(rows[0]['template.key'], '005')
        self.assertEqual(rows[0]['isExternal'], 'true')
        self.assertEqual(rows[0]['managerUsername'], '')
        self.assertEqual(rows[1]['later.flag'], 'false')
        self.assertIn('page 0', err)
        self.assertIn('2 users', out)
        self.assertNotIn('SECRET', out + err)
        self.assertNotIn('vendor01', out + err)

    def test_domain_and_explicit_urls_and_single_login(self):
        for overrides in ([], ['--url', 'https://catalog.test/custom', '--auth-url', 'https://login.test/custom']):
            with self.subTest(overrides=overrides), patch('catalog_auth.build_opener') as login:
                login.return_value.open.return_value = login_response()
                self.opener.open.side_effect = [response(page([user()], 0, 2)), response(page([], 1, 2))]
                code, _, err = self.run_cli(['--domain', 'real.test:8443', '--page-size', '1', *overrides], True)
                self.assertEqual(code, 0, err)
                login.return_value.open.assert_called_once()
                self.assertEqual(login.return_value.open.call_args.args[0].full_url,
                                 'https://login.test/custom' if overrides else 'https://real.test:8443/apiQA/auth-server/login')
                request = self.opener.open.call_args.args[0]
                self.assertEqual(request.full_url,
                                 ('https://catalog.test/custom' if overrides else 'https://real.test:8443/apiQA/v1/users') + '?page=1&size=1')
                self.assertEqual(request.get_header('Authorization'), 'Bearer SECRET_TOKEN')

    def test_raw_token_default_endpoint_and_empty_results(self):
        self.opener.open.return_value = response(page([], total=0))
        with patch('catalog_auth.build_opener') as login:
            code, _, err = self.run_cli()
            self.assertEqual(code, 0, err)
            login.assert_not_called()
        self.assertEqual(self.opener.open.call_args.args[0].full_url,
                         'https://app.acme.com.mx/apiQA/v1/users?page=0&size=100')
        self.assertEqual(self.read_csv(), (HEADERS, []))

    def test_flatten_and_csv_round_trip(self):
        record = user(firstname=' Área, "A"\nNext\rEnd ', lastAccess=3.5,
                      extra={'arr': [1, True, None], 'empty': {}}, profile=None)
        headers, rows = exporter.flatten_users([record, {}])
        document = exporter.render_users_csv(headers, rows, ',')
        parsed = list(csv.DictReader(io.StringIO(document.decode(), newline='')))
        self.assertEqual(parsed[0]['firstname'], record['firstname'])
        self.assertEqual(parsed[0]['extra.arr'], '[1,true,null]')
        self.assertEqual(parsed[0]['extra.empty'], '{}')
        self.assertEqual(parsed[0]['lastAccess'], '3.5')
        self.assertEqual(parsed[0]['area.key'], '')
        self.assertTrue(all(value == '' for value in parsed[1].values()))

    def test_flatten_collisions_within_and_across_users(self):
        for records in ([{'a.b': 1, 'a': {'b': 2}}], [{'a.b': 1}, {'a': {'b': 2}}],
                        [user(**{'template.key': 'fake'})], [{'username.value': 1, 'username': {'value': 2}}],
                        [{' ': 'not a usable header'}]):
            with self.subTest(records=records), self.assertRaises(exporter.ExportError):
                exporter.flatten_users(records)

    def test_duplicate_json_keys_and_nonfinite_constants_never_replace_output(self):
        invalid_objects = [b'{"content":[{"username":"first","username":"second"}],"number":1,"totalPages":2,"last":true}',
                           b'{"content":[{"profile":{"template":{"key":"5","key":"6"}}}],"number":1,"totalPages":2,"last":true}',
                           b'{"content":[],"content":[],"number":1,"totalPages":2,"last":true}']
        invalid_objects += [b'{"content":[],"number":1,"totalPages":2,"last":true,"ignored":' + value + b'}'
                            for value in (b'NaN', b'Infinity', b'-Infinity')]
        for document in invalid_objects:
            with self.subTest(document=document):
                self.output.write_text('old')
                self.opener.open.side_effect = [response(page([user()], 0, 2)), io.BytesIO(document)]
                code, _, _ = self.run_cli()
                self.assertEqual(code, 1)
                self.assertEqual(self.output.read_text(), 'old')

    def test_standalone_carriage_returns_survive_csv_round_trip(self):
        headers, rows = exporter.flatten_users([user(firstname='First\rNext')])
        document = exporter.render_users_csv(headers, rows, '\t')
        parsed = list(csv.DictReader(io.StringIO(document.decode(), newline=''), delimiter='\t'))
        self.assertEqual(len(parsed), 1)
        self.assertEqual(parsed[0]['firstname'], 'First\rNext')

    def test_invalid_pagination_or_json_preserves_output(self):
        payloads = [None, [], {}, page([None]), page([], total=2), page([user()], number=1),
                    dict(page([]), last=False), dict(page([]), number=True),
                    dict(page([]), totalPages=-1), page([user()], total=0)]
        for payload in payloads:
            with self.subTest(payload=payload):
                self.output.write_text('old')
                self.opener.open.return_value = response(payload)
                self.assertEqual(self.run_cli()[0], 1)
                self.assertEqual(self.output.read_text(), 'old')
        self.opener.open.return_value = io.BytesIO(b'invalid JSON SECRET')
        code, out, err = self.run_cli()
        self.assertEqual(code, 1)
        self.assertNotIn('SECRET', out + err)

    def test_later_failures_and_inconsistent_totals_preserve_output(self):
        failures = [HTTPError('https://real.test', 401, 'SECRET', {}, io.BytesIO(b'PRIVATE')),
                    HTTPError('https://real.test', 302, 'SECRET', {}, io.BytesIO()),
                    URLError('SECRET'), TimeoutError('SECRET'), IncompleteRead(b'PRIVATE'),
                    response(page([user()], 0, 2)), response(page([user()], 1, 3))]
        for failure in failures:
            with self.subTest(failure=type(failure).__name__):
                self.output.write_text('old')
                self.opener.open.side_effect = [response(page([user()], 0, 2)), failure]
                code, out, err = self.run_cli()
                self.assertEqual(code, 1)
                self.assertEqual(self.output.read_text(), 'old')
                self.assertNotIn('SECRET', out + err)
                self.assertNotIn('PRIVATE', out + err)

    def test_invalid_cli_and_output_credentials_alias_before_login(self):
        self.opener.open.return_value = response(page([]))
        with patch('catalog_auth.build_opener') as login:
            for extra in (['--page-size', '0'], ['--page-size', '101'], ['--page-size', 'x'],
                          ['--url', 'http://real.test'], ['--delimiter', 'bad'], ['--delimiter', '"']):
                with self.subTest(extra=extra):
                    with self.assertRaises(SystemExit) as caught:
                        self.run_cli(extra)
                    self.assertEqual(caught.exception.code, 2)
            for alias in (self.credentials, self.directory / 'alias.json'):
                if alias != self.credentials:
                    os.link(self.credentials, alias)
                self.output = alias
                self.assertEqual(self.run_cli(credentials=True)[0], 1)
            login.assert_not_called()
            self.opener.open.assert_not_called()

    def test_auth_failure_preserves_output_and_hides_details(self):
        self.output.write_text('old')
        with patch('catalog_auth.build_opener') as login:
            login.return_value.open.side_effect = URLError('PASSWORD SECRET')
            code, out, err = self.run_cli(credentials=True)
        self.assertEqual(code, 1)
        self.assertNotIn('PASSWORD', out + err)
        self.assertNotIn('SECRET', out + err)
        self.assertEqual(self.output.read_text(), 'old')
        self.opener.open.assert_not_called()

    def test_publication_failure_is_not_success(self):
        self.opener.open.return_value = response(page([user()]))
        self.output.write_text('old')
        with patch('panda_user_io.os.replace', side_effect=OSError('disk error')):
            code, out, _ = self.run_cli()
        self.assertEqual(code, 1)
        self.assertNotIn('successfully', out)
        self.assertEqual(self.output.read_text(), 'old')

    def test_optional_filters_apply_to_every_page_without_local_filtering(self):
        cases = [(['--status', 'E'], {'status': ['E']}),
                 (['--status', ' d '], {'status': ['D']}),
                 (['--is-external', 'true'], {'isExternal': ['true']}),
                 (['--is-external', ' FALSE '], {'isExternal': ['false']}),
                 (['--status', ' e ', '--is-external', 'false'],
                  {'status': ['E'], 'isExternal': ['false']})]
        for flags, expected in cases:
            with self.subTest(flags=flags):
                self.opener.open.reset_mock()
                self.opener.open.side_effect = [response(page([user()], 0, 2)), response(page([], 1, 2))]
                code, _, err = self.run_cli(flags)
                self.assertEqual(code, 0, err)
                self.assertEqual(self.opener.open.call_count, 2)
                for number, call in enumerate(self.opener.open.call_args_list):
                    self.assertEqual(parse_qs(urlsplit(call.args[0].full_url).query),
                                     {**expected, 'page': [str(number)], 'size': ['100']})
                # The mocked API response is exported verbatim even if it differs from the requested filters.
                self.assertEqual(self.read_csv()[1][0]['username'], 'vendor01')
                self.assertEqual(self.read_csv()[1][0]['isExternal'], 'true')

    def test_cli_filters_override_only_their_own_url_query_keys(self):
        url = ('https://real.test/users?status=D&status=E&isExternal=true&isExternal=false'
               '&tag=a&tag=b&empty=&page=9&size=3')
        cases = [([], {'status': ['D', 'E'], 'isExternal': ['true', 'false']}),
                 (['--status', 'E'], {'status': ['E'], 'isExternal': ['true', 'false']}),
                 (['--is-external', 'false'], {'status': ['D', 'E'], 'isExternal': ['false']}),
                 (['--status', 'D', '--is-external', 'true'], {'status': ['D'], 'isExternal': ['true']})]
        for flags, expected in cases:
            with self.subTest(flags=flags):
                self.opener.open.return_value = response(page([]))
                code, _, err = self.run_cli(['--url', url, *flags])
                self.assertEqual(code, 0, err)
                self.assertEqual(parse_qs(urlsplit(self.opener.open.call_args.args[0].full_url).query,
                                          keep_blank_values=True),
                                 {**expected, 'tag': ['a', 'b'], 'empty': [''], 'page': ['0'], 'size': ['100']})

    def test_invalid_filter_options_fail_before_login_or_output_operations(self):
        self.output.write_bytes(b'old')
        cases = [['--status', 'X'], ['--status', ''], ['--status'],
                 ['--is-external', 'yes'], ['--is-external', '1'],
                 ['--is-external', ''], ['--is-external']]
        with patch('export_users.authenticate') as login, \
                patch('export_users.validate_output_paths') as validate, \
                patch('export_users.publish_documents') as publish, patch.object(Path, 'mkdir') as mkdir:
            for flags in cases:
                with self.subTest(flags=flags):
                    with self.assertRaises(SystemExit) as caught:
                        self.run_cli(flags, credentials=True)
                    self.assertEqual(caught.exception.code, 2)
                    self.assertEqual(self.output.read_bytes(), b'old')
            login.assert_not_called()
            validate.assert_not_called()
            publish.assert_not_called()
            mkdir.assert_not_called()
            self.opener.open.assert_not_called()

    def test_filters_do_not_change_login_url(self):
        with patch('catalog_auth.build_opener') as login:
            login.return_value.open.return_value = login_response()
            self.opener.open.side_effect = [response(page([user()], 0, 2)), response(page([], 1, 2))]
            code, _, err = self.run_cli(['--domain', 'real.test', '--status', 'E', '--is-external', 'false',
                                         '--auth-url', 'https://login.test/session?tenant=panda'], credentials=True)
            self.assertEqual(code, 0, err)
            self.assertEqual(login.return_value.open.call_args.args[0].full_url,
                             'https://login.test/session?tenant=panda')
            for number, call in enumerate(self.opener.open.call_args_list):
                self.assertEqual(call.args[0].full_url,
                                 f'https://real.test/apiQA/v1/users?status=E&isExternal=false&page={number}&size=100')

    def test_fetch_users_keeps_three_argument_callers_compatible(self):
        self.opener.open.return_value = response(page([]))
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(exporter.fetch_users('https://real.test/users?status=D&isExternal=false', 'SECRET', 1), [])
        self.assertEqual(self.opener.open.call_args.args[0].full_url,
                         'https://real.test/users?status=D&isExternal=false&page=0&size=1')


if __name__ == '__main__':
    unittest.main()
