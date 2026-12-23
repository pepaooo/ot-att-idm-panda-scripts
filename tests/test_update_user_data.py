import contextlib
import csv
import io
import json
import os
import tempfile
import unittest
from email.message import Message
from http.client import IncompleteRead
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError, URLError
from urllib.parse import unquote, urlsplit

import update_user_data as updater
from panda_user_io import UserFileError
from test_catalog_auth import login_response


def account(username=' vendor name ', **changes):
    row = dict(username=username, firstname=' Alatorre Mod ', lastname=' Pérez ',
               email=' vendor@example.test ', unused='ignored')
    row.update(changes)
    return row


def response(code=204, body=b'PRIVATE non-JSON body'):
    result = io.BytesIO(body)
    result.status = code
    return result


class UserDataUpdateTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.directory = Path(temp.name)
        self.source = self.directory / 'users.csv'
        self.output = self.directory / 'results.csv'
        self.credentials = self.directory / 'credentials.json'
        self.credentials.write_text('{"username":"admin","password":"PASSWORD"}', encoding='utf-8')
        for name in ('update_user_data.build_opener', 'catalog_auth.build_opener'):
            patcher = patch(name)
            mocked = patcher.start().return_value
            self.addCleanup(patcher.stop)
            if name.startswith('update_user_data'):
                self.opener = mocked
            else:
                self.login = mocked

    def write_rows(self, rows, delimiter='\t', headers=None):
        headers = headers or ['lastname', 'unused', 'email', 'username', 'firstname']
        with self.source.open('w', encoding='utf-8-sig', newline='') as handle:
            writer = csv.DictWriter(handle, fieldnames=headers, delimiter=delimiter, extrasaction='ignore')
            writer.writeheader()
            writer.writerows(rows)

    def run_cli(self, extra=(), fields=('email',), credentials=False, include_input=True):
        auth = ['--credentials-file', str(self.credentials)] if credentials else ['--token', 'SECRET']
        arguments = [*auth, '--output', str(self.output)]
        if include_input:
            arguments.extend(['--input-file', str(self.source)])
        for field in fields:
            arguments.extend(['--field', field])
        stdout, stderr = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
            code = updater.main([*arguments, *extra])
        return code, stdout.getvalue(), stderr.getvalue()

    def read_results(self):
        with self.output.open(encoding='utf-8', newline='') as handle:
            reader = csv.DictReader(handle)
            return reader.fieldnames, list(reader)

    def test_load_selected_values_exactly_with_bom_extra_and_reordered_columns(self):
        row = account()
        row['unused'] = '\x00ignored'
        for delimiter in ('\t', ',', ';'):
            with self.subTest(delimiter=delimiter):
                self.write_rows([row], delimiter)
                updates = updater.load_updates(self.source, ['firstname', 'email'], delimiter)
                self.assertEqual(updates, [{'username': row['username'],
                                           'values': {'firstname': ' Alatorre Mod ', 'email': ' vendor@example.test '},
                                           'empty_fields': []}])

    def test_pre_311_csv_nul_compatibility_preserves_data_and_selected_validation(self):
        original_reader = csv.reader

        def legacy_reader(lines, *args, **kwargs):
            def checked_lines():
                for line in lines:
                    if '\x00' in line:
                        raise csv.Error('line contains NUL')
                    yield line
            return original_reader(checked_lines(), *args, **kwargs)

        for delimiter in ('\t', ',', '%', 's', 'n', '\ue000'):
            with self.subTest(delimiter=delimiter):
                row = account(firstname=' \ue000n\ue000s %00 ', unused='unused\x00field')
                self.write_rows([row], delimiter)
                with patch('panda_user_io.csv.reader', side_effect=legacy_reader):
                    updates = updater.load_updates(self.source, ['firstname', 'email'], delimiter)
                self.assertEqual(updates[0]['values']['firstname'], row['firstname'])
                self.assertEqual(updates[0]['username'], row['username'])
        for field in ('firstname', 'email', 'username'):
            with self.subTest(field=field):
                row = account()
                row[field] = 'bad\x00value'
                self.write_rows([row])
                with patch('panda_user_io.csv.reader', side_effect=legacy_reader):
                    with self.assertRaises(ValueError):
                        updater.load_updates(self.source, ['firstname', 'email'], '\t')

    def test_selected_empty_values_skip_whole_account_and_report_fields(self):
        for value in ('', '   ', '\t', '\n', '\r\n', '\u2003'):
            with self.subTest(value=repr(value)):
                row = account()
                row['email'] = value
                self.write_rows([row])
                updates = updater.load_updates(self.source, ['firstname', 'email'], '\t')
                self.assertEqual(updates[0]['empty_fields'], ['email'])
                code, out, err = self.run_cli(fields=('firstname', 'email'), credentials=True)
                self.assertEqual(code, 1, err)
                fields, rows = self.read_results()
                self.assertEqual(fields, ['username', 'fields', 'result', 'httpStatus', 'message'])
                self.assertEqual(rows[0]['username'], row['username'])
                self.assertEqual(rows[0]['fields'], 'firstname,email')
                self.assertEqual(rows[0]['result'], 'skipped')
                self.assertEqual(rows[0]['httpStatus'], '')
                self.assertIn('email', rows[0]['message'])
                self.assertIn('0 attempted', out)
                self.assertIn('1 skipped', out)
        self.login.open.assert_not_called()
        self.opener.open.assert_not_called()

    def test_duplicate_field_flags_consolidate_in_first_selection_order(self):
        row = account()
        row['firstname'] = row['email'] = ''
        self.write_rows([row])
        code, _, _ = self.run_cli(fields=('email', 'firstname', 'email'))
        self.assertEqual(code, 1)
        rows = self.read_results()[1]
        self.assertEqual(rows[0]['fields'], 'email,firstname')
        self.assertIn('email, firstname', rows[0]['message'])
        self.opener.open.assert_not_called()

    def test_header_only_writes_empty_report_without_login(self):
        self.write_rows([])
        code, out, err = self.run_cli(credentials=True)
        self.assertEqual(code, 0, err)
        self.assertEqual(self.read_results()[1], [])
        self.assertIn('0 input', out)
        self.assertIn('0 attempted', out)
        self.login.open.assert_not_called()
        self.opener.open.assert_not_called()

    def test_bad_headers_and_csv_fail_before_login_and_preserve_report(self):
        for text in ('', 'username\nname\n', 'email\na@b\n', 'username\temail\temail\nu\ta\tb\n',
                     'username\temail\t\nu\ta\tb\n', 'username\temail\nu\n',
                     'username\temail\nu\t"unterminated'):
            with self.subTest(text=text):
                self.source.write_text(text, encoding='utf-8')
                self.output.write_text('previous')
                code, _, _ = self.run_cli(credentials=True)
                self.assertEqual(code, 1)
                self.assertEqual(self.output.read_text(), 'previous')
        self.login.open.assert_not_called()
        self.opener.open.assert_not_called()

    def test_late_invalid_selected_value_or_username_prevents_all_requests(self):
        for field, value in (('username', ''), ('username', 'bad\nname'),
                             ('username', 'bad\x00name'), ('email', 'nonblank\tvalue'),
                             ('firstname', 'nonblank\nvalue'), ('lastname', 'bad\x85value')):
            with self.subTest(field=field):
                row = account('second')
                row[field] = value
                self.write_rows([account('first'), row])
                self.output.write_text('previous')
                code, _, _ = self.run_cli(fields=('firstname', 'lastname', 'email'), credentials=True)
                self.assertEqual(code, 1)
                self.assertEqual(self.output.read_text(), 'previous')
        self.login.open.assert_not_called()
        self.opener.open.assert_not_called()

    def test_invalid_unicode_selected_value_is_rejected(self):
        with patch('update_user_data.read_csv_rows', return_value=[{'username': 'valid', 'email': '\ud800'}]):
            with self.assertRaises(ValueError):
                updater.load_updates(self.source, ['email'], '\t')

    def test_cli_requires_input_and_whitelisted_fields(self):
        self.write_rows([])
        cases = [((), (), True), ((), ('email',), False), ((), ('status',), True),
                 ((), ('Email',), True), (('--delimiter', '"'), ('email',), True),
                 (('--url', 'http://real.test/{username}'), ('email',), True),
                 (('--url', 'https://real.test/%{username}'), ('email',), True)]
        for extra, fields, include_input in cases:
            with self.subTest(extra=extra, fields=fields), self.assertRaises(SystemExit) as caught:
                self.run_cli(extra, fields=fields, include_input=include_input)
            self.assertEqual(caught.exception.code, 2)
        self.login.open.assert_not_called()
        self.opener.open.assert_not_called()

    def test_put_only_selected_fields_exact_values_headers_and_timeout(self):
        row = account(' a/b%?#é ')
        row['unused'] = 'status-not-allowed'
        self.write_rows([row])
        for fields in (('firstname',), ('lastname',), ('email',), ('firstname', 'email'),
                       ('email', 'lastname', 'firstname')):
            with self.subTest(fields=fields):
                self.opener.open.return_value = response()
                code, out, err = self.run_cli(fields=fields)
                self.assertEqual(code, 0, err)
                request = self.opener.open.call_args.args[0]
                self.assertEqual(request.get_method(), 'PUT')
                self.assertEqual(request.full_url,
                                 'https://app.acme.com.mx/apiQA/v1/users/%20a%2Fb%25%3F%23%C3%A9%20')
                self.assertEqual(unquote(urlsplit(request.full_url).path.split('/')[-1]), row['username'])
                self.assertEqual(json.loads(request.data), {field: row[field] for field in fields})
                self.assertEqual(request.get_header('Authorization'), 'Bearer SECRET')
                self.assertEqual(request.get_header('Content-type'), 'application/json')
                self.assertEqual(self.opener.open.call_args.kwargs, {'timeout': 30})
                result = self.read_results()[1][0]
                self.assertEqual(result['fields'], ','.join(fields))
                self.assertEqual(result['username'], row['username'])
                self.assertEqual(result['result'], 'success')
                self.assertEqual(result['httpStatus'], '204')
                for private in ('SECRET', 'PRIVATE', *[row[field] for field in fields]):
                    self.assertNotIn(private, out + err + self.output.read_text())
        self.login.open.assert_not_called()

    def test_duplicate_usernames_preserve_row_order_and_skip_no_partial_put(self):
        rows = [account(' exact name ', email='first@private.test'),
                account('skipped', email=''),
                account(' exact name ', email='last@private.test')]
        self.write_rows(rows)

        def checked_request(request, timeout):
            previous = self.read_results()[1]
            expected = [] if self.opener.open.call_count == 1 else ['success', 'skipped']
            self.assertEqual([row['result'] for row in previous], expected)
            return response()

        self.opener.open.side_effect = checked_request
        code, out, err = self.run_cli(fields=('firstname', 'email'))
        self.assertEqual(code, 1, err)
        self.assertEqual(self.opener.open.call_count, 2)
        self.assertEqual([json.loads(call.args[0].data)['email'] for call in self.opener.open.call_args_list],
                         ['first@private.test', 'last@private.test'])
        results = self.read_results()[1]
        self.assertEqual([row['username'] for row in results], [row['username'] for row in rows])
        self.assertEqual([row['result'] for row in results], ['success', 'skipped', 'success'])
        for fragment in ('3 input', '1 skipped', '2 attempted', '2 success', '0 failure', '0 unknown'):
            self.assertIn(fragment, out)

    def test_credentials_authenticate_once_and_endpoint_overrides(self):
        self.write_rows([account('first name'), account('second')])
        for extra in ([], ['--url', 'https://data.test/custom/{username}?source=batch',
                           '--auth-url', 'https://login.test/custom']):
            with self.subTest(extra=extra):
                self.login.open.reset_mock()
                self.opener.open.reset_mock()
                self.login.open.return_value = login_response()
                self.opener.open.side_effect = [response(200), response(202, b'')]
                code, out, err = self.run_cli(['--domain', 'real.test:8443', *extra], credentials=True)
                self.assertEqual(code, 0, err)
                self.login.open.assert_called_once()
                login_request = self.login.open.call_args.args[0]
                self.assertEqual(login_request.full_url, 'https://login.test/custom' if extra else
                                 'https://real.test:8443/apiQA/auth-server/login')
                self.assertEqual(json.loads(login_request.data), {'username': 'admin', 'password': 'PASSWORD'})
                request = self.opener.open.call_args_list[0].args[0]
                self.assertEqual(request.full_url, 'https://data.test/custom/first%20name?source=batch' if extra else
                                 'https://real.test:8443/apiQA/v1/users/first%20name')
                self.assertEqual(request.get_header('Authorization'), 'Bearer SECRET_TOKEN')
                self.assertEqual(self.opener.open.call_count, 2)
                for private in ('PASSWORD', 'SECRET_TOKEN', 'PRIVATE'):
                    self.assertNotIn(private, out + err + self.output.read_text())

    def test_success_http_codes_support_empty_or_non_json_body(self):
        self.write_rows([account()])
        for status in (200, 202, 204):
            with self.subTest(status=status):
                self.opener.open.return_value = response(status, b'' if status == 204 else b'not JSON')
                code, _, err = self.run_cli()
                self.assertEqual(code, 0, err)
                self.assertEqual(self.read_results()[1][0]['httpStatus'], str(status))

    def test_http_failures_unknowns_continue_without_retries(self):
        codes = (401, 403, 404, 500)
        failures = [HTTPError('https://real.test', code, 'SECRET', {}, io.BytesIO(b'PRIVATE')) for code in codes]
        failures += [TimeoutError('PRIVATE'), URLError('SECRET'), IncompleteRead(b'PRIVATE'), ValueError('SECRET')]
        self.opener.open.side_effect = [*failures, response()]
        self.write_rows([account(f'user{number}') for number in range(9)])
        code, out, err = self.run_cli()
        self.assertEqual(code, 1)
        self.assertEqual(self.opener.open.call_count, 9)
        results = self.read_results()[1]
        self.assertEqual([row['result'] for row in results], ['failure'] * 4 + ['unknown'] * 4 + ['success'])
        self.assertEqual([row['httpStatus'] for row in results[:4]], [str(value) for value in codes])
        self.assertEqual([row['httpStatus'] for row in results[4:8]], ['', '', '', ''])
        for fragment in ('9 input', '0 skipped', '9 attempted', '1 success', '4 failure', '4 unknown'):
            self.assertIn(fragment, out)
        for private in ('SECRET', 'PRIVATE'):
            self.assertNotIn(private, out + err + self.output.read_text())

    def test_redirects_rejected_before_location_parsing(self):
        from urllib.request import build_opener

        class RedirectResponse(io.BytesIO):
            def __init__(self, code):
                super().__init__(b'PRIVATE')
                self.code = self.status = code
                self.msg = 'redirect'
                self.headers = Message()
                self.headers['Location'] = 'https://[invalid'

            def info(self):
                return self.headers

        self.write_rows([account()])
        self.opener.open.return_value = response()
        self.run_cli()
        handler = updater.build_opener.call_args.args[0]
        for status in (301, 302, 303, 307, 308):
            with self.subTest(status=status):
                opener = build_opener(handler)
                with patch('urllib.request.HTTPSHandler.https_open', return_value=RedirectResponse(status)) as transport:
                    result = updater.put_user_data(opener, 'https://real.test/users/name', 'SECRET', {'email': 'v@private.test'})
                self.assertEqual(result['result'], 'failure')
                self.assertEqual(result['httpStatus'], status)
                self.assertEqual(transport.call_count, 1)

    def test_input_alternate_delimiters_and_output_always_comma(self):
        for delimiter, flag in ((',', 'comma'), (';', ';')):
            with self.subTest(delimiter=delimiter):
                self.write_rows([account(' name,with comma ')], delimiter)
                self.opener.open.return_value = response()
                code, _, err = self.run_cli(['--delimiter', flag], fields=('email', 'firstname'))
                self.assertEqual(code, 0, err)
                self.assertEqual(self.read_results()[1][0]['username'], ' name,with comma ')
                self.assertEqual(self.read_results()[1][0]['fields'], 'email,firstname')

    def test_input_and_credentials_report_aliases_rejected_before_login(self):
        self.write_rows([account()])
        for source in (self.source, self.credentials):
            original = source.read_bytes()
            for kind in ('direct', 'symlink', 'hardlink'):
                with self.subTest(source=source.name, kind=kind):
                    target = self.directory / (kind + source.name)
                    if kind == 'direct':
                        target = source
                    elif kind == 'symlink':
                        target.symlink_to(source)
                    else:
                        os.link(source, target)
                    code, _, _ = self.run_cli(['--output', str(target)], credentials=True)
                    self.assertEqual(code, 1)
                    self.assertEqual(source.read_bytes(), original)
        self.login.open.assert_not_called()
        self.opener.open.assert_not_called()

    def test_login_failure_preserves_report_before_put(self):
        self.write_rows([account()])
        self.output.write_text('previous')
        self.login.open.side_effect = URLError('PRIVATE')
        code, _, err = self.run_cli(credentials=True)
        self.assertEqual(code, 1)
        self.assertEqual(self.output.read_text(), 'previous')
        self.assertNotIn('PRIVATE', err)
        self.opener.open.assert_not_called()

    def test_output_parent_created_and_report_overwritten(self):
        self.output = self.directory / 'nested' / 'results.csv'
        for name in ('first', 'second'):
            self.write_rows([account(name)])
            self.opener.open.return_value = response()
            code, _, err = self.run_cli()
            self.assertEqual(code, 0, err)
            self.assertEqual([row['username'] for row in self.read_results()[1]], [name])

    def test_report_open_failure_prevents_updates(self):
        self.write_rows([account()])
        original_open = Path.open

        def failing_open(path, *args, **kwargs):
            if path == self.output:
                raise OSError('PRIVATE')
            return original_open(path, *args, **kwargs)

        with patch.object(Path, 'open', failing_open):
            code, _, err = self.run_cli()
        self.assertEqual(code, 1)
        self.assertIn('report', err.lower())
        self.assertNotIn('PRIVATE', err)
        self.opener.open.assert_not_called()

    def test_report_write_and_flush_failures_stop_subsequent_puts(self):
        self.write_rows([account('first'), account('second'), account('third')])
        original_open = Path.open
        for operation, fail_at, expected_requests in [('write', 1, 0), ('flush', 1, 0),
                                                       ('write', 2, 1), ('flush', 2, 1),
                                                       ('write', 3, 2), ('flush', 3, 2)]:
            with self.subTest(operation=operation, fail_at=fail_at):
                self.opener.open.reset_mock()
                self.opener.open.side_effect = lambda *a, **kw: response()

                class FaultyReport:
                    def __init__(self, handle):
                        self.handle, self.calls = handle, 0

                    def __enter__(self):
                        return self

                    def __exit__(self, *args):
                        return self.handle.__exit__(*args)

                    def write(self, text):
                        if operation == 'write':
                            self.calls += 1
                            if self.calls == fail_at:
                                raise OSError('PRIVATE')
                        return self.handle.write(text)

                    def flush(self):
                        if operation == 'flush':
                            self.calls += 1
                            if self.calls == fail_at:
                                raise OSError('PRIVATE')
                        return self.handle.flush()

                def open_report(path, *args, **kwargs):
                    handle = original_open(path, *args, **kwargs)
                    return FaultyReport(handle) if path == self.output else handle

                with patch.object(Path, 'open', open_report):
                    code, _, err = self.run_cli()
                self.assertEqual(code, 1)
                self.assertEqual(self.opener.open.call_count, expected_requests)
                self.assertIn('may have no saved result', err)
                self.assertNotIn('PRIVATE', err)

    def test_keyboard_interrupt_retains_previously_flushed_results(self):
        self.write_rows([account('first'), account('second')])
        self.opener.open.side_effect = [response(), KeyboardInterrupt()]
        with self.assertRaises(KeyboardInterrupt):
            self.run_cli()
        self.assertEqual([row['username'] for row in self.read_results()[1]], ['first'])


if __name__ == '__main__':
    unittest.main()
