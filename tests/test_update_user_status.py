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
from urllib.parse import unquote, urlsplit

import update_user_status as updater
from panda_user_io import UserFileError
from test_catalog_auth import login_response


def response(status=204, body=b'not JSON'):
    result = io.BytesIO(body)
    result.status = status
    return result


class StatusUpdateTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.directory = Path(temp.name)
        self.source = self.directory / 'users.csv'
        self.output = self.directory / 'results.csv'
        self.credentials = self.directory / 'credentials.json'
        self.credentials.write_text('{"username":"admin","password":"PASSWORD"}', encoding='utf-8')
        patcher = patch('update_user_status.build_opener')
        self.opener = patcher.start().return_value
        self.addCleanup(patcher.stop)
        patcher = patch('catalog_auth.build_opener')
        self.login = patcher.start().return_value
        self.addCleanup(patcher.stop)

    def run_cli(self, extra=(), credentials=False):
        auth = ['--credentials-file', str(self.credentials)] if credentials else ['--token', 'SECRET']
        stdout, stderr = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
            code = updater.main([*auth, '--output', str(self.output), *extra])
        return code, stdout.getvalue(), stderr.getvalue()

    def write_users(self, names, delimiter='\t'):
        with self.source.open('w', encoding='utf-8-sig', newline='') as handle:
            writer = csv.writer(handle, delimiter=delimiter)
            writer.writerow(['email', 'username', 'unused'])
            writer.writerows([['vendor@example.test', name, 'extra'] for name in names])

    def read_results(self):
        with self.output.open(encoding='utf-8', newline='') as handle:
            reader = csv.DictReader(handle)
            return reader.fieldnames, list(reader)

    def test_names_preserve_spaces_unicode_duplicates_and_percent_text(self):
        names = [' vendor name ', 'vendor name', ' vendor name ', '   ', 'a%20b', 'José']
        self.assertEqual(updater.load_usernames(names, None, '\t'), names)
        for delimiter in ('\t', ',', ';'):
            with self.subTest(delimiter=delimiter):
                self.write_users(names, delimiter)
                self.assertEqual(updater.load_usernames(None, self.source, delimiter), names)

    def test_invalid_names_rejected_without_trimming(self):
        for name in ('', 'a\nb', 'a\rb', 'a\tb', 'a\x00b', 'a\x7fb', 'a\x85b', '\ud800'):
            with self.subTest(name=repr(name)), self.assertRaises(ValueError):
                updater.load_usernames(['valid', name], None, '\t')

    def test_csv_requires_unique_exact_named_headers_and_consistent_fields(self):
        for body in ('', 'cn\nuser\n', 'username\tusername\na\tb\n',
                     'username\t\na\tb\n', 'username\na\textra\n', 'username\n"unterminated'):
            with self.subTest(body=body):
                self.source.write_text(body, encoding='utf-8')
                with self.assertRaises(UserFileError):
                    updater.load_usernames(None, self.source, '\t')

    def test_url_encodes_one_original_path_value_and_preserves_query(self):
        template = 'https://real.test/api/users/{username}/status?source=batch'
        self.assertEqual(updater.validate_url_template(template), template)
        name = ' a/b%?#é '
        url = updater.status_url(template, name)
        self.assertEqual(url, 'https://real.test/api/users/%20a%2Fb%25%3F%23%C3%A9%20/status?source=batch')
        self.assertEqual(unquote(urlsplit(url).path.split('/')[3]), name)
        self.assertIn('/a%2520b/', updater.status_url(template, 'a%20b'))

    def test_dot_only_usernames_are_encoded_as_data_not_path_navigation(self):
        template = 'https://real.test/users/{username}/status'
        for name, encoded in (('.', '%2E'), ('..', '%2E%2E')):
            with self.subTest(name=name):
                self.assertEqual(updater.status_url(template, name), f'https://real.test/users/{encoded}/status')

    def test_invalid_templates(self):
        for template in ('https://real.test/users/status',
                         'https://real.test/{username}/{username}',
                         'https://{username}.test/users/status',
                         'https://real.test/users?username={username}',
                         'https://real.test/{username}/{other}',
                         'http://real.test/{username}',
                         'https://user:pass@real.test/{username}',
                         'https://real.test/{username}#fragment',
                         'https://real.test/a b/{username}',
                         'https://real.test/{username}\n'):
            with self.subTest(template=template), self.assertRaises(ValueError):
                updater.validate_url_template(template)

    def test_template_rejects_incomplete_percent_escapes_before_username(self):
        for path in ('%{username}', '%2{username}', '%GG/{username}', '%/{username}'):
            with self.subTest(path=path), self.assertRaises(ValueError):
                updater.validate_url_template('https://real.test/users/' + path + '/status')
        template = 'https://real.test/with%20space/{username}/status'
        self.assertEqual(updater.validate_url_template(template), template)
        self.assertEqual(unquote(updater.status_url(template, '41lice')),
                         'https://real.test/with space/41lice/status')

    def test_cli_rejects_invalid_arguments_before_requests(self):
        cases = [[], ['--status', 'D'], ['--username', 'one'],
                 ['--status', 'X', '--username', 'one'],
                 ['--status', 'D', '--username', 'one', '--input-file', str(self.source)],
                 ['--status', 'D', '--username', 'one', '--delimiter', '"'],
                 ['--status', 'D', '--username', 'one', '--domain', 'https://real.test'],
                 ['--status', 'D', '--username', 'one', '--url', 'https://real.test/no-placeholder']]
        for arguments in cases:
            with self.subTest(arguments=arguments), self.assertRaises(SystemExit) as caught:
                self.run_cli(arguments)
            self.assertEqual(caught.exception.code, 2)
        self.login.open.assert_not_called()
        self.opener.open.assert_not_called()

    def test_late_invalid_csv_name_prevents_all_requests_and_preserves_report(self):
        self.write_users(['first', 'bad\nname'])
        self.output.write_text('previous report', encoding='utf-8')
        code, _, _ = self.run_cli(['--status', 'D', '--input-file', str(self.source)], credentials=True)
        self.assertEqual(code, 1)
        self.assertEqual(self.output.read_text(), 'previous report')
        self.login.open.assert_not_called()
        self.opener.open.assert_not_called()

    def test_patch_bodies_headers_timeout_no_redirects_and_status_normalization(self):
        for status in (' e ', 'd'):
            with self.subTest(status=status):
                self.opener.open.return_value = response()
                code, out, err = self.run_cli(['--status', status, '--username', ' a/b%?#é '])
                self.assertEqual(code, 0, err)
                request = self.opener.open.call_args.args[0]
                self.assertEqual(request.get_method(), 'PATCH')
                self.assertEqual(request.full_url,
                                 'https://app.acme.com.mx/apiQA/v1/users/%20a%2Fb%25%3F%23%C3%A9%20/status')
                self.assertEqual(json.loads(request.data), {'status': status.strip().upper()})
                self.assertEqual(request.get_header('Authorization'), 'Bearer SECRET')
                self.assertEqual(request.get_header('Content-type'), 'application/json')
                self.assertEqual(self.opener.open.call_args.kwargs, {'timeout': 30})
                fields, rows = self.read_results()
                self.assertEqual(fields, ['username', 'status', 'result', 'httpStatus', 'message'])
                self.assertEqual(rows[0]['username'], ' a/b%?#é ')
                self.assertEqual(rows[0]['result'], 'success')
                self.assertEqual(rows[0]['httpStatus'], '204')
                self.assertIn('1 attempted', out)
                self.assertNotIn('SECRET', out + err)
        handler = updater.build_opener.call_args.args[0]
        self.assertIsNone(handler.redirect_request(None, None, 302, '', {}, 'https://other.test'))
        self.login.open.assert_not_called()

    def test_credentials_login_once_and_endpoint_overrides(self):
        for overrides in ([], ['--url', 'https://data.test/custom/{username}/status?source=batch',
                               '--auth-url', 'https://login.test/custom']):
            with self.subTest(overrides=overrides):
                self.login.open.reset_mock()
                self.opener.open.reset_mock()
                self.login.open.return_value = login_response()
                self.opener.open.side_effect = [response(200), response(202, b'')]
                code, out, err = self.run_cli(['--domain', 'real.test:8443', '--status', 'D',
                                               '--username', 'first name', '--username', 'second',
                                               *overrides], credentials=True)
                self.assertEqual(code, 0, err)
                self.login.open.assert_called_once()
                login_request = self.login.open.call_args.args[0]
                self.assertEqual(login_request.full_url, 'https://login.test/custom' if overrides else
                                 'https://real.test:8443/apiQA/auth-server/login')
                self.assertEqual(json.loads(login_request.data), {'username': 'admin', 'password': 'PASSWORD'})
                self.assertEqual(self.opener.open.call_args_list[0].args[0].full_url,
                                 'https://data.test/custom/first%20name/status?source=batch' if overrides else
                                 'https://real.test:8443/apiQA/v1/users/first%20name/status')
                self.assertEqual(self.opener.open.call_count, 2)
                self.assertEqual(self.opener.open.call_args.args[0].get_header('Authorization'), 'Bearer SECRET_TOKEN')
                self.assertIn('2 success', out)
                for secret in ('PASSWORD', 'SECRET_TOKEN', 'not JSON'):
                    self.assertNotIn(secret, out + err)

    def test_csv_order_duplicates_and_incremental_flush_before_next_request(self):
        names = [' vendor name ', 'vendor name', ' vendor name ']
        self.write_users(names)

        def request_result(request, timeout):
            fields, rows = self.read_results()
            self.assertEqual(len(rows), self.opener.open.call_count - 1)
            self.assertEqual([row['username'] for row in rows], names[:len(rows)])
            return response()

        self.opener.open.side_effect = request_result
        code, out, err = self.run_cli(['--status', 'E', '--input-file', str(self.source)])
        self.assertEqual(code, 0, err)
        self.assertEqual([row['username'] for row in self.read_results()[1]], names)
        self.assertEqual(self.opener.open.call_count, 3)
        self.assertIn('3 attempted', out)

    def test_http_failures_unknown_transport_and_later_success_no_retries(self):
        codes = (404, 401, 403, 302, 500)
        failures = [HTTPError('https://real.test', code, 'SECRET', {}, io.BytesIO(b'PRIVATE')) for code in codes]
        failures += [TimeoutError('PRIVATE'), URLError('SECRET'), IncompleteRead(b'PRIVATE')]
        self.opener.open.side_effect = [*failures, response(204, b'')]
        names = [f'user{i}' for i in range(9)]
        args = ['--status', 'D']
        for name in names:
            args.extend(['--username', name])
        code, out, err = self.run_cli(args)
        self.assertEqual(code, 1)
        self.assertEqual(self.opener.open.call_count, 9)
        rows = self.read_results()[1]
        self.assertEqual([row['username'] for row in rows], names)
        self.assertEqual([row['result'] for row in rows], ['failure'] * 5 + ['unknown'] * 3 + ['success'])
        self.assertEqual([row['httpStatus'] for row in rows[:5]], [str(n) for n in codes])
        self.assertEqual([row['httpStatus'] for row in rows[5:8]], ['', '', ''])
        for fragment in ('9 attempted', '1 success', '5 failure', '3 unknown'):
            self.assertIn(fragment, out)
        for secret in ('SECRET', 'PRIVATE'):
            self.assertNotIn(secret, out + err + self.output.read_text())

    def test_transport_value_error_is_unknown_and_does_not_stop_batch(self):
        self.opener.open.side_effect = [ValueError('PRIVATE malformed response'), response()]
        code, out, err = self.run_cli(['--status', 'D', '--username', 'one', '--username', 'two'])
        self.assertEqual(code, 1)
        self.assertEqual(self.opener.open.call_count, 2)
        self.assertEqual([row['result'] for row in self.read_results()[1]], ['unknown', 'success'])
        self.assertIn('1 unknown', out)
        self.assertNotIn('PRIVATE', out + err + self.output.read_text())

    def test_malformed_redirect_locations_are_http_failures_without_following(self):
        from email.message import Message
        from urllib.request import build_opener

        # Exercise urllib's real redirect-dispatch path without opening a socket.
        class RedirectResponse(io.BytesIO):
            def __init__(self, code):
                super().__init__(b'PRIVATE')
                self.code = self.status = code
                self.msg = 'redirect'

                self.headers = Message()
                self.headers['Location'] = 'https://[invalid'

            def info(self):
                return self.headers

        for status in (301, 302, 303, 307, 308):
            with self.subTest(status=status):
                self.opener.open.reset_mock()
                # Obtain the command's configured handler, then run it with the
                # real urllib opener and a simulated HTTPS transport.
                self.opener.open.side_effect = [response()]
                self.run_cli(['--status', 'D', '--username', 'setup'])
                handler = updater.build_opener.call_args.args[0]
                opener = build_opener(handler)
                with patch('urllib.request.HTTPSHandler.https_open',
                           side_effect=[RedirectResponse(status), response()]) as transport:
                    first = updater.patch_status(opener, 'https://real.test/users/one/status', 'SECRET', 'D')
                self.assertEqual(first['result'], 'failure')
                self.assertEqual(first['httpStatus'], status)
                self.assertEqual(transport.call_count, 1)

    def test_non_2xx_response_is_failure_even_without_http_error(self):
        self.opener.open.return_value = response(304)
        code, _, _ = self.run_cli(['--status', 'D', '--username', 'one'])
        self.assertEqual(code, 1)
        self.assertEqual(self.read_results()[1][0]['result'], 'failure')

    def test_csv_with_alternate_delimiters_and_output_always_comma(self):
        for delimiter, flag in ((',', 'comma'), (';', ';')):
            with self.subTest(delimiter=delimiter):
                self.write_users([' name,with comma '], delimiter)
                self.opener.open.return_value = response()
                code, _, err = self.run_cli(['--status', 'D', '--input-file', str(self.source), '--delimiter', flag])
                self.assertEqual(code, 0, err)
                self.assertEqual(self.read_results()[1][0]['username'], ' name,with comma ')

    def test_header_only_input_writes_zero_summary_without_login(self):
        self.write_users([])
        code, out, err = self.run_cli(['--status', 'D', '--input-file', str(self.source)], credentials=True)
        self.assertEqual(code, 0, err)
        self.assertEqual(self.read_results()[1], [])
        self.assertIn('0 attempted', out)
        self.login.open.assert_not_called()
        self.opener.open.assert_not_called()

    def test_login_failure_preserves_old_report_and_prevents_patch(self):
        self.output.write_text('old report')
        self.login.open.side_effect = URLError('SECRET')
        code, _, err = self.run_cli(['--status', 'D', '--username', 'one'], credentials=True)
        self.assertEqual(code, 1)
        self.assertEqual(self.output.read_text(), 'old report')
        self.assertNotIn('SECRET', err)
        self.opener.open.assert_not_called()

    def test_input_and_credentials_output_aliases_fail_before_login(self):
        self.write_users(['one'])
        for source in (self.source, self.credentials):
            original = source.read_bytes()
            for link_kind in ('direct', 'symlink', 'hardlink'):
                with self.subTest(source=source.name, link_kind=link_kind):
                    target = self.directory / (link_kind + source.name)
                    if link_kind == 'direct':
                        target = source
                    elif link_kind == 'symlink':
                        target.symlink_to(source)
                    else:
                        os.link(source, target)
                    code, _, _ = self.run_cli(['--status', 'D', '--input-file', str(self.source),
                                               '--output', str(target)], credentials=True)
                    self.assertEqual(code, 1)
                    self.assertEqual(source.read_bytes(), original)
        self.login.open.assert_not_called()
        self.opener.open.assert_not_called()

    def test_output_directory_or_parent_file_fails_before_login(self):
        blocked_parent = self.directory / 'file-not-directory'
        blocked_parent.write_text('data')
        for target in (self.directory, blocked_parent / 'results.csv'):
            with self.subTest(target=target):
                code, _, _ = self.run_cli(['--status', 'D', '--username', 'one',
                                           '--output', str(target)], credentials=True)
                self.assertEqual(code, 1)
        self.login.open.assert_not_called()
        self.opener.open.assert_not_called()

    def test_output_parent_created_and_previous_report_overwritten(self):
        self.output = self.directory / 'nested' / 'results.csv'
        self.opener.open.side_effect = [response(), response()]
        code, _, err = self.run_cli(['--status', 'E', '--username', 'one'])
        self.assertEqual(code, 0, err)
        code, _, err = self.run_cli(['--status', 'D', '--username', 'two'])
        self.assertEqual(code, 0, err)
        self.assertEqual([row['username'] for row in self.read_results()[1]], ['two'])

    def test_report_open_failure_prevents_patch(self):
        with patch.object(Path, 'open', side_effect=OSError('PRIVATE')):
            code, _, err = self.run_cli(['--status', 'D', '--username', 'one'])
        self.assertEqual(code, 1)
        self.assertIn('report', err.lower())
        self.assertNotIn('PRIVATE', err)
        self.opener.open.assert_not_called()

    def test_report_write_or_flush_failure_stops_later_mutations(self):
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
                    return FaultyReport(original_open(path, *args, **kwargs))

                with patch.object(Path, 'open', open_report):
                    code, _, err = self.run_cli(['--status', 'D', '--username', 'one',
                                                 '--username', 'two', '--username', 'three'])
                self.assertEqual(code, 1)
                self.assertEqual(self.opener.open.call_count, expected_requests)
                self.assertIn('report', err.lower())
                if expected_requests:
                    self.assertIn('may have no saved result', err)
                self.assertNotIn('PRIVATE', err)

    def test_keyboard_interrupt_keeps_flushed_rows(self):
        self.opener.open.side_effect = [response(), KeyboardInterrupt()]
        with self.assertRaises(KeyboardInterrupt):
            self.run_cli(['--status', 'D', '--username', 'one', '--username', 'two'])
        self.assertEqual([row['username'] for row in self.read_results()[1]], ['one'])


if __name__ == '__main__':
    unittest.main()
